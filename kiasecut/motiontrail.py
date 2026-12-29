"""移動路線: where a clip's 位置 is at each frame round the playhead, on the canvas of the level that is open - the points the preview draws
its way through (ui/motion_trail.py). For looking only: no picture, export or OBS has it.

A place is worked out as the renderers work it out, from the very view they are given (its followers and children already placed by
pathfollow.resolve), with their own steps: propexpr.at (expressions, LFOs, links), project.stepped (降低幀數, 凍結), and for a clip inside
groups render.group_content (自動排版), project.anchored (中心點跟隨最下層物件), project.source_time (變速) and canvasgeo.group_xf, group by
group. What moves the picture round its 位置 - a turn about its pivot, a transition - is not in it. A level seen through a camera
(render.level_camera, as the renderers ask) has no way at all: the canvas's frames do not go by the perspective either.

While a value is dragged the view has it at every time (liveedit.Holds.apply) and what follows it is placed by that: GoesBy says which
clips that touches, and Trails(view, over, ways) puts those as the edit will make them into a view of its own and places them again - without
going through the rest of the project.

The frames are the project's (play_fps), not the editor's finer ones (時間線精度). They are worked out half a second at a time (parts) and
kept while the view is the same object: a view is never written into once it is handed to the player."""
import copy
from array import array

import numpy as np
from PySide6.QtCore import QPointF
from PySide6.QtGui import QTransform

from . import camera, canvasgeo, curves, layoutrun, layoutslide, pathfollow, project, propexpr, rack, render, textvars

US = 1_000_000
PART_S = 0.5                    # how long a part is
KEPT = 400_000                  # frames kept, of all clips together (24 bytes each: 10 MB) - more only when that many are shown at once
SAME_PX = 1e-6                  # places nearer than this are one (the groups' transforms are not exact to the last digit)
SLACK_US = 2                    # a keyframe this near a frame is on it (starts and keys are whole us)
NOWHERE = (float("nan"),) * 3
IN_SCENE = (float("nan"), float("nan"), float("inf"))       # a frame at which a level it is in is seen through a camera


def can_move(c):
    """Whether clip c has a place of its own on the canvas (a 相機 object draws nothing there: it is what the canvas is seen from)."""
    return c.get("transform") is not None and c.get("type") not in ("audio", "filter") and not camera.is_clip(c)


def _holds(c, group):
    """Whether it is sure that clip c stays where it is at every time (group: and that what is in it does)."""
    tf = c.get("transform") or {}
    if c.get("links") or any(prop.startswith("transform.") for prop in c.get("expr") or ()):
        return False
    if any(curves.is_animated(tf.get(k)) for k in ("x", "y")):
        return False
    return not group or not (any(curves.is_animated(v) for v in tf.values()) or project.group_anchor(c) or layoutrun.on(c.get("compound")))


def key_times(c):
    """When (us from its start) clip c, as the project has it, has a keyframe of its 位置 (相對位置 in a 自動排版): x's and y's together."""
    tf = c.get("transform") or {}
    return sorted({k[0] for name in ("x", "y", "lay_x", "lay_y") if curves.is_animated(tf.get(name)) for k in tf[name]["keys"]})


# -- while something is dragged ------------------------------------------------------------------------------------------------
def follows(c):
    """The ids of what clip c's place is worked out from (pathfollow, parenting)."""
    return [k for k in (c.get("parent"), (c.get("transform") or {}).get("path_id"), (c.get("text") or {}).get("on_path")) if k]


class GoesBy:
    """What the places of clips ids go by, in a level as the project has it: looked through once for a drag.
    needs: {clip id: the ids of all that its place goes by, itself too} - what it follows, the groups it is in, and in a group that places
    its clips by each other (自動排版, 中心點跟隨最下層物件) those; clips: {id: clip}, ways: {id: its way (Trails.place)} of all of them."""

    def __init__(self, tracks, ids):
        clips, above, inside, ways = {}, {}, {}, {}

        def walk(tracks, groups, way):
            for i, track in enumerate(tracks):
                for j, c in enumerate(track["clips"]):
                    clips[c["id"]], above[c["id"]], ways[c["id"]] = c, groups, (*way, (i, j))
                    if project.is_group(c):
                        walk(c["tracks"], (*groups, c["id"]), (*way, (i, j)))
                        if layoutrun.on(c.get("compound")) or project.group_anchor(c):
                            inside[c["id"]] = [k["id"] for track in project.all_tracks(c["tracks"]) for k in track["clips"]]
        walk(tracks, (), ())
        self.needs = {}
        for cid in ids:
            got, todo = set(), [cid]
            while todo:
                k = todo.pop()
                if k in got or k not in clips:
                    continue
                got.add(k)
                todo += [*follows(clips[k]), *above[k], *(j for g in above[k] for j in inside.get(g, ()))]
            self.needs[cid] = got
        every = set().union(ids & clips.keys(), *self.needs.values())
        self.clips, self.ways = {k: clips[k] for k in every}, {k: ways[k] for k in every}

    def rests(self, cid, over):
        """Whether clip cid certainly stays where it is with over ({id: fields}) laid over: so does all that its place goes by."""
        def now(k):
            return {**self.clips[k], **over.get(k, {})}
        return not can_move(self.clips[cid]) or all(_holds(now(k), k != cid or bool(follows(now(k)))) for k in self.needs[cid])


