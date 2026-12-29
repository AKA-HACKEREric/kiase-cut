"""The way of the sound when a project processes it (soundfx.py): used by audiomix.Mixer.

    clip: source (speed, 標準化, 音量, fades: audiomix.mix_window) -> the clip's effects
          (they ring on after the clip ends)
    track: its clips added -> its effects -> pan, fader -> its output, and its sends
    bus: what is sent to it added -> its effects -> pan, fader -> its output, and its sends
    master: what comes to it added -> its effects (-> its volume, when that has keyframes: soundfx.master_gain)
A compound or group clip is a level of its own, mixed this way and then taken as one clip.

The engine works in blocks of BLOCK samples on a grid fixed to the mixed timeline, whatever
is asked for, so a preview and an export come out the same. Effects remember what they have
heard: asked for a place that does not follow the last one, they start over and are run
over what came before it (up to PREROLL_S). Effects that make their output late (a
limiter looking ahead) are made up for: paths that are added are delayed to match, and the
whole mix is taken that much further along.
"""
import bisect
import math

import numpy as np

from . import curves, dsp, normalize, project, rack, soundfx, soundnodes, stretch, transitions

BLOCK = 512
RATE = dsp.RATE
US = 1_000_000
PREROLL_MIN_S, PREROLL_S = 1.0, 10.0     # (the least lets compressors and gates settle)
SILENT = 10 ** (-90 / 20)
LEVELS_KEPT = 4096                      # blocks of meter history (about 40 s)


def samples(us):
    return int(round(us * RATE / US))


class Delay:
    """A signal n samples later."""

    def __init__(self, n):
        self.n = n
        self.reset()

    def reset(self):
        self.held = np.zeros((self.n, 2), np.float32)

    def run(self, x):
        both = np.concatenate([self.held, x])
        self.held = both[len(x):].copy()
        return both[:len(x)]


# -- the graph, as compiled from a view ------------------------------------------------------------
class Fx:
    """One effect of a chain (or of a graph's node): its entry and its processor (None
    without the sound library: passed through). name: what its meters are kept under."""

    def __init__(self, key, entry, proc, name):
        self.key, self.entry, self.proc, self.name = key, entry, proc, name
        self.side = None                    # the channel id of its side-chain, if one counts
        given = entry.get("params") or {}   # (nothing keyframed or following anything: the same values every block)
        self.fixed = not any((entry.get("expr") or {}).values()) and not any(curves.is_animated(v) for v in given.values())
        self._values = None                 # those values, once worked out
        self.sent = {}                      # name -> what the processor was last given (each block gives it only changes)

    def apply(self, t_us, names=None, wired=None):
        """wired: {name: number} wired in a node graph, in place of what the entry holds."""
        if self.proc is not None:
            values = self._values
            if values is None:
                values = soundfx.values(self.entry, t_us, names)
                if self.fixed:
                    self._values = values
            sent = self.sent
            for name, v in values.items():
                if wired:
                    v = wired.get(name, v)
                if sent.get(name) != v:
                    self.proc.set(name, v)
                    sent[name] = v
            if self.entry.get("effect") == "convolver":         # (its impulse: when what it asks for changes)
                from . import impulse
                impulse.prepare(self.proc, self.entry, wired.get("ir", values["ir"]) if wired else values["ir"])

    @property
    def latency(self):
        return self.proc.latency if self.proc else 0

    @property
    def tail(self):
        return self.proc.tail if self.proc else 0.0

    def listens(self):
        return [self.side] if self.side else []

    def unlisten(self, channel_id):
        if self.side == channel_id:
            self.side = None

    def run(self, engine, x, pos, latency, t_of, posts, post_latency, top, side=None, wired=None):
        """x (latency samples late) through the effect; side: a side-chain given as it is (a
        graph's socket). Returns (sound, how late it is now)."""
        if self.proc is None:
            return x, latency
        mixed = (pos - latency) * US / RATE
        self.apply(t_of(mixed), engine.names(mixed) if self.entry.get("expr") else None, wired)
        if side is None and self.side is not None and self.side in posts:
            side = engine._delayed(self.key + ("side",), posts[self.side], latency - post_latency[self.side])
        x = self.proc.process(x, side, pos - latency)
        latency += self.proc.latency
        engine._remember(engine.meters, self.name, pos - latency, self.proc.meters())
        if self.name in engine.watched:
            engine.keep(self.name, pos - latency, x.mean(axis=1))
        return x, latency


