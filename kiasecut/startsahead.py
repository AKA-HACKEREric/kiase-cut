"""Which videos begin soon, so that their streams can be opened before the frame that shows them (videoreader.Readers.expect): a stream
takes 0.2 - 0.5 s until its first picture is there, which every cut of an export and of the playing preview waited for.

StartsAhead.look(readers, view, frame, scale) is asked before each frame is drawn, by what plays or exports. It looks LEAD_S of the clock
ahead - an export that draws three times as fast as playing looks three times as far - and hands the readers, nearest first, what the
renderer will ask them for: the file, the source time and the size, as the clip is on the first frame that shows it.
- A clip inside groups and compounds is found through them, with their speed, their size and what they are trimmed to.
- The incoming clip of a transition begins where the overlap does, its source that much earlier (transitions.incoming).
- One that is played backwards is read from as far back as is kept (tween.Frames.begins).
- One that goes on where another of the same file and size ended, or a few frames later, is not named: the stream reads on there. (Reading
  over a second of the file takes as long as opening another stream.)
What cannot be told beforehand (a mask's video, a size that is an expression) is opened when it is asked for, as ever; and what is said
here and turns out otherwise is a stream that is closed again unread, never another picture."""
import bisect
import collections
import math
import time

from . import curves, project, render, transitions, upright, videoreader

US = 1_000_000
LEAD_S = 0.5                      # how long before it is wanted a stream is opened (of the clock)
LEAD_BIG_S = 1.0                  # ... played, of a file of more than BIG_PX: its first picture takes longer than half a second beside the one playing (an
BIG_PX = 1920 * 1088              # export is not done sooner by it: it waits for the decoding, not for the opening)
MOST_S = 4.0                      # and never further ahead than this (of the timeline)
PACE_FRAMES = 30                  # the pace is that of the last so many frames
WALK_S = 10.0                     # videos() looks at so much of the timeline at a time
DEPTH = 6                         # groups inside groups that are looked into (as render.AHEAD_DEPTH)

Start = collections.namedtuple("Start", "frame path us w h big")            # big: a file of more than BIG_PX
# a clip that begins: on frame, file, at source time us, w x h px at scale 1; t: its own time then; after: the size of the clip whose
# stream comes to it, or None
_Found = collections.namedtuple("_Found", "frame path us w h clip t after")


def _between(clips, lo, hi):
    """The clips of a track that show at some time from lo to hi (level us)."""
    if len(clips) < render.HALVE_FROM or not render.in_order(clips):
        return [c for c in clips if c["start_us"] <= hi and c["start_us"] + c["duration_us"] >= lo]
    i = bisect.bisect_left(clips, lo, key=lambda c: c["start_us"] + c["duration_us"])
    return clips[i:bisect.bisect_right(clips, hi, lo=i, key=lambda c: c["start_us"])]


def videos(view, first, last):
    """The names (upright.named) of the video files whose pictures frames first..last of view (at its fps) show, in compounds too."""
    walk, out, step = StartsAhead(), {}, max(1, round(WALK_S * view["fps"]))
    walk.view = view
    for lo in range(first, last + 1, step):                  # (a stretch at a time: each clip that begins is held against those that end)
        found = []
        walk._walk(found, view["tracks"], view["width"], view["height"], 1.0, 0.0, 1.0, (first, last + 1), lo, min(lo + step, last + 1), -math.inf)
        out.update(dict.fromkeys(f.path for f in found))
    return list(out)


