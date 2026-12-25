"""Helpers of tests/test_group_sound_random.py: a project of tracks with sound settings (World), the things a user does to it and its
groups (World.do), and what has to be so after each one. Not a test file itself (no test_ prefix).

What each clip is heard at is worked out from the project alone, every clip by itself (hear(): its own tracks, one inside the other, then
the way out of the level), never with edit.py's own helpers; measured() takes the same from the real mix, where every clip has a tone of
its own, and the tests hold the two against each other. What is checked (Broken.check):

  A  every setting does its work once: a clip grouped, ungrouped, moved in or out is heard as it was, each one by itself, and a setting
     moved into a group is somewhere - in the group, or on the track it came from once the group is gone - and only there
  B  no track in a group has 獨奏 or a bus
  C  with every 獨奏 and 靜音 of the outer tracks off, and 取消群組裡的靜音 of the groups, every clip is heard
  D  grouped and ungrouped, moved in and out, grouped, deleted and undone: every clip as loud as before, and as many tracks
  E  what was not touched - the other clips, the other tracks, another project's - is just as it was

What is known and stays as it is, by its name (KNOWN: World.known counts how often each was met)."""
import copy
import json
import os
import random
import sys
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import stresskit as sk  # noqa: E402
import test_soundgraph as sg  # noqa: E402
from kiasecut import curves, edit, project  # noqa: E402

S = 1_000_000
STEP = S // 10                                   # every time in a scene is a multiple of this
TOL = 0.01                                       # of a clip's own volume, 1.0
KNOWN = {
    "partial solo": "some of the clips grouped were soloed, not all: all of them are from then on, ungrouped too (the rule of PR #125)",
    "solo beside": "a soloed clip moved into a group solos the group's track, and what else is on that one (PR #125, 已知限制)",
    "between": "a picture not picked is between the ones that are: one track more, or it would go under it (PR #125, 已知限制)",
    "F8": "a video moved in and out again comes back on a track of its own (note F8, low: not in this round)",
    "whole again": "a group cut in two shows a part of its clips: made longer or ungrouped, it has all of them again (the note's 範圍外, 0.3493 -> 0.4808)",
    "F9": "a soloed group dragged to another track leaves 獨奏 on the empty one, and a clip ungrouped goes back on that (note F9, low: not in this round)",
    "F10": "cut and not pasted, the settings are on the clipboard with the group (note F10, low: to be decided)",
    "out of a copy": "moved out of a group that is shown more than once, a clip goes where it is in the first of them: the program is not told which one "
                     "is meant. The timeline has no 移出群組 (only the layer list of a 靜態複合片段 has it, where all is one frame): random_step() does "
                     "not do it - to be mended together, when the timeline gets 移出群組 (Checks.test_out_of_a_copy fails until then)",
    "copies apart": "a sound moved into a group whose copy is on a track that does something else (or in another group): what the group's track does cannot "
                    "go into the group, that would change the copy, so the sound goes through it, too (note F3: the copy stays as it is). "
                    "random_step() does not do it (Checks.test_into_one_of_copies_apart fails as long as it is so)",
    "changed in a group": "a setting of a track in a group was changed by hand and its one sound moved into another group: deleted there, the setting is gone. "
                          "The track is empty, nobody hears it; the one of the level both came from has its own still. random_step() does not do it "
                          "(Checks.test_changed_in_a_group_and_moved_on fails as long as it is so)",
}
MEET = ("a picture's track with settings", "more on the track", "three deep", "a group cut in two", "a copy on another track", "keyframes", "dragged, then changed",
        "moved in earlier", "moved in later", "moved in where it is shown twice", "a track in a group changed", "its track changed")
DOES = ("muted", "gain", "pan", "sound_effects")
SETTINGS = ("muted", "gain", "pan", "sound_effects", "solo", "routes")


class Broken(AssertionError):
    """One of the checks does not hold after a step."""

    def __init__(self, check, why, detail=""):
        super().__init__(f"{check}: {why} {detail}")
        self.check, self.why, self.detail, self.p = check, why, detail, None


class NoStep(Exception):
    """The step means nothing here (no such clip, group or track): a shorter list of steps left out what made it."""


def keys(*pairs):
    return {"keys": [[int(round(t * 10)) * STEP, v, 0.0, 0.0, 0.0, 0.0] for t, v in pairs]}


# -- what is heard -----------------------------------------------------------------------------------------------------------
def at(v, times, default):
    return np.array([float(curves.value(v, t)) for t in times]) if curves.is_animated(v) else np.full(len(times), float(default if v is None else v))


def strip(t, times):
    """(gain of left and right [n, 2], heard or muted [n]) that track or bus t makes of a sound at these times of its own level."""
    gain, pan = at(t.get("gain"), times, 1.0), at(t.get("pan"), times, 0.0)
    both = np.stack([gain * np.minimum(1.0, 1.0 - pan), gain * np.minimum(1.0, 1.0 + pan)], 1)
    for e in t.get("sound_effects") or ():
        if e["effect"] == "balance":                 # (what a 聲像 in a group is on the track of the clip that came out of it)
            bal = at(e["params"]["bal"], times, 0.0) / 100
            both = both * np.stack([np.minimum(1.0, 1.0 - bal), np.minimum(1.0, 1.0 + bal)], 1)
            continue
        assert e["effect"] == "gain", e              # (the only one the scenes have besides: it can be worked out)
        both = both * 10 ** (e["params"]["gain"] / 20)
    return both, at(t.get("muted"), times, 0.0) == 0.0


class Desk:
    """The tracks and buses of one level as they are now (copies of what they do): which of them are heard, and where they go."""

    def __init__(self, tracks, buses=()):
        self.on = {t["id"]: {k: copy.deepcopy(t[k]) for k in SETTINGS if k in t} for t in [*tracks, *buses]}
        there = {i: [r["to"] for r in t.get("routes", [{"to": "master"}]) if r["to"] in self.on or r["to"] == "master"] for i, t in self.on.items()}
        self.routes = {i: [d for d in to if d != i] if to else ["master"] for i, to in there.items()}        # (into itself: nowhere)
        solo = {i for i, t in self.on.items() if t.get("solo")}
        self.open, self.heard = dict(self.routes), set(self.on)
        if solo:                                         # (as soundgraph._faders: with what they go through, and what goes into them)
            down, up = set(), set(solo)
            for reach, ways in ((down, lambda i: [d for j in down | solo for d in self.routes[j] if d == i]), (up, lambda i: [d for d in self.routes[i] if d in up])):
                more = True
                while more:
                    new = {i for i in self.on if i not in reach and ways(i)}
                    more = bool(new)
                    reach |= new
            for i in up - solo - down:
                self.open[i] = [d for d in self.routes[i] if d in up]
            self.heard = solo | down | up

    def way(self, tid, times, gated=False, come=()):
        """What becomes of the sound of track tid after it, up to the master [n, 2]; gated: with who is soloed (0 when it is not heard)."""
        if gated and tid not in self.heard or tid in come:           # (round in a circle: nowhere)
            return np.zeros((len(times), 2))
        out = np.zeros((len(times), 2))
        for dst in (self.open if gated else self.routes)[tid]:
            if dst == "master":
                out += 1.0
            else:
                gain, on = strip(self.on[dst], times)
                out += gain * on[:, None] * self.way(dst, times, gated, (*come, tid))
        return out


