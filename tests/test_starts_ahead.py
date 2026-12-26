"""The next clips' video streams are opened before their cuts (startsahead.py, videoreader.Readers.expect): what is said to begin is what
the renderer then asks for; an export and the playing preview find the stream there; no more are opened than are of use, and none stays.
(The planning needs neither ffmpeg nor OpenGL; the rest is skipped without them.)"""
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

from kiasecut import edit, project, render, renderexport, startsahead, sysmem, transitions, upright, videoreader  # noqa: E402
from tests import test_export_yuv as yuv  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S, FPS, W, H = 1_000_000, 30, 640, 360
LONG = 600 * S


def clip(cid, path, start, frames, source=0.0, **more):
    """frames long from frame start of its level, from source (seconds) of the file."""
    c = {"id": cid, "type": "video", "name": cid, "start_us": round(start * S / FPS), "source_start_us": round(source * S), "volume": 0.0,
         "duration_us": round((start + frames) * S / FPS) - round(start * S / FPS),
         "media": {"path": path, "width": W, "height": H, "duration_us": LONG},
         "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    return dict(c, **more)


def made(*tracks):
    p = project.new(W, H, float(FPS))
    p["tracks"][:] = [{"id": f"t{i}", "kind": "video", "name": f"t{i}", "clips": list(clips)} for i, clips in enumerate(tracks)]
    project.refresh_duration(p)
    return project.link(p)


def group(cid, start, frames, *tracks, **more):
    return dict({"id": cid, "type": "group", "name": cid, "start_us": round(start * S / FPS), "duration_us": round(frames * S / FPS),
                 "source_start_us": 0, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0},
                 "tracks": [{"id": f"{cid}t{i}", "kind": "video", "name": "g", "clips": list(cs)} for i, cs in enumerate(tracks)]}, **more)