class ClipNode:
    """A clip that sounds on a channel: source (an audiomix.Source) or sub (a Level: a
    compound's or group's content), and its effects. Times in samples of the mixed line."""

    def __init__(self, key, clip, start_us, rate, win, source=None, sub=None, chain=(), channels="normal"):
        self.channels = channels
        self.key, self.clip, self.start_us, self.rate = key, clip, start_us, rate
        self.source, self.sub, self.chain = source, sub, list(chain)
        self.first = samples(win[0])
        self.last = samples(win[1]) if math.isfinite(win[1]) else 1 << 62
        self.latency = (sub.latency if sub else 0) + sum(f.latency for f in self.chain)
        ring = min(soundfx.MAX_TAIL_S, sum(f.tail for f in self.chain) + (sub.tail if sub else 0.0))
        self.tail = int(ring * RATE)
        self.pad = 0                        # samples it waits for the latest clip of its track
        self.fades = None                   # 轉場: the fades a sub is under, in mixed time (a source carries its own)


class Channel:
    def __init__(self, cid, kind, holder, name):
        self.id, self.kind, self.holder, self.name = cid, kind, holder, name
        self.clips, self.chain = [], []
        self.driven = bool(holder.get("expr")) or any(r.get("expr") for r in holder.get("routes") or ())    # (a number of it follows something)
        self.off = False                    # muted all along, another one soloed, or a 參考 track out of level
        self.routes = []                    # [(channel id, send entry or None: the output)]
        self.in_latency = self.latency = 0
        self.tail = 0.0

    def silent(self, t_us):
        """Whether it is off at time t_us of its level."""
        return self.off or bool(curves.value(self.holder.get("muted"), t_us))

    def fader(self, t_us, names=None):
        """推桿 at time t_us, 0 when off. The master's: only one with keyframes is its own (soundfx.master_gain). names: what the global
        parameters are then, for one that follows them."""
        gain = self.holder.get("gain", 1.0)
        if self.kind == "master" and not curves.is_animated(gain):
            return 1.0
        return 0.0 if self.silent(t_us) else max(0.0, soundfx.channel_number(self.holder, "gain", 1.0, t_us, names))


class Level:
    def __init__(self, key):
        self.key = key
        self.channels = {}                  # id -> Channel, in the order they are worked out
        self.offset_us, self.rate = 0.0, 1.0     # its content time: (t - offset) * rate
        self.latency = 0
        self.tail = 0.0

    def time(self, t_us):
        return (t_us - self.offset_us) * self.rate


def _toposort(ids, needs):
    """ids with every one after those it needs; a link that would close a circle is left out.
    Returns (order, {(id, needed)} left out)."""
    order, state, cut = [], {}, set()

    def visit(i):
        state[i] = 1
        for j in needs.get(i, ()):
            if state.get(j) == 1:
                cut.add((i, j))
            elif j not in state:
                visit(j)
        state[i] = 2
        order.append(i)
    for i in ids:
        if i not in state:
            visit(i)
    return order, cut