class StartsAhead:
    def __init__(self):
        self.view = None
        self.level = ()
        self.found = {}              # second of the view -> [_Found]
        self.joins = {}              # id(track) -> its transitions.joins
        self.seen = collections.deque(maxlen=PACE_FRAMES)            # (the clock, the view's time) of the last frames

    def look(self, readers, view, frame, scale, tween=None, until=None, kept=None):
        """Frame `frame` of view is about to be drawn, scale px for a px of its canvas: the readers are told what begins soon
        (until: the last frame that will be wanted; kept(frame): whether a frame is not drawn, its picture being there). tween: the
        renderer's."""
        pace, fps = self._pace(time.monotonic(), frame / view["fps"]), view["fps"]
        n = math.ceil(min(MOST_S, LEAD_S * pace) * fps)
        far = n if readers.lean else max(n, math.ceil(min(MOST_S, LEAD_BIG_S * pace) * fps))
        found = self.coming(view, frame, far if until is None else min(far, until - frame), scale, tween)
        readers.expect([(s.path, s.us, s.w, s.h) for s in found if (s.big or s.frame <= frame + n) and not (kept and kept(s.frame))])

    def _pace(self, now, at):
        """Seconds of the view that go by in one of the clock (never less than 1: played slowly, there is time enough)."""
        if self.seen and not 0 <= at - self.seen[-1][1] <= 2.0:                  # (a jump)
            self.seen.clear()
        self.seen.append((now, at))
        clock, view = now - self.seen[0][0], at - self.seen[0][1]
        return max(1.0, view / clock) if clock > 0 else 1.0

    def coming(self, view, frame, n, scale, tween=None):
        """[Start] of the videos that begin in the n frames after `frame`, the next one first."""
        if view is not self.view:
            self.view, self.level, self.found, self.joins = view, project.level_tracks(view), {}, {}
        out, fps = [], view["fps"]
        for sec in range(int(frame / fps), int((frame + n) / fps) + 1):
            for f in self._second(sec):
                if not frame < f.frame <= frame + n:
                    continue
                w, h = max(1, round(f.w * scale)), max(1, round(f.h * scale))
                m = f.clip["media"]
                size = (m.get("width") or w, m.get("height") or h)
                if f.after and videoreader.stream_size(*size, *(max(1, round(x * scale)) for x in f.after)) == videoreader.stream_size(*size, w, h):
                    continue
                us = tween.begins(f.clip, f.path, f.us, f.t, w, h) if tween is not None else f.us
                out.append(Start(f.frame, f.path, us, w, h, size[0] * size[1] > BIG_PX))
        out.sort(key=lambda s: s.frame)
        return out

    def _second(self, sec):
        got = self.found.get(sec)
        if got is None:
            fps = self.view["fps"]
            lo, hi = math.ceil(sec * fps - 1e-6), math.ceil((sec + 1) * fps - 1e-6)          # (its frames)
            got = self.found[sec] = []
            self._walk(got, self.view["tracks"], self.view["width"], self.view["height"], 1.0, 0.0, 1.0, (0, math.inf), lo, hi, 0)
        return got

    def _walk(self, out, tracks, W, H, k, origin, rate, shown, lo, hi, depth):
        """Into out: what begins on frames lo .. hi - 1 of the view in tracks, a level of W x H, k px a px, whose time is
        (the view's - origin) * rate and which shows on frames shown[0] .. shown[1] - 1."""
        fps = self.view["fps"]
        us = US / fps                                                                       # (a frame)
        there = lambda f: (f * us - origin) * rate                                          # a frame of the view -> the level's time
        # the first frame of the view on which the level's time has come to its frame n (render.on_frame rounds both)
        first = lambda level_us: math.ceil(((round(level_us * fps / US) - 0.5) * us / rate + origin) / us - 1e-6)
        back = videoreader.IDLE_FRAMES                                                      # (a clip that ended so long ago has its stream yet)
        begin, over = [], []                                                                # what begins; [(path, frame it ends, its end's source time, size)]
        for track in tracks:
            if track["kind"] == "audio" or not project.visible(track, self.level):
                continue
            joined = {}
            if transitions.FLAG in track:
                got = self.joins.get(id(track))
                if got is None or got[0] is not track:
                    got = self.joins[id(track)] = (track, transitions.joins(track))
                joined = {id(j.b): j for j in got[1]}
            leaves = {id(j.a): j for j in joined.values()}
            reach = 0 if not joined else max(j.hi - j.lo for j in joined.values())
            for c in _between(track["clips"], there(lo - back - 1), there(hi + 1) + reach):
                try:
                    j, last = joined.get(id(c)), leaves.get(id(c))
                    a = max(shown[0], first(j.lo if j else c["start_us"]))
                    b = min(shown[1], first(last.hi if last else c["start_us"] + c["duration_us"]))
                    if a >= b or c.get("matte_only"):
                        continue
                    if c["type"] == "video":
                        self._video(begin, over, c, j, last, W, H, k, there, a, b, lo, hi)
                    elif c["type"] in ("group", "compound") and depth < DEPTH and a < hi and b > lo:
                        self._inside(out, c, W, H, k, origin, rate, there, (a, b), lo, hi, depth)
                except Exception:                    # (not a clip as it should be: the renderer says what is wrong with it)
                    continue
        for f in begin:
            end = max((o for o in over if o[0] == f.path and o[1] <= f.frame and f.frame - o[1] <= back
                       and -0.5 * US / 30 <= f.us - o[2] <= videoreader.SCRUB_READ_ON * US / 30), key=lambda o: o[1], default=None)
            out.append(f._replace(after=end[3]) if end else f)

    def _video(self, begin, over, c, j, last, W, H, k, there, a, b, lo, hi):
        """Video clip c, which shows on frames a .. b - 1: into begin when it begins on lo .. hi - 1, into over when it is over before hi."""
        m = c["media"]
        if m.get("path") in (self.view.get("missing") or ()) or c.get("asset"):
            return
        path = upright.picture(m, m["path"])

        def size(t):
            tf = c.get("transform") or {}
            bw, bh = project.picture_size(c, W, H, t=t)
            return (bw * abs(curves.value(tf.get("scale", 1.0), t)) * k, bh * abs(curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)) * k)
        if lo <= a < hi:
            at = there(a)
            now = transitions.incoming(c, at, self.view["fps"], bool(j.tr.get("live"))) if j else c
            t = project.stepped(now, at - now["start_us"])
            begin.append(_Found(a, path, project.source_time(now, t), *size(max(0, t)), now, t, None))
        if b <= hi and not last:                     # (past the cut of a transition it shows beside the next one)
            t = c["duration_us"]
            if project.frozen(c) is None and not project.plays_backwards(c, t):
                over.append((path, b, project.source_time(c, t), size(t)))

    def _inside(self, out, c, W, H, k, origin, rate, there, shown, lo, hi, depth):
        """Group or compound clip c, on frames shown[0] .. shown[1] - 1."""
        if project.is_static(c) or c.get("speed_curve") or project.frozen(c) is not None:
            return
        comp = None if project.is_group(c) else c.get("compound")
        tracks = c.get("tracks") if comp is None else comp["tracks"]
        if not tracks:
            return
        cw, ch = (W, H) if comp is None else (comp["width"], comp["height"])
        tf, t = c.get("transform") or {}, max(0, there(max(shown[0], lo)) - c["start_us"])
        big = max(abs(curves.value(tf.get("scale", 1.0), t)), abs(curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)), 0.01)
        speed = project.speed(c)
        self._walk(out, tracks, cw, ch, k * big * min(W / cw, H / ch), origin + c["start_us"] / rate - c.get("source_start_us", 0) / (rate * speed),
                   rate * speed, shown, lo, hi, depth + 1)