class PlanTests(unittest.TestCase):
    """What is said to begin, against what the renderer asks for frame after frame."""
    INFO = {"w": W, "h": H, "turn": 0, "fps": 30.0, "codec": "h264", "pix": "yuv420p", "matrix": "bt709", "space": "bt709", "full": False, "alpha": False}

    def setUp(self):
        p = mock.patch.object(videoreader, "info", lambda path: dict(self.INFO))
        p.start()
        self.addCleanup(p.stop)

    def asked(self, view, frames):
        """({frame: [(path, us, w, h)] for which a stream has to be started then}, the renderer): each stream reads on as Readers.get has it."""
        now, need, streams = [0], {}, []

        def video(path, us, w, h):
            i, size = int(us * 30 / S + 1e-3), videoreader.stream_size(W, H, w, h)
            fit = [s for s in streams if s[:2] == [path, size] and s[2] <= i <= s[2] + videoreader.SCRUB_READ_ON and not (s[3] == now[0] and i > s[2])
                   and now[0] - s[3] <= videoreader.IDLE_FRAMES]
            if fit:
                best = min(fit, key=lambda s: i - s[2])
                best[2:] = [i, now[0]]
            else:
                need.setdefault(now[0], []).append((path, us, w, h))
                streams.append([path, size, i, now[0]])
            img = QImage(8, 8, QImage.Format_RGB32)
            img.fill(0xFF808080)
            return img
        r = render.Renderer(video)
        for f in range(frames):
            now[0] = f
            r.render(view, f, W, H)
        self.assertEqual(r.errors, [])
        return need, r

    def check(self, view, frames, begins, scale=1.0):
        """begins: the frames at which streams are started (as many times as there are streams); each is known 10 frames before, and at no
        time anything else."""
        need, r = self.asked(view, frames)
        self.assertEqual(sorted(f for f, asks in need.items() for _ in asks if f), sorted(begins))
        plan = startsahead.StartsAhead()
        for f in range(1, frames):
            said = [s for s in plan.coming(view, max(0, f - 10), 10, scale, r.tween) if s.frame == f]
            real = need.get(f, [])
            with self.subTest(frame=f):
                self.assertEqual(sorted(s.path for s in said), sorted(a[0] for a in real))
                for path, us, w, h in real:
                    near = min((s for s in said if s.path == path), key=lambda s: abs(s.us - us))
                    self.assertLessEqual(abs(near.us - us), 1.01 * S / 30)
                    self.assertEqual(videoreader.stream_size(W, H, near.w, near.h), videoreader.stream_size(W, H, w, h))

    def test_cuts(self):
        self.check(made([clip("a", "x", 0, 20, 5), clip("b", "y", 20, 20, 9), clip("c", "x", 40, 20, 100), clip("d", "x", 60, 10, 3)]), 70, [20, 40, 60])

    def test_a_clip_that_goes_on_where_the_last_one_ended(self):
        """Cut in two and left there, or a few frames taken out: the stream reads on, no other is opened. (A second taken out: it would read
        as long over that as a new one takes to open.)"""
        self.check(made([clip("a", "x", 0, 20, 5), clip("b", "x", 20, 20, 5 + 20 / 30), clip("c", "x", 40, 20, 5 + 48 / 30), clip("d", "x", 60, 20, 5 + 98 / 30)]), 80, [60])
        # so long after it that its stream is closed
        self.check(made([clip("a", "x", 0, 20, 5), clip("b", "x", 20 + videoreader.IDLE_FRAMES + 5, 10, 5 + 20 / 30)]), 50, [videoreader.IDLE_FRAMES + 25])
        # shown at another size, or while the first is still there: another one
        small = {"x": 0.0, "y": 0.0, "scale": 0.4, "rotation": 0.0, "opacity": 1.0}
        self.check(made([clip("a", "x", 0, 20, 5), clip("b", "x", 20, 20, 5 + 20 / 30, transform=small)]), 40, [20])
        self.check(made([clip("a", "x", 0, 40, 5)], [clip("b", "x", 20, 20, 5 + 30 / 30)]), 40, [20])

    def test_layers_and_what_is_not_drawn(self):
        p = made([clip("a", "x", 0, 40, 5)], [clip("b", "y", 15, 10, 9)], [clip("c", "z", 15, 10, 9)], [clip("d", "w", 15, 10, 9)])
        p["tracks"][2]["hidden"] = True
        self.check(p, 40, [15, 15])
        p = made([clip("a", "x", 0, 40, 5)], [clip("b", "y", 15, 10, 9)], [clip("c", "z", 15, 10, 9)], [clip("d", "w", 15, 10, 9, matte_only=True)])
        p["tracks"][2]["kind"] = "audio"
        self.check(p, 40, [15])
        p["missing"] = ["y"]
        self.check(p, 40, [])
        # (one a component shows in place of its own picture: which one, the renderer finds out)
        said = lambda **more: [s.path for s in startsahead.StartsAhead().coming(made([clip("a", "x", 5, 10, 9, **more)]), 0, 10, 1.0)]
        self.assertEqual((said(), said(asset="logo")), (["x"], []))

    def test_the_next_one_first(self):
        p = made([clip("a", "x", 0, 20, 5), clip("b", "y", 20, 20, 9)], [clip("c", "z", 15, 20, 9)], [clip("d", "w", 18, 20, 9)])
        self.assertEqual([s.path for s in startsahead.StartsAhead().coming(p, 10, 12, 1.0)], ["z", "w", "y"])

    def test_the_project_was_edited(self):
        """The preview hands over another view after every edit: nothing of the one before it is said."""
        plan, was = startsahead.StartsAhead(), [clip("a", "x", 0, 20, 5), clip("b", "y", 20, 20, 9)]
        self.assertEqual([(s.frame, s.path) for s in plan.coming(made(was), 5, 30, 1.0)], [(20, "y")])
        now = made([was[0], clip("b", "y", 24, 16, 30)], [clip("c", "z", 30, 10, 2)])
        self.assertEqual([(s.frame, s.path, round(s.us / S)) for s in plan.coming(now, 5, 30, 1.0)], [(24, "y", 30), (30, "z", 2)])

    def test_shown_as_it_is_stored(self):
        """維持原樣: a phone's video is read under a name of its own, on its side as it is in the file."""
        stored = clip("b", "y.mp4", 20, 20, 9)
        stored["media"].update(turn=90, as_stored=True)
        p = made([clip("a", "x", 0, 20, 5), stored])
        self.check(p, 40, [20])
        self.assertEqual([s.path for s in startsahead.StartsAhead().coming(p, 15, 10, 1.0)], [upright.named("y.mp4", True)])

    def test_speed_and_a_curve(self):
        curve = {"points": [[0, 1.0], [0.5, 3.0], [1, 0.5]]}
        self.check(made([clip("a", "x", 0, 20, 5, speed=2.5), clip("b", "y", 20, 20, 9, speed=0.3), clip("c", "z", 40, 20, 50, speed_curve=curve),
                         clip("d", "x", 60, 10, 5 + 50 / 30, speed=1.0)]), 60, [20, 40])

    def test_frozen(self):
        self.check(made([clip("a", "x", 0, 20, 5), clip("b", "y", 20, 20, 9, freeze={"on": True, "src_us": 33 * S})]), 40, [20])

    def test_played_backwards(self):
        """Read from as far back as is kept, then towards its first frame."""
        back = {"points": [[0, -1.0], [1, -1.0]], "reverse": True}
        p = made([clip("a", "x", 0, 20, 5), clip("b", "y", 20, 20, 9, speed_curve=back)])
        need, r = self.asked(p, 21)
        first = min(us for path, us, _w, _h in need[20])
        said = startsahead.StartsAhead().coming(p, 10, 10, 1.0, r.tween)
        self.assertEqual([(s.path, s.frame) for s in said], [("y", 20)])
        self.assertLessEqual(abs(said[0].us - first), 1.01 * S / 30)

    def test_one_that_goes_on_from_a_clip_played_backwards(self):
        """The stream of that one is at the end of the stretch it read last, not where the clip ended."""
        back = {"points": [[0, -1.0], [1, -1.0]], "reverse": True}
        p = made([clip("a", "x", 0, 20, 5, speed_curve=back), clip("b", "x", 20, 20, 5)])
        a, b = p["tracks"][0]["clips"]
        b["source_start_us"] = round(project.source_time(a, a["duration_us"]))
        self.assertEqual([(s.path, s.frame) for s in startsahead.StartsAhead().coming(p, 10, 15, 1.0)], [("x", 20)])

    def test_a_transition_shows_the_next_clip_before_the_cut(self):
        for align, at in (("center", 25), ("end", 20), ("start", 30)):               # (推進: it is drawn from the first frame on)
            with self.subTest(align):
                p = made([clip("a", "x", 0, 30, 5), clip("b", "y", 30, 30, 9)])
                hist = edit.History(p)
                kid = transitions.ensure(p, "builtin:push_left", edit.new_clip_id)
                hist.do("轉場", edit.add_transition, "b", kid, round(10 * S / FPS), align)
                self.assertTrue(p["tracks"][0].get(transitions.FLAG))
                self.check(p, 60, [at])

    def test_inside_groups_and_compounds(self):
        inner = [clip("g1", "y", 0, 10, 9), clip("g2", "z", 10, 20, 7)]
        self.check(made([clip("a", "x", 0, 20, 5)], [group("g", 15, 25, inner, transform={"x": 0.0, "y": 0.0, "scale": 0.4, "rotation": 0.0, "opacity": 1.0})]), 40, [15, 25])
        # trimmed at its start, twice as fast: the clip that shows first is in the middle of its own time
        p = made([group("g", 15, 12, inner)])
        p["tracks"][0]["clips"][0].update(source_start_us=round(4 * S / FPS), speed=2.0)
        self.check(p, 30, [15, 18])
        # over before its second clip begins
        self.check(made([group("g", 15, 8, inner)]), 40, [15])

    def test_groups_that_are_not_looked_into(self):
        """Too deep, or with a time that runs by a curve: nothing is said of what is in them, rather than something wrong."""
        said = lambda c: [s.path for s in startsahead.StartsAhead().coming(made([c]), 0, 20, 1.0)]

        def deep(n):
            c = clip("g1", "y", 0, 10, 9)
            for i in range(n):
                c = group(f"g{i}", 0 if i < n - 1 else 5, 10, [c])
            return c
        self.assertEqual((said(deep(startsahead.DEPTH)), said(deep(startsahead.DEPTH + 1))), (["y"], []))
        curve = {"points": [[0, 1.0], [0.5, 3.0], [1, 0.5]]}
        self.assertEqual(said(dict(deep(1), speed_curve=curve)), [])

    def test_very_short_clips(self):
        self.check(made([clip(f"c{i}", "xyz"[i % 3], 10 + i, 1, 20 + 9 * i) for i in range(12)]), 25, list(range(10, 22)))

    def test_as_far_as_the_pace_asks_for(self):
        """Half a second of the clock: an export three times as fast as playing looks three times as far."""
        view, far = made([clip(f"c{i}", "x", 15 * i, 15, 20 * i % 500) for i in range(20)]), []
        plan = startsahead.StartsAhead()
        readers = mock.Mock(expect=lambda coming: far.append(len(coming)), lean=True)
        for pace in (1, 3):
            t = [0.0]
            with mock.patch.object(startsahead.time, "monotonic", lambda: t[0]):
                for f in range(60):
                    t[0] += 1 / FPS / pace
                    plan.look(readers, view, f, 1.0)
            self.assertIn(far[-1], (1, 2) if pace == 1 else (3, 4))
        for pace, at, want in ((100, 0, {5, 7, 8}), (0.1, 0, {1, 2}), (1, 200, {1, 2})):       # (never more than 4 s of the timeline; slowly; a jump)
            t = [0.0]
            with self.subTest(pace=pace, at=at), mock.patch.object(startsahead.time, "monotonic", lambda: t[0]):
                slow = startsahead.StartsAhead()
                for f in range(20):
                    t[0] += 1 / FPS / pace
                    slow.look(readers, view, f if f < 18 else f + at, 1.0)
                self.assertIn(far[-1], want)
        plan.look(readers, view, 59, 1.0, until=60)             # (nothing past the last frame wanted)
        self.assertEqual(far[-1], 1)
        plan.look(readers, view, 59, 1.0, until=60, kept=lambda f: f == 60)           # (a picture of the RAM preview: no video is read)
        self.assertEqual(far[-1], 0)

    def test_a_big_file_is_opened_earlier_when_played(self):
        """4K: a second ahead, 1080p half a second; an export has half a second for both."""
        view, said = made([clip("a", "x", 0, 60, 5), clip("b", "y", 60, 60, 9)], [clip("c", "z", 60, 60, 9)]), []
        view["tracks"][1]["clips"][0]["media"].update(width=3840, height=2160)
        for lean, want in ((False, {"z": 30, "y": 45}), (True, {"z": 45, "y": 45})):
            plan, first, t = startsahead.StartsAhead(), {}, [0.0]
            readers = mock.Mock(expect=lambda coming: [first.setdefault(c[0], f) for c in coming], lean=lean)
            with mock.patch.object(startsahead.time, "monotonic", lambda: t[0]):
                for f in range(60):
                    t[0] += 1 / FPS
                    plan.look(readers, view, f, 1.0)
            with self.subTest(lean=lean):
                self.assertEqual(set(first), set(want))
                for path, at in want.items():
                    self.assertLessEqual(abs(first[path] - at), 1)

    def test_a_clip_that_cannot_be_read_is_left_to_the_renderer(self):
        p = made([clip("a", "x", 0, 20, 5), clip("b", "y", 20, 10, 9), clip("c", "z", 30, 10, 9)])
        p["tracks"][0]["clips"][1]["transform"] = {"scale": "wide"}
        self.assertEqual([s.path for s in startsahead.StartsAhead().coming(p, 15, 20, 1.0)], ["z"])