def own_piece(c):
    """What of clip c, as the project has it, its place is worked out from, copied for another thread: laid over the view's copy of it."""
    out = {"transform": copy.deepcopy(c.get("transform")), "expr": copy.deepcopy(c.get("expr")), "parent": c.get("parent")}
    if (c.get("text") or {}).get("on_path"):
        out["text"] = dict(c["text"])
    return out


def _fits(tracks, ways):
    """Whether each clip of ways {id: way} is there in tracks."""
    for cid, way in ways.items():
        level = tracks
        for i, j in way:
            if i >= len(level) or j >= len(level[i]["clips"]):
                return False
            c = level[i]["clips"][j]
            level = c.get("tracks") or ()
        if c["id"] != cid:
            return False
    return True


def ways_in(tracks, ids, way=()):
    """{clip id: its way} of clips ids, looked for."""
    out = {}
    for i, track in enumerate(tracks):
        for j, c in enumerate(track["clips"]):
            if c["id"] in ids:
                out[c["id"]] = (*way, (i, j))
            if project.is_group(c):
                out.update(ways_in(c["tracks"], ids, (*way, (i, j))))
    return out


def laid_over(view, over, ways):
    """view with the clips of over ({clip id: fields}, own_piece's) as those have them, and placed again (pathfollow.resolve): new lists and
    clips along the ways ({id: way}: all that their places go by) to them, everything else the view's own and not looked at."""
    tree = {}                                      # {(track, clip): the same of what is in it}
    for way in ways.values():
        at = tree
        for step in way:
            at = at.setdefault(step, {})

    def few(tracks, tree):
        """Only the clips of the ways, those of over laid over: what is to be placed."""
        rows = {}
        for (i, j), sub in sorted(tree.items()):
            c = tracks[i]["clips"][j]
            new = dict(c)
            if c["id"] in over:
                new = {k: v for k, v in c.items() if k not in ("_bound", "expr", "parent")}
                new.update((k, dict(v) if k in ("transform", "expr", "text") else v) for k, v in over[c["id"]].items() if v is not None)
            if project.is_group(c):
                new["tracks"] = few(c["tracks"], sub)
                new["compound"] = dict(c.get("compound") or {}, tracks=new["tracks"])        # (parenting goes by the compound's)
            rows.setdefault(i, []).append(new)
        return [dict(tracks[i], clips=clips) for i, clips in rows.items()]

    def whole(tracks, tree, placed):
        """tracks with the placed clips where they belong."""
        out = list(tracks)
        rows = {}
        for i, j in sorted(tree):
            rows.setdefault(i, []).append(j)
        for (i, js), got in zip(rows.items(), placed):
            clips = list(tracks[i]["clips"])
            for j, new in zip(js, got["clips"]):
                if project.is_group(new):
                    c = clips[j]
                    new = dict(new, tracks=whole(c["tracks"], tree[i, j], new["tracks"]))
                    new.update((k, c[k]) for k in ("compound",) if k in c)
                    if "compound" not in c:
                        del new["compound"]
                clips[j] = new
            out[i] = dict(tracks[i], clips=clips)
        return out
    placed = dict(view, tracks=few(view["tracks"], tree), compounds={})
    pathfollow.resolve(placed, lambda T: rack.values(view, T))
    return dict(view, tracks=whole(view["tracks"], tree, placed["tracks"]))