class Compiler:
    """Makes the graph of a level, keeping the processors of an earlier one (store: key ->
    Processor) so that an edit does not make effects forget what they have heard."""

    def __init__(self, store, source_of):
        self.store, self.source_of = store, source_of       # source_of(...) -> audiomix.Source
        self.used = {}
        self.library = dsp.available()

    def fx(self, key, entry, name):
        key = key + (entry["effect"],)
        proc = self.used.get(key) or self.store.get(key)
        if proc is None and self.library:
            try:
                proc = dsp.Processor(entry["effect"])
            except dsp.DspError:
                proc = None
        if proc is not None:
            self.used[key] = proc
        made = Fx(key, entry, proc, name)
        made.apply(0.0)                     # (a look-ahead decides how late it is)
        return made

    def chain(self, owner, entries, length=0):
        out = []
        for e in soundfx.active(entries):
            if e["effect"] == soundfx.GRAPH:
                out.append(soundnodes.GraphFx(owner + (e["id"],), e, self.fx, length))
            else:
                out.append(self.fx(owner + (e["id"],), e, e["id"]))
        return out

    def level(self, key, tracks, mix, level_ids, offset_us=0.0, win=(0, float("inf")), rate=1.0, only=None):
        mix = mix or {}
        lv = Level(key)
        lv.offset_us, lv.rate = offset_us, rate
        buses = {b["id"]: b for b in mix.get("buses") or ()}
        chans = {}
        for t in tracks:
            ch = chans[t["id"]] = Channel(t["id"], "track", t, t.get("name") or t["kind"])
        for bid, b in buses.items():
            chans[bid] = Channel(bid, "bus", b, b.get("name") or "Bus")
        master = chans[soundfx.MASTER] = Channel(soundfx.MASTER, "master", mix.get(soundfx.MASTER) or {}, "Master")
        for ch in chans.values():
            if ch.kind != "master":
                ch.routes = [(r["to"], r) for r in soundfx.live_routes(ch.holder, chans, ch.id)]
        self._faders(chans, level_ids)
        length = mix.get("length_us") or project.end_us(tracks)       # (a copy that leaves clips out says it)
        for ch in chans.values():
            ch.chain = self.chain(key + ("ch", ch.id), ch.holder.get("sound_effects"), length)
        for t in tracks:
            chans[t["id"]].clips = self.clips(key, t, level_ids, offset_us, win, rate)
        # who needs whom: what is sent into it, and what its effects listen to
        needs = {i: set() for i in chans}
        for ch in chans.values():
            for dst, _ in ch.routes:
                needs[dst].add(ch.id)
            for f in self._all_fx(ch):
                if isinstance(f, Fx):
                    side = (f.entry.get("side") or {}).get("id")
                    if side and soundfx.EFFECTS[f.entry["effect"]].get("side"):
                        f.side = side
                for other in f.listens():
                    if other in chans and other not in (ch.id, soundfx.MASTER):
                        needs[ch.id].add(other)
                    else:
                        f.unlisten(other)
        order, cut = _toposort(list(chans), needs)
        for i, j in cut:                    # (a loop: a route or a side-chain in it is dropped)
            chans[j].routes = [r for r in chans[j].routes if r[0] != i]
            for f in self._all_fx(chans[i]):
                f.unlisten(j)
        lv.channels = {i: chans[i] for i in order}
        self._timing(lv)
        return lv

    @staticmethod
    def _all_fx(ch):
        return ch.chain + [f for n in ch.clips for f in n.chain]

    def _faders(self, chans, level_ids):
        """Mute and solo. With anything soloed, only it sounds - with what it goes through,
        and what feeds it (heard by way of it alone: their other routes are shut)."""
        solo = {i for i, ch in chans.items() if ch.holder.get("solo") and
                (ch.kind != "track" or project.present(ch.holder, level_ids))}
        heard = None
        if solo:
            def targets(i):
                return [d for d, _ in chans[i].routes]
            down, stack = set(), list(solo)
            while stack:                    # what the soloed ones go through
                i = stack.pop()
                for d in targets(i):
                    if d not in down:
                        down.add(d)
                        stack.append(d)
            up, more = set(solo), True
            while more:                     # what feeds them
                more = False
                for i in chans:
                    if i not in up and any(d in up and d != soundfx.MASTER for d in targets(i)):
                        up.add(i)
                        more = True
            for i in up - solo - down:
                chans[i].routes = [r for r in chans[i].routes if r[0] in up and r[0] != soundfx.MASTER]
            heard = solo | down | up | {soundfx.MASTER}
        for i, ch in chans.items():
            if ch.kind == "master":
                continue
            ch.off = bool(project.muted(ch.holder) or (heard is not None and i not in heard) or
                          (ch.kind == "track" and not project.present(ch.holder, level_ids)))

    def clips(self, key, track, level_ids, offset_us, win, rate):
        out = []
        if track.get("reference") and id(track) not in level_ids:
            return out
        joined = transitions.FLAG in track          # 轉場: the clips of a junction reach into its overlap and fade across it
        for c in transitions.sounding(track) if joined else track["clips"]:
            s = offset_us + c["start_us"] / rate
            e = s + c["duration_us"] / rate
            lo, hi = max(s, win[0]), min(e, win[1])
            if hi <= lo or project.frozen(c) is not None or c.get("silent"):       # (silent: unread.do_without)
                continue
            ck = key + ("clip", c["id"])
            source = sub = None
            fades = transitions.fades_of(c, s, rate) if joined and "xfade" in c else None
            if c["type"] in ("audio", "video") and c.get("media"):
                source = self.source_of(c, s, (lo, hi), rate)
                source.xfade = fades
            elif project.is_group(c) or (c["type"] == "compound" and not project.is_static(c)):
                inner = rate if project.is_group(c) else rate * project.speed(c)
                comp = c.get("compound") or {}
                sub = self.level(ck, c["tracks"] if project.is_group(c) else comp["tracks"], comp, level_ids,
                                 s - c.get("source_start_us", 0) / inner, (lo, hi), inner)
                if not any(ch.clips for ch in sub.channels.values()):
                    continue
            else:
                continue
            out.append(ClipNode(ck, c, s, rate, (lo, hi), source, sub,
                                self.chain(ck, soundfx.own_chain(c), c["duration_us"]), soundfx.channels_of(c)))
            if sub is not None:
                out[-1].fades = fades
        return out

    def _timing(self, lv):
        """Latencies and tails along the way, in the channels' order."""
        arrive, ring = {}, {}
        for i, ch in lv.channels.items():
            lat = max([n.latency for n in ch.clips], default=0)
            for n in ch.clips:
                n.pad = lat - n.latency
            lat = max([lat] + arrive.get(i, []))
            sides = [lv.channels[i].latency for f in self._all_fx(ch) for i in f.listens()]
            ch.in_latency = max([lat] + sides)
            ch.latency = ch.in_latency + sum(f.latency for f in ch.chain)
            inner = max([n.tail / RATE for n in ch.clips] + ring.get(i, []), default=0.0)
            ch.tail = min(soundfx.MAX_TAIL_S, inner + sum(f.tail for f in ch.chain))
            for dst, _ in ch.routes:
                arrive.setdefault(dst, []).append(ch.latency)
                ring.setdefault(dst, []).append(ch.tail)
        top = lv.channels[soundfx.MASTER]
        lv.latency, lv.tail = top.latency, top.tail