class Inst:
    """One place a clip is heard at (a group shown twice: two of them)."""

    def __init__(self, c, start, win, path, desks):
        self.id, self.name, self.start, self.win, self.path = c["id"], c["name"], start, win, path
        self.end = start + c["duration_us"]
        times = self.times = np.arange(start + STEP // 2, self.end, STEP)
        self.top = path[0][0]                            # (the track of the level itself)
        self.gain, self.on = through(path, times)
        self.solo = bool(self.top.get("solo"))
        self.way = desks[0].way(self.top["id"], times)
        gate = desks[0].way(self.top["id"], times, True)
        for (t, off, _), desk in zip(path[1:], desks[1:]):   # (獨奏 in a group: only in a project of before PR #125, or in a compound)
            gate = gate * desk.way(t["id"], times - off, True)
        shown = (times > win[0]) & (times < win[1])
        self.total = self.gain * (self.on & shown)[:, None] * gate

    def key(self):
        return self.name, self.start

    def within(self, g):
        """(where it starts in group g, its gain and whether it is heard after the tracks in g alone)."""
        n = next(n for n, (_, _, c) in enumerate(self.path) if c is g)
        gain, on = through(self.path[n + 1:], self.times)
        return self.start - self.path[n][1] - g["start_us"], gain, on


def hear(p):
    """[Inst] of every clip with a sound on the open level, those in groups and compound clips too."""
    out, desks = [], {}

    def walk(tracks, buses, off, win, path, above):
        if id(tracks) not in desks:
            desks[id(tracks)] = Desk(tracks, buses)
        for t in tracks:
            for c in t["clips"]:
                start = off + c["start_us"]
                shown = max(win[0], start), min(win[1], start + c["duration_us"])
                if shown[1] <= shown[0]:
                    continue
                here = path + [(t, off, c)]
                if c["type"] in ("audio", "video"):
                    out.append(Inst(c, start, shown, here, above + [desks[id(tracks)]]))
                elif c.get("compound"):
                    walk(c["compound"]["tracks"], (), start - c.get("source_start_us", 0), shown, here, above + [desks[id(tracks)]])
    walk(p["tracks"], p.get("buses") or project.mix_of(p).get("buses") or (), 0, (0, float("inf")), [], [])
    return out


def through(path, times):
    """What the tracks of path ([(track, its content's time 0, ...)]) make of a sound at these times of the outer level: gain, heard."""
    gain, on = np.ones((len(times), 2)), np.ones(len(times), bool)
    for t, off, *_ in path:
        g, o = strip(t, times - off)
        gain, on = gain * g, on & o
    return gain, on


def reached(p):
    """{id(track): [(track, its content's time 0) from the outermost one in]} of every track to be seen from the open level."""
    out = {}

    def walk(tracks, off, path):
        for t in tracks:
            here = path + [(t, off)]
            out.setdefault(id(t), here)
            for c in t["clips"]:
                if c.get("compound"):
                    walk(c["compound"]["tracks"], off + c["start_us"] - c.get("source_start_us", 0), here)
    walk(p["tracks"], 0, [])
    return out


# -- the real mix -------------------------------------------------------------------------------------------------------------
class Tones(sg.Base):
    """Every clip of a scene has a tone of its own: how loud each is in the mix, by itself."""
    FREQS = (300, 420, 560, 740, 980, 1300, 1700, 2200, 2900, 3700, 4700, 6100, 7900, 9700, 360, 640, 860, 1140, 1500, 1950, 2550, 3300, 4200, 5400)
    LEVEL = 0.03
    WIN = sg.SR // 10

    def runTest(self):
        pass

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        t = np.arange(sg.SR) / sg.SR
        cls.paths = []
        for f in cls.FREQS:
            cls.paths.append(os.path.join(cls.tmp.name, f"{f}.wav"))
            x = cls.LEVEL * np.sin(2 * np.pi * f * t)
            sg.write_wav(cls.paths[-1], np.stack([x, x], 1))
        hann = np.hanning(cls.WIN)
        cls.waves = {f: np.exp(-2j * np.pi * f * np.arange(cls.WIN) / sg.SR) * hann / (hann.sum() / 2) for f in cls.FREQS}

    def measured(self, p, seconds=3.0):
        """{clip's name: [each 0.1 s, left and right] its volume in the mix of project p as it is stored and read again}."""
        view = project.link(json.loads(project.dumps(p)))
        for i, c in enumerate(self.voices(view)):
            for k in c:
                k["media"]["path"] = self.paths[i]
        x = self.sound(view, seconds)
        x = x[:len(x) // self.WIN * self.WIN].reshape(-1, self.WIN, 2)
        return {c[0]["name"]: np.abs(np.einsum("nkc,k->nc", x, self.waves[f])) / self.LEVEL for c, f in zip(self.voices(view), self.FREQS)}

    @staticmethod
    def voices(p):
        """The clips of the open level with a sound, the ones of one name together."""
        out = {}
        for c in project.walk_clips(p["tracks"]):
            if c["type"] in ("audio", "video"):
                out.setdefault(c["name"], []).append(c)
        return list(out.values())

    def agree(self, p, seconds=3.0):
        """hear() says what the mix does (left out: the 0.2 s round a jump)."""
        got = self.measured(p, seconds)
        want = {name: np.zeros_like(x) for name, x in got.items()}
        for i in hear(p):
            for t, v in zip(i.times, i.total):
                if t // STEP < len(want[i.name]):
                    want[i.name][int(t // STEP)] += v
        for name, x in want.items():
            pad = np.concatenate([x[:1], x, x[-1:]])
            calm = np.maximum(np.abs(pad[2:] - x), np.abs(x - pad[:-2])).max(1) < 0.15
            off = np.abs(got[name] - x).max(1) * calm
            assert off.max(initial=0) < 0.05, f"hear() is not what is mixed: {name} {x.round(2).tolist()} {got[name].round(2).tolist()}"


def picture(kind, cid):
    c = sk.text_clip(cid, "a") if kind == "text" else sk.shape(cid) if kind == "shape" else sk.base(cid)
    c["transform"].update(scale=0.2)
    return c


def media(cid, kind, start, seconds):
    """Clip cid from `start` on, in seconds: a video, a sound, or one of the pictures that have none (image, shape, text)."""
    c = {"id": cid, "type": kind, "source_start_us": 0, "volume": 1.0, "media": {"path": "none.wav", "duration_us": S}}
    if kind == "video":
        c["media"].update(width=1920, height=1080)
        c["transform"] = sk.tf(scale=0.2)
    if kind not in ("video", "audio"):
        c = picture(kind, cid)
    return dict(c, name=cid, start_us=int(round(start * 10)) * STEP, duration_us=int(round(seconds * 10)) * STEP)


def build(scene):
    """The project of a scene: [(track's name, "video" / "audio", what it does, [(clip's name, its kind, start, seconds)])], bottom first."""
    p = project.new(1920, 1080, 30.0)
    p["tracks"] = [{"id": tid, "kind": kind, "name": tid, "clips": [media(*c) for c in clips], **copy.deepcopy(on)} for tid, kind, on, clips in scene]
    p["buses"] = [{"id": "b1", "name": "B", "gain": 0.4}]
    project.refresh_duration(p)
    return project.link(p)


def does(t):
    """What a track does to its sound, 獨奏 and buses not counted: empty when nothing."""
    return {k: t[k] for k in DOES if t.get(k) not in (None, False, []) and t[k] != {"gain": 1.0, "pan": 0.0}.get(k)}


def settings(t, but=()):
    """Everything of track t but its clips (and these keys), to compare."""
    return json.dumps({k: v for k, v in t.items() if k != "clips" and k not in but}, sort_keys=True, ensure_ascii=False)


# -- the steps ----------------------------------------------------------------------------------------------------------------
class World:
    """A project, the names its groups and tracks go by in the steps (G1, G2 ... and N1, N2 ... in the order they are made), which track
    each track in a group came from - by the track itself, not its id - and the settings that are away in a group."""

    def __init__(self, scene, other=()):
        self.p, self.other = build(scene), other
        self.names = {}                                  # {id(track): (the track, its name)}
        self.origin = {}                                 # {id(a track in a group): [the tracks its clips came from]}
        self.away = []                                   # [Away]
        self.off = []                                    # [(the track a group was on, what that did, the new one it was put on)]
        self.known, self.made, self.done, self.met = Counter(), Counter(), Counter(), Counter()        # (met: MEET)
        for t in self.p["tracks"]:
            self.names[id(t)] = t, t["name"]
        self.now = hear(self.p)

    # finding things by name
    def tracks(self):
        return [path[-1][0] for path in reached(self.p).values()]

    def track(self, name):
        for t in self.tracks():
            if self.names[id(t)][1] == name:
                return t
        raise NoStep(name)

    def label(self, t):
        if id(t) not in self.names:
            self.made["N"] += 1
            self.names[id(t)] = t, f"N{self.made['N']}"
        return self.names[id(t)][1]

    def clips(self):
        """[(track, clip)] of the open level, those in its groups too, each once."""
        seen, out = set(), []
        for t in project.all_tracks(self.p["tracks"]):
            for c in t["clips"]:
                if id(c) not in seen:
                    seen.add(id(c))
                    out.append((t, c))
        return out

    def find(self, name):
        for t, c in sorted(self.clips(), key=lambda tc: tc[1]["id"] != self.meant):
            if c["name"] == name:
                return t, c
        raise NoStep(name)

    def group(self, name):
        t, g = self.find(name)
        if not project.is_group(g):
            raise NoStep(name)
        return t, g

    def named(self, g):
        self.made["G"] += 1
        g["name"] = f"G{self.made['G']}"
        return g

    def outermost(self, t):
        return next(iter(reached(self.p)[id(t)]))[0]

    def inside(self, g):
        """The tracks in group g, and in the ones in it (and in what was one: a compound clip)."""
        return [t for ct in g["compound"]["tracks"] for t in [ct] + [x for c in ct["clips"] if c.get("compound") for x in self.inside(c)]]

    def from_tracks(self, tracks):
        """The tracks the clips on these came from, and those the ones on them came from."""
        out, todo = [], list(tracks)
        while todo:
            for h in self.origin.get(id(todo.pop()), ()):
                if not any(h is x for x in out):
                    out.append(h)
                    todo.append(h)
        return out

    def clone(self):
        """This world again, of the project stored and read."""
        w = copy.copy(self)
        w.p = project.link(json.loads(project.dumps(self.p)))
        same = {}
        for kid, comp in self.p["compounds"].items():
            same.update((id(a), b) for a, b in zip(comp["tracks"], w.p["compounds"][kid]["tracks"]))
        dead = lambda t: same.setdefault(id(t), t)       # (one that is not in the project any more stands for itself)
        w.names = {id(dead(t)): (dead(t), name) for t, name in self.names.values()}
        w.origin = {id(same[i]): [dead(h) for h in hs] for i, hs in self.origin.items() if i in same}
        w.keep = list(same.values())
        w.away = [a.moved_to(dead) for a in self.away]
        w.off = [(dead(a), was, dead(b)) for a, was, b in self.off]
        w.known, w.made = self.known, Counter(self.made)
        w.now = hear(w.p)
        return w

    # doing them
    def do(self, step):
        """One step, (its name, *what with): done as the window does it, then everything that has to be so. EditError: refused."""
        name, *args = step
        self.before = self.now
        self.desk = Desk(self.p["tracks"], self.p.get("buses") or project.mix_of(self.p).get("buses") or ())
        self.was = {id(t): (t, settings(t), does(t), [c["id"] for c in t["clips"]]) for t in self.tracks()}
        self.on = {c["id"]: t for t, c in self.clips()}
        self.whole = self.hosts = self.passed = ()
        self.gates = not (any(t.get("solo") for t in self.p["tracks"]) and any(self.fed(t) for t in self.p["tracks"]))
        try:
            getattr(self, "do_" + name)(*args)
        except Broken as exc:
            exc.p = exc.p or project.dumps(self.p)       # (what it was like then, to be mixed: report())
            raise
        self.done[name] += 1

    def look(self):
        """After an edit: the project linked as the window links it, and heard again."""
        project.refresh_duration(self.p)
        project.link(self.p)
        self.now = hear(self.p)
        for t in self.tracks():
            self.label(t)

    def finish(self, touched=(), moved=(), solo=None, ways=None, cut=False, ripple=()):
        """What has to be so after an edit: see match(), untouched(), settled(), outer(), unmuted()."""
        self.match(moved, solo, ways, ripple)
        self.untouched(touched)
        self.settled(cut)
        self.outer()
        self.unmuted()

    def match(self, moved, solo, ways, ripple=()):
        """Each clip heard before is heard now, through the same: volume by itself, 獨奏 and way out. moved: ids of clips (a group: all in
        it) that were put somewhere else: solo and ways ([track ids of before]) say what is theirs now. ripple: tracks whose clips moved."""
        moved = set(moved)
        mine = lambda i: any(c["id"] in moved for _, _, c in i.path)
        names = {i.name for i in self.before if mine(i)}
        shared = sum(map(mine, self.before)) > len(names)  # (a group shown more than once, or cut in two: they are in all of them)
        left = [i for i in self.now if not any(i.top is t for t in ripple)]
        met = set()
        for b in sorted(self.before, key=mine):          # (what was left alone first: it is to be there just as it was)
            if any(b.top is t for t in ripple):
                continue
            check = "A" if mine(b) else "E"
            there = [i for i in left if i.key() == b.key()]
            if not there:
                if mine(b) and shared:
                    continue
                raise Broken(check, "a clip is gone", b.key())
            want = [b.way] if ways is None or not mine(b) else [self.desk.way(i, b.times) for i in ways]
            astray = lambda i: min(float(np.abs(i.way - w).max(initial=0)) for w in want) > TOL
            want_solo = solo if solo is not None and mine(b) else b.solo
            other_solo = lambda i: i.solo != want_solo and not (mine(b) and i.solo and self.left_soloed(i.top))
            a = min(there, key=lambda i: (self.apart(b, i) > TOL, other_solo(i), astray(i), i.path[0][2]["id"] != b.path[0][2]["id"], i.id != b.id, i.win != b.win,
                                          float(np.abs(i.total - b.total).max(initial=0))))
            if mine(b) and shared and (self.apart(b, a) > TOL or other_solo(a) or astray(a)):
                continue                                 # (one of the places it was at is the one that counts)
            left.remove(a)
            met.add(b.name)
            if self.apart(b, a) > TOL:
                raise Broken(check, "a clip's volume changed", f"{b.name} at {b.start / S}: {self.said(b)} -> {self.said(a)}")
            if mine(b):
                if other_solo(a):
                    raise Broken(check, "a clip's 獨奏 is wrong", f"{b.name}: {b.solo} -> {a.solo}, wanted {want_solo}")
                self.known["F9"] += a.solo != want_solo
                if astray(a):
                    raise Broken(check, "a clip goes out another way", f"{b.name}: {b.way[0].round(3)} -> {a.way[0].round(3)}, wanted {[w[0].round(3).tolist() for w in want]}")
            elif a.solo and not b.solo and self.host is not None and any(a.top is x for x in (self.host, *self.hosts)):
                self.known["solo beside"] += 1
            elif self.beside(a, b):
                self.known["whole again"] += 1
            elif self.gates and np.abs(a.total - b.total).max(initial=0) > TOL:
                raise Broken(check, "a clip left alone is not as loud as it was", f"{b.name}: {b.total[:, 0].round(2)} -> {a.total[:, 0].round(2)}")
        for name in sorted(names - met):
            raise Broken("A", "a clip's volume changed", f"{name}: {[self.said(i) for i in self.before if i.name == name]} -> {[self.said(i) for i in self.now if i.name == name]}")
        extra = [i for i in left if i.name not in names or not shared and self.copies < 2]
        hidden = [i for i in extra if self.cut_away(i)]
        self.known["whole again"] += len(hidden)
        if len(extra) > len(hidden):
            raise Broken("E", "a clip is heard once more", next(i for i in extra if i not in hidden).key())

    def left_soloed(self, t):
        """Whether t was an empty track with 獨奏 before the step."""
        was = self.was.get(id(t))
        return was is not None and not was[3] and bool(json.loads(was[1]).get("solo"))

    def cut_away(self, i):
        """Whether i is of a part of a group that was cut away: it was in that group already, and is shown now that it is longer (or, `whole`,
        now that it is taken apart)."""
        return i.name in self.whole or self.on.get(i.id) is i.path[-1][0] and any(c["id"] in self.on for _, _, c in i.path[:-1])

    # the step's own: the names of the clips in a group cut in two that is taken apart; how many clips show the group; the track it is on,
    # when what else is on that may be soloed with it; and whether what is left alone is heard as before (not when a soloed track was
    # deleted, 獨奏 went with it - nor with 獨奏 where tracks are sent into tracks: what a soloed one goes through is heard with it, and
    # that is other tracks once its clip is somewhere else). hosts: more tracks as host - the one its group is on after the step. passed: the
    # tracks in the same group that what the group's track did may go to, and come back from (and the ones its copies are on: it leaves
    # those, too). meant: the id of the clip meant, when more have its name
    meant = None
    whole, copies, host, hosts, passed, gates, dragged = (), 1, None, (), (), True, False

    def beside(self, a, b):
        """Whether a (b before) shows more than before of the same: its group was made longer, or taken apart."""
        shown = (b.times > b.win[0]) & (b.times < b.win[1])
        return (a.win[0] < b.win[0] or a.win[1] > b.win[1]) and np.abs((a.total - b.total)[shown]).max(initial=0) <= TOL

    @staticmethod
    def apart(a, b):
        if len(a.times) != len(b.times):
            return 9.0
        return max(float(np.abs(a.gain - b.gain).max(initial=0)), float((a.on != b.on).any()))

    @staticmethod
    def said(i):
        v = (i.gain * i.on[:, None]).round(2)
        return v[0].tolist() if (v == v[0]).all() else v[:, 0].tolist()

    def untouched(self, touched):
        """The tracks but these do what they did, and are there."""
        there = {id(t) for t in self.tracks()}
        for i, (t, was, _, clips) in self.was.items():
            if any(t is x for x in touched):
                continue
            if i not in there:
                if clips:
                    raise Broken("E", "another track is gone", self.names[i][1])
                raise Broken("E", "another, empty track is gone", self.names[i][1])
            if any(t is x for x in self.passed) and settings(t, DOES) == settings(json.loads(was), DOES):
                continue                                 # (what it does to its sound: match() has heard each clip of it)
            if settings(t) != was:
                raise Broken("E", "another track's settings changed", f"{self.names[i][1]}: {was} -> {settings(t)}")

    def sounding(self, tracks):
        """Those of these tracks with a clip that hear() has: what changes on them is looked at clip by clip."""
        on = {id(t) for i in self.now for t, *_ in i.path}
        return [t for t in tracks if id(t) in on]

    def fed(self, t):
        return any(r["to"] == t["id"] for x in self.p["tracks"] if x is not t for r in x.get("routes", ()))

    def settled(self, cut):
        """The settings that went into a group are somewhere: see Away."""
        paths = reached(self.p)
        for t, _, had, clips in self.was.values():
            if had and not does(t) and id(t) in paths and not any(a.home is t for a in self.away):
                gone = [i for i in clips if i in self.on]
                new = next((path for path in paths.values() for c in path[-1][0]["clips"] if c["id"] in gone and len(path) > 1), None)
                if new is not None:
                    self.away.append(Away(t, new, gone, {c["name"] for _, c in self.clips() if c["id"] in gone}))
        self.away = [a for a in self.away if a.look(self, paths, cut)]

    def outer(self):
        """B"""
        for t in self.tracks():
            if not any(t is x for x in self.p["tracks"]) and {"solo", "routes", "output", "sends"} & set(t):
                raise Broken("B", "a track in a group has 獨奏 or a bus", settings(t))

    def unmuted(self):
        """C"""
        q = project.link(json.loads(project.dumps(self.p)))
        for t in q["tracks"]:
            t.pop("solo", None)
            t.pop("muted", None)
        edit.unmute_inside(q, [c["id"] for t in q["tracks"] for c in t["clips"] if project.is_group(c)])
        for i in hear(q):
            shown = (i.times > i.win[0]) & (i.times < i.win[1])
            if not any(c["type"] == "compound" for _, _, c in i.path) and i.total[shown].min(initial=1) < 1e-6 < i.gain[shown].min(initial=1):
                raise Broken("C", "a clip is not heard with everything on", i.name)

    # the steps themselves
    def moved(self, ids, new):
        """After a step that put clips ids on other tracks: where each came from. Returns the tracks they are on now."""
        out = []
        for t, c in self.clips():
            if c["id"] in ids and t is not self.on[c["id"]]:
                here = self.origin.setdefault(id(t), []) if len(reached(self.p)[id(t)]) > 1 else []
                if new and not any(h is self.on[c["id"]] for h in here):
                    here.append(self.on[c["id"]])
                out.append(t)
        return out

    def shown(self, g):
        return sum(1 for path in self.places(g) if path) if g is not None else 1

    def places(self, g):
        out = []

        def walk(tracks):
            for t in tracks:
                for c in t["clips"]:
                    if c.get("compound"):
                        if c["compound_id"] == g["compound_id"]:
                            out.append(c)
                        walk(c["compound"]["tracks"])
        walk(self.p["tracks"])
        return out

    def holding(self, g):
        """The tracks of the level that show the content of group g, at any depth."""
        return [t for t in self.p["tracks"] if any(k is c for k in self.places(g) for c in project.walk_clips([t]))]

    def do_group(self, names):
        picked = [self.find(n) for n in names]
        ids = [c["id"] for _, c in picked]
        nested = len(reached(self.p)[id(picked[0][0])]) > 1
        loud = [t for t, c in picked if c["type"] in ("audio", "video", "group", "compound")]
        solo = any(t.get("solo") for t in loud)
        partial = not nested and solo and not all(t.get("solo") for t in loud)
        self.known["partial solo"] += partial
        quiet = [t for t, _ in picked if not any(t is x for x in loud)]
        self.met["a picture's track with settings"] += bool(loud and any(does(t) or t.get("solo") for t in quiet))
        self.met["more on the track"] += any(c["name"] not in names for t in loud for c in t["clips"])
        self.met["keyframes"] += any(curves.is_animated(v) for t in loud for v in does(t).values())
        g = self.named(edit.make_group(self.p, self.p, ids))
        self.look()
        self.moved(ids, True)
        self.met["three deep"] += max(map(len, reached(self.p).values())) > 3
        self.copies, self.host = 1, None
        touched = [t for t, _ in picked] + [self.find(g["name"])[0]]
        self.finish(touched, ids, None if nested else solo, None if nested else [t["id"] for t in loud])
        for t in loud:                                   # (moved, not copied)
            if not t["clips"] and not self.fed(t) and (does(t) or t.get("solo")):
                raise Broken("A", "a track left empty still has its settings", f"{self.names[id(t)][1]}: {settings(t)}")
        return partial

    def not_shown(self, c):
        """The name of clip c (and of those in it) when it was in the part of its group that was cut away: moved, it is heard."""
        inside = [k["name"] for t in (c.get("compound") or {}).get("tracks", ()) for k in project.walk_clips([t])]
        return () if any(any(x is c for _, _, x in i.path) for i in self.before) else {c["name"], *inside}

    def cut_names(self, g):
        return {c["name"] for t in self.inside(g) for c in t["clips"]} if self.met["a group cut in two"] else ()

    def do_ungroup(self, name):
        t, g = self.group(name)
        self.whole = self.cut_names(g)
        host, homes = self.outermost(t), self.from_tracks(g["tracks"])
        self.copies, self.host = self.shown(g), None
        whose = [c["id"] for ct in g["tracks"] for c in ct["clips"]]
        solo, ways = bool(host.get("solo")), [host["id"]] + [h["id"] for h in homes if any(h is x for x in self.p["tracks"])]
        if host is not t:                                # (in a group: its clips stay in that one)
            solo = ways = None
        edit.ungroup(self.p, self.p, g["id"])
        self.look()
        self.moved(whose, False)
        for x, c in self.clips():                        # (into the group round it: they came from where they came from - a copy, too)
            old = self.on.get(c["id"]) or next((ct for ct in g["tracks"] if any(k["name"] == c["name"] for k in ct["clips"])), None)
            if (c["id"] in whose or c["id"] not in self.on) and old is not None and x is not old and len(reached(self.p)[id(x)]) > 1:
                here = self.origin.setdefault(id(x), [])
                here += [h for h in self.origin.get(id(old), ()) if h is not x and not any(h is y for y in here)]
        self.finish([t, host] + homes + self.inside(g), [g["id"]], solo, ways)

    def do_in(self, name, group):
        t, c = self.find(name)
        gt, g = self.group(group)
        top, host = self.outermost(t), self.outermost(gt)
        self.copies, self.host = max(self.shown(g), self.shown(c) if c.get("compound") else 1), host
        solo = bool(host.get("solo") or top.get("solo"))
        if c["type"] not in ("audio", "video", "group", "compound"):
            solo = bool(host.get("solo"))
            partial = False
        else:
            partial = bool(host.get("solo")) != bool(top.get("solo"))
        touched = [t, top, gt, host] + self.inside(g)
        if top is t and host is gt:
            self.met["moved in earlier"] += c["start_us"] < g["start_us"]
            self.met["moved in later"] += edit.end(c) > edit.end(g)
        self.met["moved in where it is shown twice"] += self.shown(g) > 1
        self.whole = self.not_shown(c)
        on = [(gt, g)] + self.chain(gt)
        self.passed = self.sounding(self.inside(on[-1][1])) + [x for x, k in self.clips() if any(k is y for _, h in on for y in self.places(h))]
        edit.move_into_group(self.p, self.p, [c["id"]], g["id"])
        self.look()
        self.moved([c["id"]], True)
        self.off += [(x, self.was[id(x)][1], self.find(k["name"])[0]) for x, k in on if self.find(k["name"])[0] is not x]
        self.hosts = [self.outermost(self.find(g["name"])[0])]
        self.finish(touched, [c["id"]], solo, [host["id"]])
        return partial

    def do_out(self, name):
        t, c = self.find(name)
        host, homes = self.outermost(t), self.from_tracks([t])
        if host is t:
            raise NoStep(name)
        on = self.chain(t)
        self.passed, put = [x for x in self.inside(on[-1][1]) if x["clips"]], [o for o in self.off if any(o[2] is x for x, _ in on)]
        self.copies, self.host, self.whole = 1, None, self.not_shown(c)
        edit.move_out_of_group(self.p, self.p, [c["id"]])
        self.look()
        back = [y for a, was, b in put if not any(x is b for x in self.tracks())        # (the group is on the one it was put off again: as it was)
                for y in (b, *([a] if settings(a) == was else []))]
        self.finish([t, host] + homes + back, [c["id"]], bool(host.get("solo")) if c["type"] in ("audio", "video", "group", "compound") else None,
                    [host["id"]] + [h["id"] for h in homes if any(h is x for x in self.p["tracks"])])

    def chain(self, t):
        """The groups round track t, and the track each is on: [(track, group)], the innermost first."""
        out = []
        while True:
            at = next(((x, c) for x, c in self.clips() if project.is_group(c) and any(y is t for y in c["tracks"])), None)
            if at is None:
                return out
            out.append(at)
            t = at[0]

    def without(self, ids):
        """The clips heard before, less these (and what is in them)."""
        self.before = [i for i in self.before if not any(c["id"] in ids for _, _, c in i.path)]

    def gone(self, name, how, kept=False):
        t, g = self.find(name)
        host = self.outermost(t)
        homes = self.from_tracks([t] + (self.inside(g) if g.get("compound") else []))
        ids, touched, ripple = [g["id"]], [t, host] + homes, []
        if how == "track":
            if t is not host:
                raise NoStep(name)
            self.gates = self.gates and not t.get("solo") and not self.fed(t)
            ids = [c["id"] for c in t["clips"]]
            for c in t["clips"]:
                touched += self.inside(c) + self.from_tracks(self.inside(c)) if c.get("compound") else []
            edit.delete_tracks(self.p, [t["id"]])
        elif how == "ripple":
            ripple = [host] + [x for _, h in self.chain(t) for x in self.holding(h)]
            edit.ripple_delete(self.p, ids)
        else:
            edit.delete_many(self.p, ids, kept)
        self.without(ids)
        self.look()
        if json.loads(self.was[id(host)][1]).get("solo") and not any(host is x for x in self.p["tracks"]):
            self.gates = False                           # (獨奏 went with it, as with a track deleted)
        self.copies, self.host = 1, None
        self.finish(touched + (self.inside(g) if g.get("compound") else []), cut=kept, ripple=ripple)

    def do_delete(self, name, how="delete"):
        """how: delete, ripple (波紋刪除), track (the track it is on goes)."""
        self.gone(name, how)

    def do_cut(self, name):
        self.known["F10"] += 1
        self.group(name)
        self.gone(name, "delete", True)

    def do_cut_paste(self, name, how="cut"):
        """Cut (how "copy": copied, then deleted) and pasted at the same time: all is heard as before - or, when the track it was on went
        with it (made for it), the group as on any track it is pasted on."""
        t, g = self.group(name)
        if self.outermost(t) is not t or self.shown(g) > 1:
            raise NoStep(name)
        touched = [t] + self.from_tracks(self.inside(g)) + self.inside(g)
        held, order = edit.copy_clips(self.p, [g["id"]]), [self.origin.get(id(x), []) for x in self.inside(g)]
        edit.delete_many(self.p, [g["id"]], kept=how == "cut")
        new = edit.paste_clips(self.p, self.p, held, g["start_us"])[0]
        for a in self.away:
            a.renew(self.inside(g), self.inside(new))
        self.origin.update((id(x), o) for x, o in zip(self.inside(new), order))
        self.look()
        if self.find(name)[0] is t:
            self.copies, self.host = 1, None
            self.finish(touched)
        else:
            sources = [i for i in self.before if any(c is g for _, _, c in i.path)]
            self.without([g["id"]])
            self.copied(new, sources, g, touched + [self.find(name)[0]], self.find(name)[0])
            self.settled(False)

    def do_duplicate(self, name):
        """Ctrl+D: a copy of the group, that shows the same."""
        t, g = self.group(name)
        if self.outermost(t) is not t:
            raise NoStep(name)
        new = self.named(edit.duplicate_clips(self.p, self.p, [g["id"]])[0])
        self.look()
        self.copied(new, [i for i in self.before if any(c is g for _, _, c in i.path)], g)

    def do_alt_drag(self, name, rows, tenths=0):
        """Alt and dragged: a copy of the group on another track, that shows the same."""
        t, g = self.group(name)
        if self.outermost(t) is not t:
            raise NoStep(name)
        new = self.named(edit.duplicate_moved(self.p, self.p, [g["id"]], tenths * STEP, rows)[0])
        self.look()
        self.met["a copy on another track"] += self.find(new["name"])[0] is not t
        self.copied(new, [i for i in self.before if any(c is g for _, _, c in i.path)], g)

    def copied(self, new, sources, g, touched=(), host=None, elsewhere=False):
        """`new` is a copy of g (whose clips were heard as sources): each of its clips goes through what is in the group and its new track
        (host: which is soloed as the group was). elsewhere: in another project, where a part of it that was cut away here is there."""
        mine = [i for i in self.now if any(c is new for _, _, c in i.path)]
        self.now, now = [i for i in self.now if i not in mine], self.now
        self.copies, self.host = 1, host
        self.match((), None, None)
        self.untouched(touched)
        self.now = now
        was = [(i.name, *i.within(g)) for i in sources]
        hidden = {c["name"] for t in self.inside(new) for c in t["clips"]} - {b[0] for b in was}
        for a in mine:
            if elsewhere and a.name in hidden:
                self.known["whole again"] += 1
                continue
            start, gain, on = a.within(new)
            if not any(b[:2] == (a.name, start) and np.abs(gain - b[2]).max(initial=0) <= TOL and (on == b[3]).all() for b in was):
                raise Broken("A", "a clip in the copy is not as loud as in the group", a.name)

    def do_split(self, name, tenths):
        """Cut in two, tenths of a second from its start on."""
        t, g = self.group(name)
        if self.outermost(t) is not t:
            raise NoStep(name)
        self.named(edit.split(self.p, g["id"], g["start_us"] + tenths * STEP))
        self.met["a group cut in two"] += 1
        self.look()
        self.untouched(())
        for b in self.before:
            whole, halves = ([i for i in there if i.key() == b.key()] for there in (self.before, self.now))
            if not halves or np.abs(sum(i.total for i in halves) - sum(i.total for i in whole)).max(initial=0) > TOL:
                raise Broken("A", "a clip is not as loud in the two halves", b.name)
        self.settled(False)

    def do_drag(self, name, rows, tenths=0):
        """The group (or clip) onto another track of the level: rows down the screen, tenths of a second later."""
        t, c = self.find(name)
        if self.outermost(t) is not t:
            raise NoStep(name)
        edit.move_many(self.p, [c["id"]], tenths * STEP, rows)
        self.dragged = project.is_group(c)
        self.met["a copy on another track"] += project.is_group(c) and self.shown(c) > 1
        self.before = [i for i in self.before if not any(x is c for _, _, x in i.path)]
        self.look()
        now, self.now = self.now, [i for i in self.now if not any(x is c for _, _, x in i.path)]
        self.match((), None, None)
        self.now = now
        self.untouched(())
        self.settled(False)

    def do_set(self, name, key, value):
        """A setting of a track, by hand: one of the level's, or one in a group."""
        t = self.track(name)
        if key in ("solo", "routes") and self.outermost(t) is not t:
            raise NoStep(name)
        self.met["a track in a group changed"] += self.outermost(t) is not t
        self.met["its track changed"] += any(project.is_group(c) for c in t["clips"])
        self.met["dragged, then changed"] += self.dragged
        t.pop(key, None)
        if value is not None:
            t[key] = copy.deepcopy(value)
        self.look()
        self.away = [a for a in self.away if a.home is not t]      # (it is the user's now)
        self.settled(False)
        self.outer()

    def do_new_track(self, name, kind):
        """Empty track `name` deleted, and a new one made: it may get the very same id."""
        t = self.track(name)
        if t["clips"] or self.outermost(t) is not t:
            raise NoStep(name)
        edit.delete_tracks(self.p, [t["id"]])
        edit.add_track(self.p, kind)
        self.look()
        self.away = [a for a in self.away if a.home is not t]

    def do_clean(self):
        """清除空軌道"""
        edit.remove_empty_tracks(self.p)
        self.look()
        self.settled(False)

    def do_compound(self, name):
        """The group made a compound clip (自己的大小): as loud as it was."""
        t, g = self.group(name)
        touched = [t, self.outermost(t)] + self.inside(g) + self.from_tracks([t] + self.inside(g))
        edit.set_canvas(self.p, g["compound_id"], True)
        self.look()
        self.copies, self.host = 1, None
        self.finish(touched)

    def do_reopen(self):
        """Stored and read again."""
        w = self.clone()
        self.p, self.names, self.origin, self.away, self.off, self.now, self.keep = w.p, w.names, w.origin, w.away, w.off, w.now, w.keep
        self.copies, self.host = 1, None
        self.match((), None, None)

    def do_other(self, name, then=None):
        """The group copied, and pasted into another project whose tracks have the same ids; there it is deleted or ungrouped."""
        q = self.pasted_elsewhere(name)
        try:
            self.elsewhere(q, name, then)
        except Broken as exc:
            exc.p = project.dumps(q.p)
            raise

    def pasted_elsewhere(self, name):
        if not self.other:
            raise NoStep(name)
        return World([(tid, kind, on, [(f"q{c}", *more) for c, *more in clips]) for tid, kind, on, clips in self.other])

    def elsewhere(self, q, name, then):
        t, g = self.group(name)
        held, inner = edit.copy_clips(self.p, [g["id"]]), [i for i in self.before if any(c is g for _, _, c in i.path)]
        start = 25 * STEP
        q.before, q.desk = q.now, Desk(q.p["tracks"], q.p["buses"])
        q.was = {id(x): (x, settings(x), does(x), [c["id"] for c in x["clips"]]) for x in q.tracks()}
        q.on = {}
        new = edit.paste_clips(q.p, q.p, held, start)[0]
        q.look()
        q.copied(new, inner, g, elsewhere=True)
        if then is None:
            return
        clear = {i: settings(x) for i, (x, *_) in q.was.items()}
        q.before, q.desk = q.now, Desk(q.p["tracks"], q.p["buses"])
        q.was = {id(x): (x, settings(x), does(x), [c["id"] for c in x["clips"]]) for x in q.tracks()}
        q.on, q.whole = {c["id"]: x for x, c in q.clips()}, self.cut_names(g)
        landed = q.find(name)[0]
        if then == "ungroup":
            edit.ungroup(q.p, q.p, new["id"])
            q.look()
            q.match([new["id"]], bool(q.desk.on[landed["id"]].get("solo")), [landed["id"]])
        else:
            edit.delete_many(q.p, [new["id"]])
            q.without([new["id"]])
            q.look()
            q.match((), None, None)
        for i, was in clear.items():
            t = q.was[i][0]
            if then == "ungroup" and t is landed and not any(x.top is t for x in q.now) and \
                    settings(t) == settings(json.loads(was), ("solo",)):
                continue                                 # (獨奏 goes along with the clips, as in the project itself: match())
            if settings(t) != was:
                raise Broken("E", "a track of another project changed", f"{q.names[i][1]}: {was} -> {settings(q.was[i][0])}")

    # D: there and back, in a copy of the project
    def back(self, was, w, partial, why):
        """World w is as this one was, before."""
        if len(w.p["tracks"]) != len(self.p["tracks"]):
            if why is None and not partial:
                raise Broken("D", "not as many tracks", f"{len(self.p['tracks'])} -> {len(w.p['tracks'])}")
            self.known[why or "partial solo"] += 1
        if partial:
            return
        apart = why == "F8" or not w.gates               # (on a track of its own, a soloed one is not sent through it any more: by itself)
        loud = (lambda i: i.gain * i.on[:, None] * i.way) if apart else lambda i: i.total
        left = list(w.now)
        for b in was:
            there = [i for i in left if i.key() == b.key()]
            a = min(there, key=lambda i: float(np.abs(loud(i) - loud(b)).max(initial=0)), default=None)
            if a is not None and self.beside(a, b):
                self.known["whole again"] += 1
            elif a is None or np.abs(loud(a) - loud(b)).max(initial=0) > TOL:
                raise Broken("D", "a clip is not as loud as before", f"{b.name}: {loud(b)[:, 0].round(2)} -> {loud(a)[:, 0].round(2) if a else None}")
            left.remove(a)

    def between(self, names):
        """Whether a picture not picked is over one that is and under the topmost of those: ungrouped, it cannot go back under it."""
        t0, ids = self.find(names[0])[0], {self.find(n)[1]["id"] for n in names}
        path = reached(self.p)[id(t0)]
        holder = self.p["tracks"] if len(path) == 1 else next(g for _, g in self.clips() if any(x is t0 for x in g.get("tracks", ())))["tracks"]
        rows = [t["clips"] for t in holder if t["kind"] == "video"]
        used = [i for i, row in enumerate(rows) if any(c["id"] in ids for c in row)]
        return any(c["start_us"] < edit.end(q) and q["start_us"] < edit.end(c) for i in used for c in rows[i] if c["id"] in ids
                   for row in rows[i + 1:used[-1] + 1] for q in row if q["id"] not in ids)

    def do_there_and_back(self, names):
        w, between, partial = self.clone(), self.between(names), False
        for _ in range(2):
            partial = w.step("group", names) or partial
            w.step("ungroup", f"G{w.made['G']}")
        self.back(self.now, w, partial, "between" if between else None)

    def step(self, name, *args):
        """do(), and what it says."""
        self.said_back = None
        fn = getattr(self, "do_" + name)
        try:
            setattr(self, "do_" + name, lambda *a: setattr(self, "said_back", fn(*a)))
            self.do((name, *args))
        finally:
            delattr(self, "do_" + name)
        return self.said_back

    def do_in_and_out(self, name, group):
        t, c = self.find(name)
        if self.outermost(t) is not t or c.get("compound"):
            raise NoStep(name)
        w = self.clone()
        w.meant = c["id"]
        partial = w.step("in", name, group)
        w.step("out", name)
        self.back(self.now, w, partial, "F8" if t["kind"] == "video" else None)

    def do_undone(self, names):
        """Grouped, deleted, and both undone, by the history of the window."""
        w = self.clone()
        ids = [w.find(n)[1]["id"] for n in names]
        was, history = sk.canonical(w.p), edit.History(w.p)
        g = history.do("group", lambda p: edit.make_group(p, p, ids))
        there = sk.canonical(w.p)
        history.do("delete", lambda p: edit.delete_many(p, [g["id"]]))
        for want in (there, was):
            history.undo()
            if sk.canonical(w.p) != want:
                raise Broken("D", "undone, the project is not as it was")
        w.look()
        self.back(self.now, w, False, None)


class Away:
    """Settings of track `home` that went into a group with its clips (ids): they are on the track in the group those are on now (path),
    or on that track's own way into the next. When that is gone and the clips with it, `home` has them again, if it was left alone."""

    def __init__(self, home, path, ids, names):
        self.home, self.path, self.ids, self.names, self.loose = home, path, ids, names, False
        self.hold(path)

    TIMES = np.arange(STEP // 2, 3 * S, STEP)

    def hold(self, path):
        self.path, self.gain = path, through(path, self.TIMES)

    def moved_to(self, there):
        a = copy.copy(self)
        a.home, a.path = there(self.home), [(there(t), off) for t, off in self.path]
        return a

    def renew(self, old, new):
        self.path = [(next((b for a, b in zip(old, new) if a is t), t), off) for t, off in self.path]

    def look(self, world, paths, cut):
        """After a step: whether they are still away."""
        if id(self.home) not in paths or self.home["clips"] and not project.is_group(self.home["clips"][0]) or world.fed(self.home):
            return False
        out = next((path for path in paths.values() if any(c["id"] in self.ids for c in path[-1][0]["clips"])), None)
        if out is not None:
            if len(out) == 1:                            # (taken out again, with what is done to it)
                return False
            self.hold(out)
            return True
        t = self.path[-1][0]
        if id(t) in paths:                               # (the track in the group is there, whatever became of the clip)
            self.hold(paths[id(t)])
            return True
        if cut:
            return False
        if any(c["id"] in self.ids for c in t["clips"]) and any(i.id in self.ids for i in world.now):
            return False
        if does(self.home):
            others = sum(any(h is self.home for h in hs) for hs in world.origin.values())        # (tracks in groups that came from it)
            if not self.loose and others < 2 and not world.was[id(self.home)][2]:
                got = through([(self.home, paths[id(self.home)][-1][1])] + paths[id(self.home)][:-1], self.TIMES)
                if np.abs(got[0] - self.gain[0]).max() > TOL or (got[1] != self.gain[1]).any():
                    raise Broken("A", "a track has other settings back than its clips went through",
                                 f"{world.names[id(self.home)][1]}: {self.gain[0][0].round(3)} -> {got[0][0].round(3)}")
            return False
        for outer, _ in reversed(self.path[:-1]):        # (gone, but the group round it is there: until that one goes)
            if id(outer) in paths and len(paths[id(outer)]) > 1:
                self.path, self.loose, self.ids = paths[id(outer)], True, []
                return True
        if self.home["clips"] or np.abs(self.gain[0] - 1).max() <= TOL and self.gain[1].all():
            return False
        if any(c["name"] in self.names and does(path[0][0]) for path in paths.values() if len(path) == 1 for c in path[0][0]["clips"]):
            return False                                 # (of a group cut in two: with a copy of the clip, on the track that one is on)
        for t in world.from_tracks([self.home]) if len(paths[id(self.home)]) > 1 else ():     # (they are further out: where those of that track came from)
            if any(t is x for x in world.p["tracks"]):
                got = through([(t, 0)], self.TIMES)
                if np.abs(got[0] - self.gain[0]).max() <= TOL and (got[1] == self.gain[1]).all():
                    return False
        raise Broken("A", "a track's settings are gone for good", world.names[id(self.home)][1])


# -- scenes and steps at random -----------------------------------------------------------------------------------------------
def random_scene(r, tones=12):
    """2 - 5 tracks: videos, pictures and sounds mixed, with settings of their own (some with keyframes), some with nothing on them."""
    out, n, loud = [], 0, 0
    animated, soloed, bused, fed = r.random() < 0.5, r.random() < 0.4, r.choice(("", "", "some", "all")), r.random() < 0.1
    for i in range(r.randint(2, 5)):
        kind, on, clips = "video" if r.random() < 0.6 else "audio", {}, []
        if r.random() < 0.45:
            on["gain"] = r.choice([0.5, 0.8] + ([keys((0.3, 0.2), (1.4, 1.0)), keys((0.5, 1.0), (1.0, 0.4))] if animated else []))
        if r.random() < 0.2:
            on["muted"] = r.choice([True] + ([keys((0.0, True), (0.9, False)), keys((0.0, False), (0.7, True))] if animated else []))
        if r.random() < 0.2:
            on["pan"] = r.choice([-0.5, 0.6] + ([keys((0.3, -0.8), (1.5, 0.8))] if animated else []))
        if r.random() < 0.15:
            on["sound_effects"] = [sg.fx("gain", f"e{i}", gain=-4.0)]
        if soloed and r.random() < 0.4:
            on["solo"] = True
        if bused and (bused == "all" or r.random() < 0.4):
            on["routes"] = [{"to": "b1"}]
        if fed and out and r.random() < 0.4:
            on["routes"] = [{"to": r.choice(out)[0]}]
        when, still = r.choice([0.0, 0.0, 0.2, 0.5]), r.random() < 0.3        # (still: a track of pictures only)
        for _ in range(r.choice([0, 1, 1, 1, 2, 2])):
            what = kind if kind == "audio" or not still and r.random() < 0.8 else r.choice(["image", "shape", "text"])
            if what in ("audio", "video"):
                loud += 1
                if loud > tones:
                    break
            length = r.choice([0.4, 0.6, 0.9])
            clips.append((f"{'x' if what == 'text' else what[0]}{n}", what, round(when, 1), length))
            n, when = n + 1, when + length + r.choice([0.0, 0.2, 0.5])
        out.append((f"t{i}", kind, on, clips))
    out.sort(key=lambda t: t[1] == "audio")
    return renamed(out)


def renamed(tracks):
    """The tracks' ids are t0, t1 ... from the bottom up, as in a new project: what is sent into one of them goes along."""
    new = {t[0]: f"t{i}" for i, t in enumerate(tracks)}
    return [(new[tid], kind, dict(on, routes=[{"to": new.get(x["to"], x["to"])} for x in on["routes"]]) if "routes" in on else on, clips)
            for tid, kind, on, clips in tracks]


STEPS = (("group", 4), ("ungroup", 2), ("in", 8), ("out", 2), ("delete", 3), ("delete_clip", 2), ("cut", 1), ("cut_paste", 2), ("duplicate", 2), ("alt_drag", 6),
         ("split", 3), ("drag", 6), ("set", 4), ("new_track", 2), ("clean", 1), ("compound", 1), ("reopen", 1), ("other", 4),
         ("there_and_back", 3), ("in_and_out", 5), ("undone", 1))


def out_of_a_copy(w, step):
    """Whether a step moves a clip out of a group that is shown more than once (KNOWN)."""
    if step is None or step[0] not in ("out", "in_and_out"):
        return False
    around = [w.group(step[2])] if step[0] == "in_and_out" else []
    return any(w.shown(g) > 1 for t, g in around + w.chain(around[0][0] if around else w.find(step[1])[0]))


def into_copies_apart(w, step):
    """Whether a step moves a sound into a group (or one in it) with a sound in it, on a track that does something the sound does not go
    through yet, while a copy of that group is on a track that does something else, or in another group (KNOWN)."""
    if step is None or step[0] not in ("in", "in_and_out"):
        return False
    t, c = w.find(step[1])
    loud = lambda c: c["type"] in ("audio", "video", "compound") or any(loud(k) for x in c.get("tracks", ()) for k in x["clips"])
    if not loud(c):
        return False
    gt, g = w.group(step[2])
    already = [t] + [x for x, _ in w.chain(t)]

    def what(x, k):                                      # what track x does to what is in group k on it: when, too, if it changes
        return does(x), any(curves.is_animated(v) for v in does(x).values()) and k["start_us"] - k.get("source_start_us", 0)
    into = False                                         # (what the track of a group round it does is put into that one, on this track)
    for x, k in reversed([(gt, g)] + w.chain(gt)):
        if not (does(x) or into) or any(x is y for y in already) or not any(loud(n) for y in k["tracks"] for n in y["clips"]):
            continue
        into = True
        holder = next((h["tracks"] for _, h in w.chain(x)[:1]), w.p["tracks"])
        beside = [(y, n) for y in holder for n in y["clips"] if n.get("compound_id") == k["compound_id"]]
        if len({id(n) for _, n in beside}) < len({id(n) for n in w.places(k)}) or any(what(y, n) != what(x, k) for y, n in beside):
            return True
    return False


def changed_in_a_group(w, step):
    """Whether a step moves the one clip of a track in a group into another group, while that track does something else than the track of
    the level its clip came from, and that one something still (KNOWN)."""
    if step is None or step[0] != "in":
        return False
    t, c = w.find(step[1])
    return bool(w.outermost(t) is not t and len(t["clips"]) == 1 and does(t)
                and any(does(h) and does(h) != does(t) for h in w.from_tracks([t]) if any(h is x for x in w.p["tracks"])))


def random_step(r, w):
    """any_step(), but not one that is known not to come out right (KNOWN)."""
    step = any_step(r, w)
    for name, met in (("out of a copy", out_of_a_copy), ("copies apart", into_copies_apart), ("changed in a group", changed_in_a_group)):
        if met(w, step):
            w.known[name] += 1
            return None
    return step


def any_step(r, w):
    """Something to do to World w, with what is in it: None when that is not there."""
    what = r.choices([s for s, _ in STEPS], [n for _, n in STEPS])[0]
    clips = w.clips()
    groups = [c["name"] for _, c in clips if project.is_group(c)]
    boxes = [c["name"] for _, c in clips if c.get("compound")]
    tops = [c["name"] for t in w.p["tracks"] for c in t["clips"]]
    if not tops:
        return None
    if what in ("group", "there_and_back", "undone"):
        level = [c["name"] for c in r.choice([g for _, g in clips if project.is_group(g)])["tracks"][0]["clips"]] if groups and r.random() < 0.1 else tops
        names = r.sample(level, r.randint(1, min(4, len(level)))) if level else []
        if level is tops and groups and r.random() < 0.4:        # (a group in a group, in a group)
            names = list(dict.fromkeys(names[:2] + [r.choice([n for n in tops if n in boxes] or tops)]))
        return (what, names) if names else None
    if what == "reopen":
        return (what,)
    if what in ("clean", "new_track"):
        empty = [w.names[id(t)][1] for t in w.p["tracks"] if not t["clips"]]
        return None if not empty else (what,) if what == "clean" else (what, r.choice(empty), r.choice(["audio", "video"]))
    if what == "set":
        t = r.choice(w.tracks())
        key, value = r.choice([("gain", 0.6), ("gain", 0.9), ("gain", None), ("muted", True), ("muted", None), ("pan", 0.4), ("solo", True), ("solo", None),
                               ("gain", keys((0.4, 0.3), (1.2, 1.0))), ("routes", [{"to": "b1"}]), ("routes", None)])
        return what, w.names[id(t)][1], key, value
    if what == "delete_clip":
        return "delete", r.choice([c["name"] for _, c in clips if not c.get("compound")] or tops)
    if what == "delete":
        return (what, r.choice(boxes), r.choice(["delete", "delete", "ripple", "track"])) if boxes else None
    if not groups:
        return None
    g = r.choice(groups)
    if what in ("in", "in_and_out"):
        return what, r.choice([c["name"] for _, c in clips]) if what == "in" else r.choice(tops), g
    if what == "out":
        inside = [c["name"] for t, c in clips if not any(t is x for x in w.p["tracks"])]
        return (what, r.choice(inside)) if inside else None
    if what == "split":
        return what, g, r.randint(2, 6)
    if what in ("drag", "alt_drag"):
        name = r.choice([g, g, r.choice(tops)]) if what == "drag" else g
        row = next((i for i, t in enumerate(reversed([t for t in w.p["tracks"] if t["kind"] == "video"])) if any(c["name"] == name for c in t["clips"])), None)
        rows = sum(t["kind"] == "video" for t in w.p["tracks"])
        return (what, name, r.choice([i for i in range(rows) if i != row]) - row, r.choice([0, 0, 3])) if row is not None and rows > 1 else None
    if what == "cut_paste":
        return what, g, r.choice(["cut", "copy"])
    if what == "other":
        return what, g, r.choice([None, "delete", "ungroup"])
    return what, g


class Failed(Exception):
    def __init__(self, broken, scene, other, steps):
        super().__init__(str(broken))
        self.broken, self.scene, self.other, self.steps = broken, scene, other, steps

    def kind(self):
        return self.broken.check, self.steps[-1][0], self.broken.why


def play(scene, steps, other=(), seed=0):
    """The World after these steps, one after the other; one that means nothing here or is refused is left out. Raises Failed at the first
    one after which something is not as it has to be."""
    w, done = None, []
    for n, step in enumerate([None, *steps]):
        with sk.seeded_ids(f"{seed} {n}"):
            if step is None:
                w = World(scene, other)
                continue
            try:
                w.do(step)
                done.append(step)
            except NoStep:
                pass
            except edit.EditError:                       # (it may have done half of it: again, without it)
                return play(scene, done + list(steps[n:]), other, seed)
            except Broken as exc:
                raise Failed(exc, scene, other, done + [step]) from None
    w.steps = done
    return w


def random_run(seed, length=10):
    """(World, None) after up to `length` steps at random from scene `seed`, or (None, Failed)."""
    r = random.Random(f"group sound {seed}")
    scene, other = random_scene(r), random_scene(r)
    steps = []
    try:
        w = play(scene, steps, other)
        for n in range(3 * length):                      # (many mean nothing yet, or are refused)
            step = random_step(r, w)
            if step is None:
                continue
            try:
                with sk.seeded_ids(f"{seed} {n}"):
                    w.do(step)
                steps.append(step)
            except NoStep:
                continue
            except edit.EditError:                       # (it may have done half of it)
                w = play(scene, steps, other)
            except Broken as exc:
                raise Failed(exc, scene, other, steps + [step]) from None
            if len(steps) == length:
                break
    except Failed as exc:
        return None, exc
    w.scene, w.steps = scene, steps
    return w, None


def smallest(failed):
    """The same failure with as few steps, tracks, clips and settings as it takes."""
    def still(scene, steps, other):
        try:
            play(scene, steps, other)
        except Failed as exc:
            return exc if exc.kind() == failed.kind() else None
        except Exception:                                # (a scene cut down to something that is none)
            return None
        return None
    best, again = still(failed.scene, failed.steps, failed.other), True
    if best is None:
        return failed
    while again:
        again = False
        for n in range(len(best.steps) - 2, -1, -1):
            less = still(best.scene, best.steps[:n] + best.steps[n + 1:], best.other)
            if less is not None:
                best, again = less, True
        for which in ("other", "scene"):
            for smaller in shorter(getattr(best, which)):
                less = still(**{"scene": best.scene, "other": best.other, "steps": best.steps, which: smaller})
                if less is not None:
                    best, again = less, True
                    break
        for n, step in enumerate(best.steps):            # (fewer clips in one go)
            if isinstance(step[1] if len(step) > 1 else None, list) and len(step[1]) > 1:
                for k in range(len(step[1])):
                    less = still(best.scene, best.steps[:n] + [(step[0], step[1][:k] + step[1][k + 1:], *step[2:])] + best.steps[n + 1:], best.other)
                    if less is not None:
                        best, again = less, True
                        break
    return best


def shorter(scene):
    """The scene with one thing less, each."""
    for i, (tid, kind, on, clips) in enumerate(scene):
        yield scene[:i] + scene[i + 1:]
        for k in on:
            yield scene[:i] + [(tid, kind, {x: v for x, v in on.items() if x != k}, clips)] + scene[i + 1:]
        for n in range(len(clips)):
            yield scene[:i] + [(tid, kind, on, clips[:n] + clips[n + 1:])] + scene[i + 1:]


def report(failed, seed=None):
    """What to read, and to run again: kit.play(SCENE, STEPS, OTHER)."""
    lines = [f"{failed.broken}", f"seed {seed}   (KIASECUT_GROUP_SEED={seed} KIASECUT_GROUP_SCENES=1 runs it again)" if seed is not None else "",
             "smallest: groupsoundkit.play(scene, steps, other) with", "scene = ["]
    lines += [f"    {t!r}," for t in failed.scene] + ["]", "steps = ["] + [f"    {s!r}," for s in failed.steps] + ["]"]
    if any(s[0] == "other" for s in failed.steps):
        lines += ["other = ["] + [f"    {t!r}," for t in failed.other] + ["]"]
    return "\n".join(x for x in lines if x)
