"""曲線變速 with 可倒放 (a speed curve that holds at 0 and plays backwards under it), 補格 (最近幀 / 混合 / 光流 between two
frames of a slowed video, tween.py) and the timeline's speed line."""
import math
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import audiomix, build, edit, project, render, renderexport, tween, videoreader  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
FFMPEG = build.find_ffmpeg()
VIDEO = "/mnt/windows/KIASE_LINUX_STORE/tempMp4/1986289086.mp4"


def video_proj(path="x.mp4", dur=4 * S, src_len=20 * S, fps=30):
    c = {"id": "v", "type": "video", "name": "x", "start_us": 0, "duration_us": dur, "source_start_us": S,
         "media": {"path": path, "duration_us": src_len, "width": 64, "height": 36}, "transform": {}, "volume": 1.0}
    p = project.new(64, 36, fps)
    p["tracks"] = [{"id": "t", "kind": "video", "name": "v", "clips": [c]}]
    project.link(p)
    return p, c


class CurveTests(unittest.TestCase):
    def test_plain_curves_are_as_before(self):
        pts = [[0, 1], [0.5, 4], [1, 1]]
        u = np.linspace(0, 1, 41)
        s = [project.curve_speed_at(pts, x) for x in u]
        self.assertTrue(all(v >= 1 - 1e-9 for v in s))
        self.assertAlmostEqual(project.curve_progress(pts, 0), 0.0)
        self.assertAlmostEqual(project.curve_progress(pts, 1), 1.0)
        prog = [project.curve_progress(pts, x) for x in u]
        self.assertEqual(prog, sorted(prog))
        flat = [[0, 2], [1, 2]]
        self.assertAlmostEqual(project.curve_mean(flat), 2.0, places=6)

    def test_reverse_goes_back_and_forth(self):
        p, c = video_proj()
        edit.set_speed_curve(p, "v", [[0, 1], [0.5, -1], [1, 1]], reverse=True)
        self.assertTrue(project.curve_reverses(c))
        dur = c["duration_us"]
        src = [project.source_time(c, t) for t in np.linspace(0, dur, 81)]
        lo, hi = project.source_window(c)
        self.assertAlmostEqual(min(src), lo, delta=2000)
        self.assertAlmostEqual(max(src), hi, delta=2000)
        self.assertEqual(lo, S)                                     # (the window starts where the clip's source does)
        self.assertAlmostEqual(hi - lo, 4 * S, delta=2000)          # (it plays the same part of its source: 4 s)
        self.assertGreater(src[20], src[0])                          # forwards, then
        self.assertLess(src[60], src[40])                            # backwards
        self.assertTrue(project.plays_backwards(c, dur / 2))
        self.assertFalse(project.plays_backwards(c, 0))

    def test_reverse_ranges(self):
        p, c = video_proj()
        self.assertEqual(project.reverse_ranges(c), [])
        edit.set_speed_curve(p, "v", [[0, 1], [0.3, 1], [0.5, -0.7], [0.7, 1], [1, 1]], reverse=True)
        (lo, hi), = project.reverse_ranges(c)
        turns = [project.source_time(c, t) for t in np.linspace(0, c["duration_us"], 401)]
        top = max(range(401), key=lambda i: turns[i] if i < 200 else -1)
        self.assertAlmostEqual(hi, turns[top], delta=S / 100)              # from the turn back
        self.assertAlmostEqual(lo, min(turns[top:300]), delta=S / 100)     # to where it goes forwards again

    def test_zero_holds(self):
        pts = [[0, 0], [1, 0]]
        with self.assertRaises(edit.EditError):
            edit._clean_curve(pts, reverse=True)
        self.assertEqual(project.curve_speed_at([[0, 1], [0.5, 0], [1, 1]], 0.5), 0)

    def test_reverse_off_lifts_the_speeds(self):
        p, c = video_proj()
        edit.set_speed_curve(p, "v", [[0, 1], [0.5, -2], [1, 1]], reverse=True)
        edit.set_speed_curve(p, "v", {"points": None, "reverse": False})
        self.assertNotIn("reverse", c["speed_curve"])
        self.assertEqual(min(s for _u, s in c["speed_curve"]["points"]), project.CURVE_MIN)
        edit.set_speed_curve(p, "v", [[0, 1], [0.5, -2], [1, 1]])            # (without 可倒放 nothing goes under 0.1)
        self.assertEqual(c["speed_curve"]["points"][1][1], project.CURVE_MIN)

    def test_save_load(self):
        p, c = video_proj()
        edit.set_speed_curve(p, "v", [[0, 1], [0.5, -1], [1, 2]], reverse=True)
        edit.set_frame_interp(p, "v", "flow")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.kiase")
            project.save(p, path)
            q = project.load(path)
        k = edit.find(q, "v")[1]
        self.assertEqual(k["speed_curve"], c["speed_curve"])
        self.assertEqual(k["frame_interp"], "flow")
        self.assertEqual(k["duration_us"], c["duration_us"])

    def test_frame_interp(self):
        p, c = video_proj()
        self.assertEqual(project.frame_interp(c), "nearest")
        edit.set_frame_interp(p, "v", "blend")
        self.assertEqual(c["frame_interp"], "blend")
        edit.set_frame_interp(p, "v", "nearest")
        self.assertNotIn("frame_interp", c)
        with self.assertRaises(edit.EditError):
            edit.set_frame_interp(p, "v", "magic")
        edit.set_frame_interp(p, "v", "blend")
        self.assertTrue(renderexport.needs_renderer(p))