class Trails:
    """The places of the clips of one view."""

    def __init__(self, view, over=None, ways=None):
        """over: {clip id: fields} laid over the view first (laid_over; on the working thread); ways: {id: way} of all that is looked at then
        (GoesBy.ways)."""
        self.source, self.over, self.given = view, over, ways
        self.at_us = 0                     # (the interface's: where the playhead was when over was made)
        self.live = bool(view.get("laying"))         # a value is being changed: another one is on its way
        self.view = view                   # (what the places are worked out from)
        self.keys = {}                     # {clip id: key_times} (the interface's)
        self.fps = float(view.get("play_fps") or view["fps"])
        self.frames = max(1, round((view.get("duration_us") or 0) * self.fps / US))
        self.step = max(1, round(self.fps * PART_S))       # frames in a part
        self.level = frozenset()           # (project.level_tracks: looked up with _ways, on the working thread)
        self.layouts = layoutslide.Kept()
        self.parts = {}                    # (clip id, part number) -> its frames' x, y (canvas px) and the clip's own time (us), one after another
        self.still = set()                 # the clips (their ids) that never move, or have no place: nothing is kept of them
        self.stamp, self.touched = None, set()       # (the interface's: the project it is of, the clips a drag touches)
        self.failed = False                # an error stopped the work: it is not begun again for this view
        self.worked = 0                    # frames worked out so far, of all clips together
        self.scenes = {}                   # {the way to a level: whether it has a 相機 object}
        self._ways = None                  # {clip id: [(its track's number, its number in it)], the outermost group first}

    # -- which frames --------------------------------------------------------------------------------------------------
    def frame(self, t_us):
        return min(max(0, round(t_us * self.fps / US)), self.frames - 1)

    def window(self, t_us, seconds):
        """(first, last) frame shown when the playhead is at t_us: `seconds` either side of it."""
        at, reach = self.frame(t_us), max(1, round(seconds * self.fps))
        return max(0, at - reach), min(self.frames - 1, at + reach)

    def parts_of(self, lo, hi):
        return range(lo // self.step, hi // self.step + 1) if lo <= hi else range(0)

    def missing(self, ids, parts):
        """What of parts is still to be worked out for the clips ids (a set)."""
        moving = ids.difference(self.still)
        return [(cid, n) for n in parts for cid in moving if (cid, n) not in self.parts]

    def points(self, cid, lo, hi):
        """The places of clip cid at frames lo .. hi, rows of (x, y, its own time); a row of nan where it does not show.
        (They have been worked out: missing() says.)"""
        parts = self.parts_of(lo, hi)
        rows = np.concatenate([np.frombuffer(self.parts[cid, n]) for n in parts]).reshape(-1, 3)
        return rows[lo - parts[0] * self.step:][:hi - lo + 1]

    def in_scene(self, cid, f):
        """Whether clip cid is seen through a camera at frame f (worked out already)."""
        return cid not in self.still and bool(np.isinf(self.points(cid, f, f)[0, 2]))

    # -- working them out (on a thread of its own) ----------------------------------------------------------------------
    def fill(self, ids, n):
        """Work out part n of the clips ids that have not got it."""
        todo = {}
        for cid in ids:
            if cid not in self.still and (cid, n) not in self.parts:
                way = self._way(cid)
                if way is None:
                    self.still.add(cid)
                else:
                    todo[cid] = way
        if not todo:
            return
        got = {cid: array("d") for cid in todo}
        view = self.view
        with textvars.rate_at(view["fps"]), textvars.viewing_as(bool(view.get("editing"))), layoutrun.drawing(view, self.layouts):
            for f in range(n * self.step, (n + 1) * self.step):
                t_us = f / self.fps * US
                names = rack.values(view, t_us) if f < self.frames else None
                for cid, way in todo.items():
                    got[cid].extend(self.place(way, t_us, names) or NOWHERE if f < self.frames else NOWHERE)
        self.worked += self.step * len(todo)
        for cid, rows in got.items():
            self.parts[cid, n] = rows

    def trim(self, ids, parts):
        """Keep no more than KEPT frames; what is asked for now (parts of ids) stays. (Called where points() is read, not on the working
        thread, which only adds: nothing goes between missing() and points().)"""
        over = len(self.parts) - KEPT // self.step
        if over > 0:
            mid = (parts[0] + parts[-1]) / 2
            others = [key for key in list(self.parts) if key[0] not in ids or key[1] not in parts]
            for key in sorted(others, key=lambda key: -abs(key[1] - mid))[:over]:
                del self.parts[key]

    def _way(self, cid):
        """Where clip cid is in the view, or None when it is not there, has no place or never moves."""
        if self._ways is None:
            if self.over is not None:
                ways = self.given
                if not _fits(self.view["tracks"], ways):         # (the view has a track more than the project: 顯示被遮住的部分)
                    ways = ways_in(self.view["tracks"], ways.keys())
                    self.scenes = {}
                self.view = laid_over(self.view, self.over, ways)
                self.level = self._levels_on(ways)
                self._ways = ways
            else:
                self.level = project.level_tracks(self.view)
                self._ways = {}
                self._walk(self.view["tracks"], (), True)
        return self._ways.get(cid)

    def _levels_on(self, ways):
        """project.level_tracks of the levels on the ways only."""
        if not self.view.get("editing"):
            return frozenset()
        out = {id(t) for t in self.view["tracks"]}
        for way in {way[:n] for way in ways.values() for n in range(1, len(way))}:
            tracks = self.view["tracks"]
            for i, j in way:
                tracks = tracks[i]["clips"][j]["tracks"]
            out.update(map(id, tracks))
        return out

    def _walk(self, tracks, way, holds):
        for i, track in enumerate(tracks):
            for j, c in enumerate(track["clips"]):
                here = (*way, (i, j))
                if can_move(c) and not (holds and _holds(c, False)):
                    self._ways[c["id"]] = here
                if project.is_group(c):
                    self._walk(c["tracks"], here, holds and _holds(c, True))

    def place(self, way, t_us, names):
        """(x, y, its own time) of the clip at `way` when the level is at t_us, IN_SCENE, or None when it does not show then."""
        view = self.view
        W, H, fps = view["width"], view["height"], view["fps"]
        tracks, group, xf = view["tracks"], None, None
        for depth, (i, j) in enumerate(way):
            if self._through_a_camera((view if group is None else group).get("camera"), tracks, way[:depth], t_us, names):
                return IN_SCENE
            track = tracks[i]
            c = track["clips"][j]
            if track["kind"] == "audio" or not project.visible(track, self.level) or not render.on_frame(c, t_us, fps):
                return None
            own = t_us - c["start_us"]
            c = propexpr.at(c, own, names)
            t = project.stepped(c, own)
            ax, ay = project.anchored(group, track, t_us) if group is not None else (0.0, 0.0)
            dx, dy = ax * W / 2, -ay * H / 2
            if depth == len(way) - 1:
                tf = c["transform"]
                x, y = W / 2 + curves.value(tf.get("x", 0.0), t) * W / 2 + dx, H / 2 - curves.value(tf.get("y", 0.0), t) * H / 2 + dy
                if xf is not None:
                    q = xf.map(QPointF(x, y))
                    x, y = q.x(), q.y()
                return x, y, own
            there = canvasgeo.group_xf(c, W, H, t) * QTransform.fromTranslate(dx, dy)
            xf = there if xf is None else there * xf
            t_us = project.source_time(c, t)
            group = render.group_content(c, W, H, t_us, fps, names)
            tracks = group["tracks"]


    def _through_a_camera(self, cam, tracks, way, t_us, names):
        """Whether the renderers draw the level at `way` through a camera at its time t_us."""
        scene = self.scenes.get(way)
        if scene is None:
            scene = self.scenes[way] = camera.has_clips(tracks)
        return camera.on(render.level_camera(cam, tracks, self.view["fps"], t_us, self.level, names, scene), t_us)


def moves(rows):
    """Whether rows (Trails.points) are not all one place."""
    seen = rows[~np.isnan(rows[:, 0]), :2]
    return bool(len(seen)) and np.ptp(seen, axis=0).max() > SAME_PX


def key_places(rows, times):
    """[(which row, x, y)] of rows (Trails.points) where the clip's own time is one of `times`; between two frames: on the line from one to
    the other, the row a fraction. (A clip in a group that plays backwards, or holds, is at one of them more than once, or for a while.)"""
    out = []
    t = np.where(np.isnan(rows[:, 0]), np.nan, rows[:, 2])
    if not len(times) or np.isnan(t).all():
        return out
    lo, hi = np.nanmin(t) - SLACK_US, np.nanmax(t) + SLACK_US
    for k in times:
        if not lo <= k <= hi:
            continue
        on = np.flatnonzero(np.abs(t - k) <= SLACK_US)
        a, b = t[:-1] - k, t[1:] - k
        between = np.flatnonzero((a * b < 0) & (np.abs(a) > SLACK_US) & (np.abs(b) > SLACK_US))
        out += [(float(i), *rows[i, :2].tolist()) for i in on]
        for i in between:
            part = a[i] / (a[i] - b[i])
            out.append((float(i + part), *(rows[i, :2] + (rows[i + 1, :2] - rows[i, :2]) * part).tolist()))
    return out


def ticks(rows):
    """(n, 2) unit vectors across the way at each of rows (all of them places): from the frame before to the one after; where it stands
    still, as at the nearest frame that moves. None when none does."""
    xy = rows[:, :2]
    way = np.empty_like(xy)
    way[1:-1] = xy[2:] - xy[:-2]
    way[0], way[-1] = xy[min(1, len(xy) - 1)] - xy[0], xy[-1] - xy[max(0, len(xy) - 2)]
    size = np.hypot(way[:, 0], way[:, 1])
    moving = np.flatnonzero(size > SAME_PX)
    if not len(moving):
        return None
    way = way[moving] / size[moving, None]
    i = np.arange(len(xy))
    after = np.minimum(np.searchsorted(moving, i), len(moving) - 1)
    before = np.maximum(after - 1, 0)
    way = way[np.where(np.abs(moving[before] - i) < np.abs(moving[after] - i), before, after)]
    return np.stack((-way[:, 1], way[:, 0]), axis=1)