class StreamCase(yuv.ExportCase):
    clip = yuv.ExportCase.clip

    def setUp(self):
        self.main, self.started, real = threading.get_ident(), [], videoreader.Stream.__init__

        def init(stream, *a, **k):
            self.started.append((a[0], threading.get_ident() == self.main))
            real(stream, *a, **k)
        self.live, self.most, real_close = set(), 0, videoreader.Stream.close          # (the ffmpegs there are at one time, and the most there were)

        def counted(stream, *a, **k):
            init(stream, *a, **k)
            self.live.add(stream)
            self.most = max(self.most, len(self.live))

        def close(stream):
            real_close(stream)
            self.live.discard(stream)
        for p in (mock.patch.object(videoreader.Stream, "__init__", counted), mock.patch.object(videoreader.Stream, "close", close)):
            p.start()
            self.addCleanup(p.stop)

    def late(self):
        """The streams started when their picture was already asked for."""
        return [path for path, here in self.started if here]


class ExportTests(StreamCase):
    def cuts(self, n=5, frames=20):
        """Each clip from further back in its file than the one before: no stream can read on to it, however far ahead is looked."""
        return self.project([self.clip(i, self.colour if i % 2 else self.other, frames * i, frames, 60 - 15 * i) for i in range(n)])

    def test_only_the_first_clip_waits(self):
        self.export(self.cuts(), 100)
        self.assertEqual((len(self.started), len(self.late())), (5, 1))

    def test_the_same_pictures(self):
        """Frame by frame what it is without."""
        new = yuv.planes(self.export(self.cuts(), 100, "new.mp4")[0])
        with mock.patch.object(videoreader.Readers, "expect", lambda self, coming: None):
            old = yuv.planes(self.export(self.cuts(), 100, "old.mp4")[0])
        self.assertEqual((len(new), len(old)), (100, 100))
        for i, ((y, c), (y2, c2)) in enumerate(zip(new, old)):
            with self.subTest(frame=i):
                np.testing.assert_array_equal(y, y2)
                np.testing.assert_array_equal(c, c2)

    def test_backwards_and_opened_ahead_stay_under_the_limit(self):
        """Clips played backwards one after the other, in stretches, on two layers, with the next ones opened ahead: what is open at one
        time is what is shown, what was just shown and what waits, never more than there may be."""
        def back(i, k, n=16):                        # (each from a part of its file of its own, further back than the one before)
            return self.clip(10 * k + i, self.colour if (i + k) % 2 else self.other, n * i, n, 66 - 22 * i, speed_curve=yuv.BACK)
        p = self.project([back(i, 0) for i in range(4)], [back(i, 1) for i in range(4)])
        wasted, early, real, begun = [], [], videoreader.Readers._leave, videoreader.Readers._begun

        def leave(readers, key, gone=False):
            wasted.append(key)
            real(readers, key, gone)

        def begin(readers, s):
            if s.job.seen == readers.frame:
                early.append(s.first)
            begun(readers, s)
        with mock.patch.object(yuv.tween.Frames, "back_count", lambda *a: 8):
            with mock.patch.object(videoreader.Readers, "_leave", leave), mock.patch.object(videoreader.Readers, "_begun", begin):
                self.export(p, 64)
            self.assertLessEqual(self.most, 2 * 3 + videoreader.AHEAD_STREAMS)
            self.assertEqual((wasted, len(self.started)), ([], 16))                     # (each clip is two stretches, and takes the one opened for it,
            self.assertEqual(early, [])                                                 # not the second stretch that of a clip to come)
            self.assertEqual(self.live, set())
            for most in (6, 7):                          # (as many as there may be, reached)
                self.most = 0
                with mock.patch.object(videoreader, "MOST_STREAMS", most):
                    self.export(p, 64)
                self.assertLessEqual(self.most, most)

    def test_many_layers_and_the_next_ones(self):
        """Seven layers, and seven others after the cut, where there may be nine: those shown stay, two of the next are there before it."""
        tr = lambda i: {"x": (i % 3 - 1) * 0.3, "y": (i // 3 - 1) * 0.3, "scale": 0.3, "rotation": 0.0, "opacity": 1.0}
        p = self.project(*[[self.clip(i, self.colour if i % 2 else self.other, 0, 20, 50 + 3 * i, transform=tr(i)),
                            self.clip(10 + i, self.other if i % 2 else self.colour, 20, 10, 6 * i, transform=tr(i))] for i in range(7)])
        with mock.patch.object(videoreader, "MOST_STREAMS", 9):
            self.export(p, 30)
        self.assertLessEqual(self.most, 9)
        self.assertEqual(len(self.started), 14)          # (none closed and opened again)
        self.assertEqual(len(self.started) - len(self.late()), 2)

    def test_nothing_is_left(self):
        """No stream, no thread, once the export is done."""
        seen, real = [], renderexport._Video.close

        def close(video):
            real(video)
            seen.append(video.readers)
        with mock.patch.object(renderexport._Video, "close", close):
            self.export(self.cuts(), 50)
        self.assertEqual([(r.streams, r.opening) for r in seen], [([], {})])
        self.assertFalse([t for t in threading.enumerate() if t.name == "streams-ahead"])

    def test_no_stream_for_what_is_past_the_end(self):
        self.export(self.cuts(), 35)
        self.assertEqual(len(self.started), 2)


class ReadersTests(StreamCase):
    def readers(self, **more):
        r = videoreader.Readers(**more)
        self.addCleanup(r.close)
        return r

    def wait(self, r):
        for job in list(r.opening.values()):
            self.assertTrue(job.done.wait(20))

    def at(self, k):
        """(path, us, w, h) of something to come: all of them too far apart for one stream to read on to the next."""
        return ((self.colour, self.other)[k % 2], round((k // 2) * 0.1 * S), W, H - 2 * (k // 2))

    def test_no_more_than_a_few_wait(self):
        r = self.readers()
        r.lean = True
        r.next_frame()
        r.expect([self.at(k) for k in range(10)])
        self.assertEqual(len(r.opening), videoreader.AHEAD_STREAMS)
        self.assertEqual([(j.path, j.us) for j in r.opening.values()], [self.at(k)[:2] for k in range(videoreader.AHEAD_STREAMS)])      # the nearest

    def test_what_did_not_begin_is_closed(self):
        r = self.readers()
        r.next_frame()
        r.expect([self.at(0)])
        self.wait(r)
        r.next_frame()
        self.assertEqual(len(r.streams), 1)
        for _ in range(videoreader.IDLE_FRAMES + 2):
            r.next_frame()
        self.assertEqual((r.streams, r.opening), ([], {}))

    def test_the_preview_always_has_the_next_one(self):
        """Playing, the RAM preview fills the memory until little is left, and lets go of its own when it runs short: with nothing opened
        ahead then, a minute of cuts lost 54 frames. One is what the cut would open anyway."""
        r = self.readers(preview=True)
        for gigabytes, most in ((8.0, 4), (1.2, 1), (0.9, 1), (0.3, 1)):
            with self.subTest(gigabytes), mock.patch.object(sysmem, "available", lambda: (int(gigabytes * 2 ** 30), 16 << 30)):
                r.next_frame()
                r.expect([self.at(k) for k in range(6)])
                self.assertEqual(len(r.opening), most)

    def test_the_preview_keeps_the_streams_it_shows(self):
        """Six layers playing: none of them is closed for one to come."""
        r = self.readers(preview=True)
        with mock.patch.object(videoreader, "MAX_STREAMS", 2):
            for f in range(3):
                r.next_frame()
                for path in (self.colour, self.other):
                    self.assertIsNotNone(r.get(path, round((f + 0.5) * S / FPS), W, H))
                r.expect([(self.colour, 2 * S, W, H)])
            self.assertEqual((len(r.streams), len(r.opening), len(self.started)), (2, 0, 2))

    def test_they_give_way_when_memory_runs_short(self):
        """Four wait; short of memory the nearest one, the others are closed; with less than a gigabyte left none. And no more again for
        five seconds, though what was closed made room."""
        r, free, clock = self.readers(), [8.0], [100.0]
        r.lean = True
        coming = [self.at(k) for k in range(6)]

        def after(gigabytes, seconds=0.1):
            free[0], clock[0] = gigabytes, clock[0] + seconds
            r.next_frame()
            r.expect(coming)
            self.wait(r)
            return [(j.path, j.us) for j in r.opening.values()], len(self.live)
        near = [c[:2] for c in coming]
        with mock.patch.object(sysmem, "available", lambda: (int(free[0] * 2 ** 30), 16 << 30)), \
                mock.patch.object(videoreader.time, "monotonic", lambda: clock[0]):
            self.assertEqual(after(8.0), (near[:4], 4))
            self.assertEqual(after(1.2), (near[:1], 1))
            self.assertEqual(after(8.0), (near[:1], 1))              # (not at once)
            self.assertEqual(after(0.9), ([], 0))
            self.assertEqual(after(8.0, 4.0), ([], 0))
            self.assertEqual(after(8.0, 2.0), (near[:4], 4))

    def test_with_little_left_of_a_small_memory(self):
        """0.9 of 8 GB is not short of memory by the share of it, and still too little for four of an export's: none waits, as it says."""
        for lean, most in ((True, 0), (False, 1)):
            r = self.readers(preview=not lean)
            r.lean = lean
            with self.subTest(lean=lean), mock.patch.object(sysmem, "available", lambda: (int(0.9 * 2 ** 30), 8 << 30)):
                r.next_frame()
                r.expect([self.at(k) for k in range(6)])
                self.assertEqual(len(r.opening), most)

    def test_the_nearest_stay(self):
        """A big file is opened long before it begins, and what begins before it turns up after it: short of memory, or with as many open as
        there may be, the one that begins last gives way."""
        far, near, new = self.at(0), self.at(1), self.at(2)
        r, free = self.readers(preview=True), [8.0]
        with mock.patch.object(sysmem, "available", lambda: (int(free[0] * 2 ** 30), 16 << 30)):
            r.next_frame()
            r.expect([far])
            r.expect([near, far])
            self.assertEqual([j.path for j in r.opening.values()], [near[0], far[0]])
            free[0] = 1.2
            r.next_frame()
            r.expect([near, far])
            self.assertEqual([(j.path, j.us) for j in r.opening.values()], [near[:2]])
        r.close()
        r = self.readers(preview=True)
        with mock.patch.object(videoreader, "MAX_STREAMS", 3):
            r.next_frame()
            self.assertIsNotNone(r.get(self.colour, 2 * S, W, H))                 # (shown)
            r.expect([far])
            r.expect([near, far])
            self.wait(r)
            r.expect([new, near, far])
            self.assertEqual([(j.path, j.us) for j in r.opening.values()], [new[:2], near[:2]])
            self.assertIsNotNone(r.get(self.other, 2 * S, W, H))                  # (another is shown: the further one goes, not the one shown)
            self.assertEqual([(j.path, j.us) for j in r.opening.values()], [new[:2]])
            self.assertEqual(len(self.live), 3)
            self.assertEqual({s.first for s in r.streams if s.job is None}, {60})

    def test_the_furthest_of_two_gives_way(self):
        r = self.readers(preview=True)
        with mock.patch.object(videoreader, "MAX_STREAMS", 3):
            r.next_frame()
            self.assertIsNotNone(r.get(self.colour, 2 * S, W, H))
            r.expect([self.at(1), self.at(3)])
            self.wait(r)
            r.expect([self.at(2), self.at(1), self.at(3)])
            self.wait(r)
        self.assertEqual([(j.path, j.us) for j in r.opening.values()], [self.at(2)[:2], self.at(1)[:2]])
        self.assertEqual(len(self.started), 4)                                  # (the nearer one was not closed and opened again)

    def test_what_begins_now_counts(self):
        """Four wait and the first of them begins: one more is opened only in place of the furthest."""
        r = self.readers()
        r.lean = True
        r.next_frame()
        r.expect([self.at(k) for k in range(4)])
        self.wait(r)
        r.next_frame()
        r.expect([self.at(k) for k in (9, 1, 2, 3)])
        self.assertEqual([j.us for j in r.opening.values()], [self.at(k)[1] for k in (0, 9, 1, 2)])

    def test_no_more_after_a_jump(self):
        """The playhead went elsewhere: those that wait stay a moment, and no others come to them until they are closed."""
        r = self.readers()
        r.lean = True
        r.next_frame()
        r.expect([self.at(k) for k in range(4)])
        for _ in range(3):
            r.next_frame()
        r.expect([self.at(k) for k in range(4, 8)])
        self.wait(r)
        self.assertEqual((len(r.opening), len(self.live)), (4, 4))

    def test_a_frame_before_what_was_said(self):
        """Rounded otherwise, the clip begins with the frame before the one it was opened for: that is in the stream too."""
        r = self.readers()
        r.next_frame()
        r.expect([(self.colour, round(30.02 * S / FPS), W, H)])
        self.wait(r)
        r.next_frame()
        self.assertIsNotNone(r.get(self.colour, round(29.98 * S / FPS), W, H))
        self.assertEqual((len(self.started), self.late()), (1, []))

    def test_a_part_of_a_preview_proxy(self):
        """Its first frame is another time of the file: the stream is opened at the place in the part."""
        r = self.readers()
        with mock.patch.object(videoreader.Readers, "through_proxy", lambda r, path, w, h, us=0: (self.other, True, S)), \
                mock.patch.object(videoreader.Readers, "_part_ahead", lambda *a: None):
            r.next_frame()
            r.expect([(self.colour, round(1.5 * S), W, H)])
            self.wait(r)
            r.next_frame()
            self.assertIsNotNone(r.get(self.colour, round(1.5 * S), W, H))
        self.assertEqual(([s.first for s in r.streams], self.late()), ([14], []))

    def test_past_the_end_of_the_file(self):
        """A clip that begins after the file's last picture shows that one: it is opened there."""
        videoreader._picture_end(self.colour, 9 * S, True)                       # (known)
        r = self.readers()
        r.next_frame()
        r.expect([(self.colour, 9 * S, W, H)])
        self.wait(r)
        r.next_frame()
        self.assertIsNotNone(r.get(self.colour, 9 * S, W, H))
        self.assertEqual((len(self.started), self.late()), (1, []))

    def test_one_that_cannot_be_opened(self):
        """ffmpeg could not be started once: the next ones are opened all the same."""
        real, fails = videoreader._spawn, [OSError("no more processes")]

        def spawn(*a):
            if fails:
                raise fails.pop()
            return real(*a)
        r = self.readers()
        with mock.patch.object(videoreader, "_spawn", spawn):
            r.next_frame()
            r.expect([self.at(0), self.at(1)])
            self.wait(r)
            r.next_frame()
        self.assertEqual([s.path for s in r.streams], [self.at(1)[0]])

    def test_left_while_it_is_being_opened(self):
        """Slow to open, and not wanted any more meanwhile: closed as soon as it is open, and the one after it never opened."""
        go, at_it, real = threading.Event(), threading.Event(), videoreader.Readers._new

        def new(*a):
            at_it.set()
            go.wait(20)
            return real(*a)
        r = self.readers()
        self.addCleanup(go.set)
        with mock.patch.object(videoreader.Readers, "_new", new):
            r.next_frame()
            r.expect([self.at(0), self.at(1)])
            jobs = list(r.opening.values())
            self.assertTrue(at_it.wait(20))
            for _ in range(videoreader.IDLE_FRAMES + 2):
                r.next_frame()
            self.assertEqual(r.opening, {})
            go.set()
            for job in jobs:
                self.assertTrue(job.done.wait(20))
            r.close()
        self.assertEqual((len(self.started), self.live, r.streams), (1, set(), []))

    def test_room_waits_for_one_that_is_being_opened(self):
        """What gives way to a picture asked for now is closed before that one's stream is started, though it is just being opened."""
        go, at_it, real = threading.Event(), threading.Event(), videoreader.Readers._new

        def new(readers, *a):
            if threading.get_ident() != self.main:
                at_it.set()
                go.wait(20)
            return real(readers, *a)
        r = self.readers()
        self.addCleanup(go.set)
        with mock.patch.object(videoreader.Readers, "_new", new), mock.patch.object(videoreader, "MAX_STREAMS", 1):
            r.next_frame()
            r.expect([self.at(0)])
            job = next(iter(r.opening.values()))
            self.assertTrue(at_it.wait(20))
            threading.Timer(0.3, go.set).start()
            self.assertIsNotNone(r.get(self.other, 2 * S, W, H))
            self.assertTrue(job.done.wait(20))
        self.assertEqual((self.most, len(self.live)), (1, 1))

    def test_closed_while_some_wait(self):
        """The project is closed: what is open for clips to come ends too, though no frame was drawn since."""
        r = self.readers()
        r.next_frame()
        r.expect([self.at(0), self.at(1)])
        self.wait(r)
        self.assertEqual(len(self.live), 2)
        r.close()
        self.assertEqual((self.live, r.opening), (set(), {}))

    def test_asked_for_while_it_is_being_opened(self):
        """The clip begins before its stream is open: that one is waited for, no other is started."""
        real = videoreader.Readers._new

        def new(readers, *a):
            if threading.get_ident() != self.main:
                time.sleep(0.3)
            return real(readers, *a)
        r = self.readers()
        with mock.patch.object(videoreader.Readers, "_new", new):
            r.next_frame()
            r.expect([self.at(0)])
            r.next_frame()
            self.assertIsNotNone(r.get(*self.at(0)))
        self.assertEqual((len(self.started), self.late()), (1, []))

    def test_one_still_to_come_is_not_waited_for(self):
        """Another clip shows the file near where the next one begins: it does not wait until that one's stream is open, and leaves it alone."""
        r = self.readers()
        r.next_frame()
        r.expect([(self.colour, S, W, H)])
        job = next(iter(r.opening.values()))
        self.wait(r)
        job.done = mock.Mock()
        self.assertIsNotNone(r.get(self.colour, S, W, H))
        job.done.wait.assert_not_called()
        self.assertEqual((len(self.late()), len(r.opening)), (1, 1))

    def test_two_clips_of_a_file_take_turns(self):
        """Half a second apart, both shown: each has its stream, neither takes the other's further."""
        r = self.readers()
        for f in range(5):
            r.next_frame()
            for at in (f, f + 15):
                self.assertIsNotNone(r.get(self.colour, round((at + 0.5) * S / FPS), W, H))
        self.assertEqual(len(self.started), 2)

    def test_an_export_with_little_memory_goes_on_with_few(self):
        r = self.readers()
        r.lean = True
        for gigabytes, most in ((0.5, videoreader.MAX_STREAMS), (8.0, videoreader.MAX_STREAMS + 2)):
            with self.subTest(gigabytes), mock.patch.object(sysmem, "available", lambda: (int(gigabytes * 2 ** 30), 16 << 30)):
                r.next_frame()
                for k in range(videoreader.MAX_STREAMS + 2):
                    self.assertIsNotNone(r.get(*self.at(k)))
                self.assertEqual(len(self.live), most)

    def test_one_that_reads_on_there(self):
        """Nothing shows the file now, and a stream of it soon comes by the place: it is kept for that and no other opened - unless it is too
        far, the picture is of another size, or a clip shows that stream now."""
        def after(frames, coming, lean=True, reading=False):
            r = self.readers()
            r.lean = lean
            for f in range(frames + 1):
                r.next_frame()
                if f == 0 or reading:
                    self.assertIsNotNone(r.get(self.colour, round((f + 0.5) * S / FPS), W, H))
                r.expect([coming] if f > 1 else [])
            return len(r.opening), len(r.streams)
        there = lambda i, w=W, h=H: (self.colour, round((i + 0.5) * S / FPS), w, h)
        far = videoreader.SCRUB_READ_ON
        self.assertEqual(after(2, there(far)), (0, 1))
        self.assertEqual(after(videoreader.IDLE_FRAMES + 5, there(far)), (0, 1))
        self.assertEqual(after(2, there(far + 1)), (1, 1))
        self.assertEqual(after(2, there(far, W // 4, H // 4)), (1, 1))
        self.assertEqual(after(2, there(far), reading=True), (1, 1))

    def test_two_clips_of_a_file_need_two_streams(self):
        """The clip showing now, four times as fast, comes by the very frame the next one begins with, whose stream is nearer to it than its
        own: whichever takes which, there is one for each and neither waits."""
        r = self.readers()
        r.lean = True
        for f in range(6):
            r.next_frame()
            if f < 5:
                r.expect([(self.colour, round(8.5 * S / FPS), W, H)])
                self.wait(r)
            self.assertIsNotNone(r.get(self.colour, round((4 * f + 0.5) * S / FPS), W, H))
        self.assertIsNotNone(r.get(self.colour, round(8.5 * S / FPS), W, H))
        self.assertEqual((len(self.started), len(self.late())), (2, 1))


class PlayTests(StreamCase):
    def test_playing_over_cuts_starts_none_at_the_cut(self):
        from kiasecut.ui import player
        view = dict(self.project([self.clip(i, self.colour if i % 2 else self.other, 20 * i, 20, 60 - 15 * i) for i in range(4)]), shared_copy=True)
        devices = mock.Mock()
        devices.defaultAudioOutput = lambda: mock.Mock(isNull=lambda: True)          # (silent: the clock alone)
        with mock.patch.object(player, "QMediaDevices", devices):
            w = player.Worker()
            th = threading.Thread(target=w.run, daemon=True)
            th.start()
            self.main = th.ident
            try:
                w.set_view(view, self.dir)
                end = time.monotonic() + 20
                while not w.length and time.monotonic() < end:
                    time.sleep(0.01)
                w.set_playing(True)
                while w.playing and time.monotonic() < end:
                    time.sleep(0.01)
            finally:
                w.stop()
                th.join(10)
        self.assertGreaterEqual(w.pos, 79)
        self.assertLessEqual(len(self.late()), 1)                # (the first clip's)
        self.assertEqual(len(self.started), 4)


if __name__ == "__main__":
    unittest.main()