def numbered(j, w=32, h=16):
    """A picture of frame j: grey level 8 * j, with a white square at x = 2 * j (both wrapping round)."""
    a = np.zeros((h, w, 4), np.uint8)
    a[..., :3] = 8 * j % 256
    a[..., 3] = 255
    a[4:10, 2 * j % w:2 * j % w + 6, :3] = 255
    return tween.to_image(a)


class FakeVideo:
    """video_frame for a 10 fps file of numbered() pictures that records what it was asked."""
    fps = 10.0

    def __init__(self):
        self.asked = []

    def __call__(self, path, us, w, h):
        j = videoreader.Readers._frame({"fps": self.fps}, us)
        self.asked.append(j)
        return numbered(j)


class TweenTests(unittest.TestCase):
    def setUp(self):
        self.info = videoreader.info
        videoreader.info = lambda path: {"fps": 10.0, "w": 32, "h": 16}
        self.fake = FakeVideo()
        self.frames = tween.Frames(self.fake)

    def tearDown(self):
        videoreader.info = self.info

    def clip(self, **kw):
        return dict({"id": "v", "type": "video", "duration_us": 10 * S, "source_start_us": 0}, **kw)

    def test_nearest_forwards_asks_as_ever(self):
        pic = self.frames.video(self.clip(), "f", 350_000, 0, 32, 16)
        self.assertEqual(tween.to_array(pic)[0, 0, 0], 8 * 3)
        self.assertEqual(self.fake.asked, [3])
        self.assertFalse(self.frames.kept)

    def test_blend_halfway(self):
        c = self.clip(frame_interp="blend")
        pic = self.frames.video(c, "f", 350_000, 0, 32, 16)          # half way from frame 3 to 4
        self.assertAlmostEqual(int(tween.to_array(pic)[0, 0, 0]), 28, delta=1)
        self.assertEqual(self.fake.asked, [3, 4])
        self.frames.video(c, "f", 450_000, 0, 32, 16)                # 4 is kept: only 5 is read
        self.assertEqual(self.fake.asked, [3, 4, 5])
        self.frames.video(c, "f", 350_000, 0, 32, 16)                # back over it: what was mixed is kept
        self.assertEqual(self.fake.asked, [3, 4, 5])

    @unittest.skipUnless(tween.has_flow(), "needs OpenCV")
    def test_flow_moves_the_square(self):
        rng = np.random.default_rng(3)
        ground = np.repeat(np.repeat(rng.integers(0, 120, (24, 48), np.uint8), 4, 0), 4, 1)     # (a still, rough ground)
        a = np.dstack([ground] * 3 + [np.full_like(ground, 255)])
        b = a.copy()
        a[30:54, 40:64, :3] = 255
        b[30:54, 64:88, :3] = 255                                    # the square moves 24 px
        mid = tween.warp(a, b, tween.motion(a, b), 0.5)
        cols = np.where(mid[42, :, 0] > 200)[0]
        self.assertAlmostEqual(cols.mean(), 63.5, delta=4)           # half way, one square
        self.assertGreater(len(cols), 16)
        faint = tween.blend(a, b, 0.5)[42, :, 0]
        self.assertLess(int((faint > 200).sum()), 4)                 # (blending gives two faint ones)

    def test_flow_without_opencv_blends(self):
        was = tween._cv2
        tween._cv2 = None
        try:
            pic = self.frames.video(self.clip(frame_interp="flow"), "f", 350_000, 0, 32, 16)
            self.assertAlmostEqual(int(tween.to_array(pic)[0, 0, 0]), 28, delta=1)
        finally:
            tween._cv2 = was

    def test_backwards_reads_forwards_in_chunks(self):
        c = self.clip(speed_curve={"points": [[0, -1], [1, -1]], "reverse": True})
        got = []
        for j in range(25, 5, -1):
            pic = self.frames.video(c, "f", j * 100_000 + 10_000, 5 * S, 32, 16)
            got.append(int(tween.to_array(pic)[0, 0, 0]) // 8)
        self.assertEqual(got, list(range(25, 5, -1)))
        self.assertEqual(self.fake.asked, list(range(0, 26)))           # (once, forwards, from the stretch's start)

    def test_backwards_reads_fit_the_memory(self):
        was = tween.KEEP_BYTES
        tween.KEEP_BYTES = 32 * 16 * 4 * 20                          # (room for 20 frames: reads of 10)
        try:
            c = self.clip(speed_curve={"points": [[0, -1], [1, -1]], "reverse": True})
            for j in range(25, 5, -1):
                self.frames.video(c, "f", j * 100_000 + 10_000, 5 * S, 32, 16)
            self.assertEqual(self.fake.asked, list(range(16, 26)) + list(range(6, 16)))
        finally:
            tween.KEEP_BYTES = was

    def test_forward_play_keeps_what_the_turn_shows(self):
        """Forwards at 2x to a turn, then back at 1x: every frame back was kept on the way there (also the ones 2x
        passes over), so going back reads nothing; past the stretch it reads as ever."""
        c = self.clip(duration_us=6 * S, speed_curve={"points": [[0, 2], [0.5, 2], [0.5001, -1], [1, -1]], "reverse": True})
        lo, hi = project.reverse_ranges(c)[0]
        asked_back = None
        for k in range(0, 60):
            t = k * 100_000
            self.frames.video(c, "f", project.source_time(c, t), t, 32, 16)
            if asked_back is None and project.plays_backwards(c, t):
                asked_back = len(self.fake.asked)
        self.assertGreater(hi - lo, 2 * S)
        self.assertEqual(len(self.fake.asked), asked_back)                 # nothing read going back
        first = self.fake.asked.index(math.floor(lo / 100_000))
        self.assertEqual(self.fake.asked[first:], list(range(self.fake.asked[first], self.fake.asked[-1] + 1)))

    def test_arrays_of_yuv_pictures_are_their_own(self):
        """A YUV picture's array (what 混合 / 光流 mix in the GPU preview) is a copy: it was a view of an RGBA picture made
        for the moment, whose memory the next pictures took over - the preview showed stripes of colour."""
        w, h = 64, 32
        data = bytearray(videoreader.YuvImage.size(w, h))
        data[:w * h] = bytes(range(64)) * (w * h // 64)
        data[w * h:] = bytes([128]) * (w * h // 2)
        pic = videoreader.YuvImage(w, h, "bt709", False, data)
        a = tween.to_array(pic)
        want = a.copy()
        self.assertTrue(a.flags.owndata)
        junk = [QImage(w, h, QImage.Format_RGBA8888) for _ in range(64)]
        for q in junk:
            q.fill(0)
        np.testing.assert_array_equal(a, want)
        self.assertTrue(tween.to_array(numbered(3)).flags.owndata)

    def test_frames_kept_for_mixing_alone_are_few(self):
        c = self.clip(frame_interp="blend")
        for k in range(40):
            self.frames.video(c, "f", k * 100_000 + 50_000, 0, 32, 16)
        self.assertLessEqual(len(self.frames.kept), tween.PLAIN_KEEP)
        self.assertEqual(self.fake.asked, list(range(0, 41)))           # (still each frame once, forwards)

    def test_frames_of_two_sizes_are_mixed(self):
        """The first frame after a jump comes from the engine at the file's own size, the next from a stream at the size
        asked for: they are mixed at the smaller size (left unmixed, the clip held the first frame for a whole frame's time
        and then jumped - at 0.1x the start of the clip went back and forth)."""
        big = lambda j: tween.to_image(np.repeat(np.repeat(tween.to_array(numbered(j)), 2, 0), 2, 1))

        def fetch(path, us, w, h):
            j = videoreader.Readers._frame({"fps": 10.0}, us)
            self.fake.asked.append(j)
            return big(j) if j == 3 else numbered(j)
        self.frames.fetch = fetch
        pic = self.frames.video(self.clip(frame_interp="blend"), "f", 350_000, 0, 32, 16)
        self.assertEqual(tween._size_of(pic), (32, 16))
        self.assertAlmostEqual(int(tween.to_array(pic)[0, 0, 0]), 28, delta=1)

    def yuv(self, j, w=64, h=32):
        """Frame j as a YUV picture: a light square at x = 4 * j on a rough grey ground."""
        rng = np.random.default_rng(1)
        y = np.repeat(np.repeat(rng.integers(40, 120, (h // 4, w // 4), np.uint8), 4, 0), 4, 1)
        y[8:20, 4 * j:4 * j + 12] = 230
        uv = np.full((h // 2, w // 2, 2), 128, np.uint8)
        uv[4:10, 2 * j:2 * j + 6, 0] = 90
        return videoreader.YuvImage(w, h, "bt709", False, bytearray(y.tobytes() + uv.tobytes()))

    def test_yuv_pictures_are_mixed_as_yuv(self):
        """The GPU preview's pictures are mixed plane by plane and stay YUV (turning both into RGBA took 110 ms a frame at
        1080p); what comes out is what mixing their RGBA gives."""
        self.frames.fetch = lambda path, us, w, h: self.yuv(videoreader.Readers._frame({"fps": 10.0}, us))
        for mode in ("blend",) + (("flow",) if tween.has_flow() else ()):
            pic = self.frames.video(self.clip(frame_interp=mode), "f", 350_000 if mode == "blend" else 360_000, 0, 64, 32)
            self.assertIsInstance(pic, videoreader.YuvImage)
            a, b = tween.to_array(self.yuv(3)), tween.to_array(self.yuv(4))
            t = round(0.5 * tween.STEPS) / tween.STEPS if mode == "blend" else round(0.6 * tween.STEPS) / tween.STEPS
            want = tween.blend(a, b, t) if mode == "blend" else tween.warp(a, b, tween.motion(a, b), t)
            diff = np.abs(tween.to_array(pic)[..., :3].astype(int) - want[..., :3].astype(int))
            self.assertLess(diff.mean(), 3.0, mode)

    def test_stand_ins_are_not_kept(self):
        def rough(path, us, w, h):
            self.frames.rough = True                                 # (as the preview's while the playhead is dragged)
            return self.fake(path, us, w, h)
        self.frames.fetch = rough
        c = self.clip(frame_interp="blend")
        self.frames.video(c, "f", 350_000, 0, 32, 16)
        back = self.clip(speed_curve={"points": [[0, -1], [1, -1]], "reverse": True})
        self.frames.video(back, "f", 2_510_000, 5 * S, 32, 16)
        self.assertEqual((len(self.frames.kept), len(self.frames.mixed)), (0, 0))
        self.assertEqual(self.fake.asked, [3, 4, 0, 25])                # (a backwards read stops at a stand-in)

    def test_frozen_is_untouched(self):
        c = self.clip(frame_interp="blend", freeze={"on": True, "src_us": 350_000})
        self.frames.video(c, "f", 350_000, 0, 32, 16)
        self.assertEqual(self.fake.asked, [3])


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class StreamFrameTests(unittest.TestCase):
    """A stream started anywhere inside a frame gives the frame asked for: ffmpeg's -ss inside a frame drops it and,
    in its first half, gives the next one twice - the frames read were one off, and streams started at different places
    did not agree (補格 mixed two copies of one frame, then jumped)."""

    def test_every_start(self):
        d = tempfile.mkdtemp()
        for rate in ("24", "30000/1001"):
            path = os.path.join(d, f"n{rate.replace('/', '_')}.mp4")
            subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"nullsrc=s=64x64:r={rate}:d=2,geq=lum='16+N*4':cb=128:cr=128", "-c:v", "libx264",
                            "-preset", "ultrafast", "-qp", "0", "-g", "12", "-pix_fmt", "yuv420p", path], check=True)
            fps = videoreader.info(path)["fps"]
            for off in (0.0, 0.25, 0.5, 0.75):
                for start in (0, 7):
                    s = videoreader.Stream(path, int((start + off) * S / fps), 64, 64, fps, None)
                    try:
                        for want in range(start, start + 4):
                            i = s.index_of(int((want + 0.3) * S / fps))
                            got = round(float(tween.to_array(s.read_to(i))[..., 0].mean()) * 219 / 255 / 4)
                            self.assertEqual(got, want, (rate, off, start))
                    finally:
                        s.close()


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class ReverseSoundTests(unittest.TestCase):
    def test_sound_plays_backwards(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "sweep.wav")
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "aevalsrc=sin(2*PI*(300*t+75*t*t)):s=48000:d=4", "-ac", "2", "-c:a", "pcm_s16le", path], check=True)
        c = {"id": "s", "type": "audio", "name": "x", "start_us": 0, "duration_us": 4 * S, "source_start_us": 0,
             "media": {"path": path, "duration_us": 4 * S}, "volume": 1.0}
        p = project.link(dict(project.new(), tracks=[{"id": "a", "kind": "audio", "name": "a", "clips": [c]}]))
        edit.set_speed_curve(p, "s", [[0, -1], [1, -1]], reverse=True)
        self.assertAlmostEqual(c["duration_us"], 4 * S, delta=S // 100)
        mix = audiomix.Mixer(d)
        mix.set_view(p)
        mix.thread.join()

        def pitch(first):
            pcm = np.frombuffer(b"".join(mix.mix(f, 30) for f in range(first, first + 10)), np.int16).reshape(-1, 2)
            a = pcm.astype(np.float32).mean(axis=1)
            f = np.abs(np.fft.rfft(a * np.hanning(len(a))))
            return np.argmax(f) * audiomix.RATE / len(a)
        self.assertGreater(pitch(5), pitch(100) + 300)               # the sweep goes up: backwards it comes down


@unittest.skipUnless(FFMPEG and os.path.exists(VIDEO), "needs ffmpeg and the test video")
class RenderTests(unittest.TestCase):
    """A clip that plays backwards shows the frame its curve is at, in both renderers (the readers only read forwards)."""

    def proj(self, curve=None, src=0, dur=2 * S):
        inf = videoreader.info(VIDEO)
        c = {"id": "v", "type": "video", "name": "x", "start_us": 0, "duration_us": dur, "source_start_us": src,
             "media": {"path": VIDEO, "duration_us": 10 * S, "width": inf["w"], "height": inf["h"]}, "transform": {}, "volume": 1.0}
        p = project.new(320, 180, 30)
        p["tracks"] = [{"id": "t", "kind": "video", "name": "v", "clips": [c]}]
        project.link(p)
        if curve:
            edit.set_speed_curve(p, "v", curve, reverse=True)
        return p, c

    def frames(self, renderer_of, frames):
        """Render the clip played backwards at frames (on a renderer renderer_of(video_frame) makes): each shows the source
        frame its curve is at - the one asked of the video_frame (or read with the frames before it, backwards), and its
        picture is that of a clip that plays from there (the decoders may differ a little: a first picture comes from the
        engine) more than it is the picture 10 frames away."""
        p, c = self.proj([[0, -1], [1, -1]])
        vid = renderexport._Video(p["fps"], 320, 180)
        asked = set()
        fps = videoreader.info(VIDEO)["fps"]

        def watch(path, us, w, h):
            asked.add(videoreader.Readers._frame({"fps": fps}, us))
            return vid(path, us, w, h)
        r = renderer_of(watch)
        try:
            got = []
            for f in frames:
                src_us = project.source_time(c, f * S / 30)
                got.append((src_us, self.grey(r.render(p, f, 320, 180))))
                self.assertIn(videoreader.Readers._frame({"fps": fps}, src_us), asked)
        finally:
            vid.close()
        for src_us, pic in got:
            near = []
            for k in (0, -10, 10):
                q, _k = self.proj(src=max(0, int(src_us + k * S / fps)))
                v = renderexport._Video(q["fps"], 320, 180)
                near.append(np.abs(pic - self.grey(render.Renderer(video_frame=v).render(q, 0, 320, 180))).mean())
                v.close()
            self.assertLess(near[0], 5.0)
            self.assertLess(near[0], min(near[1:]))

    @staticmethod
    def grey(img):
        img = img.convertToFormat(QImage.Format_RGBA8888)
        return tween.to_array(img)[..., :3].astype(np.float32)

    def test_cpu(self):
        self.frames(lambda vid: render.Renderer(video_frame=vid), (40, 41, 42, 20))

    def test_gl(self):
        from kiasecut import glrender
        try:
            r0 = glrender.make()
        except Exception as exc:                                     # (no OpenGL here)
            self.skipTest(str(exc))
        if not isinstance(r0, glrender.GLRenderer):
            self.skipTest("no OpenGL")

        def make(vid):
            r0.video_frame = vid
            return r0
        try:
            self.frames(make, (40, 41, 20))
        finally:
            r0.close()

    def test_flow_export_frames(self):
        p, c = self.proj(src=3 * S, dur=S)
        edit.set_speed(p, "v", 0.25)
        edit.set_frame_interp(p, "v", "flow")
        vid = renderexport._Video(p["fps"], 320, 180)
        r = render.Renderer(video_frame=vid)
        pics = [self.grey(r.render(p, f, 320, 180)) for f in range(6)]
        vid.close()
        self.assertTrue(all(np.abs(a - b).mean() < 30 for a, b in zip(pics, pics[1:])))


class TimelineLineTests(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.timeline import Timeline
        self.tl = Timeline()
        self.tl.resize(1200, 300)
        self.p, self.c = video_proj()
        edit.set_speed_curve(self.p, "v", [[0, 1], [0.5, 1], [1, 1]])
        self.tl.set_project(self.p)
        self.tl.px_per_s, self.tl.scroll_s = 100.0, 0.0
        self.tl.heights = {"t": 90}
        self.tl._layout()
        self.got = []
        self.tl.speedCurveEdited.connect(lambda cid, pts: self.got.append((cid, pts)))

    def point(self, i):
        band = self.tl._speed_band(self.c, 0)
        u, s = self.c["speed_curve"]["points"][i]
        return self.tl._speed_px(self.c, band, u, s)

    def test_hidden_until_asked(self):
        self.assertIsNone(self.tl._speed_hit(self.point(1)))
        self.tl.toggle_speed_line(self.c)
        self.assertEqual(self.tl._speed_hit(self.point(1))[2], 1)
        self.tl.grab()                                               # (it paints)

    def test_drag_a_point_up(self):
        self.tl.toggle_speed_line(self.c)
        q = self.point(1)
        QTest.mousePress(self.tl, Qt.LeftButton, Qt.NoModifier, q.toPoint())
        QTest.mouseMove(self.tl, (q + QPointF(0, -20)).toPoint())
        QTest.mouseRelease(self.tl, Qt.LeftButton, Qt.NoModifier, (q + QPointF(0, -20)).toPoint())
        self.assertEqual(len(self.got), 1)
        cid, pts = self.got[0]
        self.assertEqual(cid, "v")
        self.assertGreater(pts[1][1], 1.0)
        self.assertEqual([pts[0], pts[2]], [[0.0, 1.0], [1.0, 1.0]])

    def test_double_click_adds_right_click_removes(self):
        self.tl.toggle_speed_line(self.c)
        a, b = self.point(1), self.point(2)
        QTest.mouseDClick(self.tl, Qt.LeftButton, Qt.NoModifier, ((a + b) / 2).toPoint())
        self.assertEqual(len(self.got[-1][1]), 4)
        self.tl._menu(self.point(1).toPoint(), self.point(1).toPoint())
        self.assertEqual(self.got[-1][1], [[0.0, 1.0], [1.0, 1.0]])


class InspectorTests(unittest.TestCase):
    def test_rows(self):
        from kiasecut.ui.inspector import Inspector
        p, c = video_proj()
        edit.set_speed_curve(p, "v", [[0, 1], [1, 1]])
        ins = Inspector()
        ins.show_clips([c], 0, 30)
        box = ins.widgets["frame_interp"]
        self.assertEqual(box.currentData(), "nearest")
        got = []
        ins.frameInterpChosen.connect(lambda ids, m: got.append(m))
        ins.speedCurveChosen.connect(lambda ids, pts: got.append(pts))
        box.activated.emit(2)
        ed = ins.widgets["speed_curve"]
        ed.reverse.click()
        self.assertEqual(got, ["flow", {"points": None, "reverse": True}])
        edit.set_speed_curve(p, "v", got[1])
        ins.show_clips([c], 0, 30)
        self.assertTrue(ins.widgets["speed_curve"].field.signed)


if __name__ == "__main__":
    unittest.main()