# -- the engine ------------------------------------------------------------------------------------
class Engine:
    rate = RATE

    def __init__(self, source_of):
        """source_of(clip, start_us, win, rate) -> the audiomix.Source of a clip (its
        decoded sound is filled in by the Mixer)."""
        self.source_of = source_of
        self.root = None
        self.settle = 0.0
        self.view = {}
        self.only = None
        self._names = (None, None)          # (time, what the global parameters read then)
        self.procs = {}                     # key -> Processor
        self.state = {}                     # key -> Delay, or the fader gains last block ended at
        self.next_in = None                 # the input sample the next block starts at
        self.ready = np.zeros((0, 2), np.float32)       # output made and not yet taken,
        self.ready_at = 0                               # from this output sample on
        self.tap = {}                       # channel id (the root's) -> [(sample, peak l, peak r)]
        self.meters = {}                    # effect key -> [(sample, meters)]
        self.scope = []                     # [(sample, mono block)] of the output, for the spectrum
        self.watched = frozenset()          # effect ids whose output is kept to be drawn
        self.probe = None                   # (effect id, node id, output): the sound of that node is what the chain goes on with
        self.watch = {}                     # effect id -> [(sample, mono block)]
        self.capture = None                 # (channel id of the root's, fn(sample, stereo block)): its sound as it
                                            # leaves its fader, every block (soundmeter.py)

    def set_view(self, view, only=None, level_ids=None):
        """only: the id of a track of the view, to give that track's sound alone (after its
        fader), as an export's stem."""
        compiler = Compiler(self.procs, self.source_of)
        ids = project.level_tracks(view) if level_ids is None else level_ids
        root = compiler.level((), view["tracks"], project.mix_of(view), ids)
        latency_was = self.latency
        self.root, self.only = root, only
        self.settle = self._settle(root)
        self.view, self._names = view, (None, None)
        probe = view.get("sound_probe")
        if probe != self.probe:             # (what was made ahead came by the other way)
            self.probe = probe
            self.next_in = None
            self.ready = np.zeros((0, 2), np.float32)
        self.procs = compiler.used
        if latency_was != self.latency:
            self.next_in = None             # (the output moved against the input: start over)

    @classmethod
    def _settle(cls, lv):
        """The longest any chain asks to be run before a start from the middle."""
        out = 0.0
        for ch in lv.channels.values():
            for n in ch.clips:
                if n.sub is not None:
                    out = max(out, cls._settle(n.sub))
            out = max([out] + [getattr(f, "settle", 0.0) for f in Compiler._all_fx(ch)])
        return out

    @property
    def latency(self):
        if self.root is None:
            return 0
        if self.only is not None and self.only in self.root.channels:
            return self.root.channels[self.only].latency
        return self.root.latency

    def sources(self):
        """Every audiomix.Source in the graph."""
        out = []

        def walk(lv):
            for ch in lv.channels.values():
                for n in ch.clips:
                    if n.source is not None:
                        out.append(n.source)
                    if n.sub is not None:
                        walk(n.sub)
        if self.root is not None:
            walk(self.root)
        return out

    def names(self, t_us):
        """What the global parameters read at timeline time t_us."""
        if self._names[0] != t_us:
            self._names = (t_us, rack.values(self.view, max(0.0, t_us)))
        return self._names[1]

    def reset(self):
        for p in self.procs.values():
            p.reset()
        self.state = {}
        self.tap, self.meters, self.scope, self.watch = {}, {}, [], {}

    # -- what was heard (for the mixer's meters; read from another thread) ----------------------
    @staticmethod
    def _around(kept, sample, back):
        """The values of the [(sample, value)] list kept that start in (sample - back, sample]."""
        kept = list(kept)                   # (the sound's thread goes on adding to it)
        i = bisect.bisect_right(kept, sample, key=lambda k: k[0])
        return [v for s, v in kept[max(0, i - back // BLOCK - 2):i] if s > sample - back]

    def level_at(self, channel_id, sample, back=RATE // 30):
        """(left, right) peak of a channel of the open level around output sample `sample`."""
        got = self._around(self.tap.get(channel_id, ()), sample, back)
        return (max(v[0] for v in got), max(v[1] for v in got)) if got else (0.0, 0.0)

    def meters_at(self, effect_id, sample, back=RATE // 30):
        """The most each meter of an effect showed around `sample`, or None."""
        got = self._around(self.meters.get(effect_id, ()), sample, back)
        return np.max(got, axis=0) if got else None

    def keep(self, name, sample, mono):
        """A watched effect's (or node's) sound, to be drawn."""
        kept = self.watch.setdefault(name, [])
        kept.append((sample, mono))
        if len(kept) > LEVELS_KEPT // 8:
            del kept[:len(kept) - LEVELS_KEPT // 8]

    def output_before(self, sample, n, effect_id=None):
        """The n samples of the output (mono) before `sample` - or of a watched effect's;
        zeros where there are none."""
        out = np.zeros(n, np.float32)
        for s, block in list(self.scope if effect_id is None else self.watch.get(effect_id, ())):
            lo, hi = max(s, sample - n), min(s + len(block), sample)
            if hi > lo:
                out[lo - (sample - n):hi - (sample - n)] = block[lo - s:hi - s]
        return out

    # -- asking for sound ---------------------------------------------------------------------------
    def render(self, a, b):
        """Output samples a..b of the mix, float32 [b - a, 2] (1.0 = full scale)."""
        if self.root is None or b <= a:
            return np.zeros((max(0, b - a), 2), np.float32)
        have_to = self.ready_at + len(self.ready)
        if self.next_in is None or not self.ready_at <= a <= have_to:
            self._seek(a)
        while self.ready_at + len(self.ready) < b:
            self._step()
        i = a - self.ready_at
        out = self.ready[i:i + (b - a)].copy()
        self.ready, self.ready_at = self.ready[i + (b - a):], b
        return out

    def _seek(self, a):
        """Start over so that output sample a comes next, heard from far enough back."""
        self.reset()
        lat = self.latency
        back = min(PREROLL_S, max(PREROLL_MIN_S, self.root.tail + PREROLL_MIN_S, self.settle))
        first = (max(0, a - int(back * RATE)) // BLOCK) * BLOCK
        self.next_in = first
        self.ready, self.ready_at = np.zeros((0, 2), np.float32), first - lat
        while self.ready_at + len(self.ready) < a:
            self._step()
            drop = min(len(self.ready), a - self.ready_at)
            self.ready, self.ready_at = self.ready[drop:], self.ready_at + drop

    def _step(self):
        pos = self.next_in
        out = self._level(self.root, pos, self.only, top=True)
        top = self.root.channels[soundfx.MASTER]
        self.scope.append((pos - top.latency, out.mean(axis=1)))
        if len(self.scope) > LEVELS_KEPT // 8:
            del self.scope[:len(self.scope) - LEVELS_KEPT // 8]
        self.next_in += BLOCK
        self.ready = np.concatenate([self.ready, out])

    # -- one block --------------------------------------------------------------------------------
    def _delayed(self, key, x, n):
        if n <= 0:
            return x
        d = self.state.get(key)
        if d is None or d.n != n:
            d = self.state[key] = Delay(n)
        return d.run(x)

    def _ramp(self, key, x, left, right):
        """x with gains going from where they ended last block to left, right."""
        was = self.state.get(key, (left, right))
        self.state[key] = (left, right)
        if was == (left, right):
            if left == right == 1.0:
                return x
            return x * np.array([left, right], np.float32)
        k = (np.arange(1, BLOCK + 1, dtype=np.float32) / BLOCK)[:, None]
        a, b = np.array(was, np.float32), np.array([left, right], np.float32)
        return x * (a + (b - a) * k)

    def _chain(self, chain, x, pos, latency, t_of, posts, post_latency, top):
        """x (whose samples are latency late) through a chain. t_of(mixed us) -> the time the
        parameters are read at."""
        for f in chain:
            switch = f.entry.get("enabled")
            if not curves.is_animated(switch):
                x, latency = f.run(self, x, pos, latency, t_of, posts, post_latency, top)
                continue
            dry, was = x.copy(), latency
            x, latency = f.run(self, x, pos, latency, t_of, posts, post_latency, top)
            x = self._switched(f.key, dry, x, latency - was, curves.on(switch, t_of((pos - latency) * US / RATE)))
        return x, latency

    def _switched(self, key, dry, wet, late, on):
        """An effect switched by keyframes: it runs all along (its echoes and followers are where they would be), and what is
        heard goes over from the sound it was given (dry, held back the `late` samples the effect takes) to its own within the
        block it is switched in - no click."""
        dry = self._delayed(key + ("dry",), dry, late)
        was = self.state.get(key + ("on",), on)
        self.state[key + ("on",)] = on
        if was == on:
            return wet if on else dry
        k = (np.arange(1, BLOCK + 1, dtype=np.float32) / BLOCK)[:, None]
        return dry + (wet - dry) * (k if on else 1.0 - k)

    def _remember(self, store, key, sample, value):
        kept = store.get(key)
        if kept is None:
            kept = store[key] = []
        kept.append((sample, value))
        if len(kept) > LEVELS_KEPT:
            del kept[:len(kept) - LEVELS_KEPT]

    def _clip(self, n, pos, posts, post_latency, latency_cap):
        """The block of one clip (n.latency late), or None when it is silent here."""
        end = n.last + n.tail + n.latency + n.pad
        if pos + BLOCK <= n.first or pos >= end:
            return None
        x = np.zeros((BLOCK, 2), np.float32)
        if n.source is not None:
            lo, hi = max(pos, n.first), min(pos + BLOCK, n.last)
            s = n.source
            if hi > lo and s.pcm is not None:
                from .audiomix import mix_window
                t = max(lo * US / RATE, s.win[0])
                x[lo - pos:hi - pos] = mix_window([s], hi - lo, t) / 32768.0
        else:
            x = self._level(n.sub, pos, None)
            if n.fades is not None:
                x = x * transitions.ramp(n.fades, (pos - n.sub.latency) * US / RATE, BLOCK, RATE)[:, None]
        if n.channels != "normal":
            x = soundfx.arrange(x, n.channels)
        if n.chain:
            start, rate = n.start_us, n.rate
            side_lat = {k: v for k, v in post_latency.items()}
            lat = n.sub.latency if n.sub else 0
            x, _ = self._chain(n.chain, x, pos, lat, lambda t: max(0.0, (t - start) * rate), posts, side_lat, False)
        return self._delayed(n.key + ("pad",), x, n.pad)

    def _level(self, lv, pos, only, top=False):
        sums, posts, post_latency = {}, {}, {}
        for cid, ch in lv.channels.items():
            lat = max([c.latency + c.pad for c in ch.clips], default=0)
            x = np.zeros((BLOCK, 2), np.float32)
            for n in ch.clips:
                got = self._clip(n, pos, posts, post_latency, ch.in_latency)
                if got is not None:
                    x = x + got
            x = self._delayed(lv.key + ("own", cid), x, ch.in_latency - lat)
            for src, part, src_latency, tag in sums.get(cid, ()):
                x = x + self._delayed(lv.key + ("route", src, cid, tag), part, ch.in_latency - src_latency)
            t_of = lv.time
            x, lat = self._chain(ch.chain, x, pos, ch.in_latency, t_of, posts, post_latency, top)
            before = x
            now = t_of((pos - lat) * US / RATE)
            names = self.names((pos - lat) * US / RATE) if ch.driven else None
            fader = ch.fader(now, names)
            pan = 0.0 if ch.kind == "master" else max(-1.0, min(1.0, soundfx.channel_number(ch.holder, "pan", 0.0, now, names)))
            x = self._ramp(lv.key + ("fader", cid), x, fader * min(1.0, 1.0 - pan), fader * min(1.0, 1.0 + pan))
            posts[cid], post_latency[cid] = x, lat
            if top and self.capture is not None and self.capture[0] == cid:
                self.capture[1](pos - lat, x)
            if top:
                peak = np.abs(x).max(axis=0)
                self._remember(self.tap, cid, pos - lat, (float(peak[0]), float(peak[1])))
            for dst, route in ch.routes:
                db = soundfx.channel_number(route, "gain", 0.0, now, names)
                g = 0.0 if db <= soundfx.SEND_OFF_DB else 10 ** (db / 20)
                part = x
                if route.get("pre"):                     # before the fader; a muted channel sends nothing
                    g *= 0.0 if ch.silent(now) else 1.0
                    part = before
                part = self._ramp(lv.key + ("send", cid, dst), part, g, g)
                sums.setdefault(dst, []).append((cid, part, lat, dst))
        return posts[only if only is not None and only in posts else soundfx.MASTER]
