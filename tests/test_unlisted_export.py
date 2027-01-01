"""An export from the window, answered as it opens (MP4 / H.264), of a project that is nothing but cuts into a file of test_unlisted_files.py
(.ts, .mpg). MLT makes that one of any other file, and searches such a file its own way: its pictures were other ones than the preview's. So
the program's own renderer makes it where such a file is seen (renderexport.needs_renderer), and only there. From the command line too.
(Skipped without ffmpeg, OpenGL or MLT.)"""
import contextlib
import io
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from kiasecut import cli, gpu, project, renderexport, unread, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.client import EngineClient  # noqa: E402
from kiasecut.ui import main_window, window_export  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from tests import test_export_yuv as yuv, test_unlisted_files as files  # noqa: E402

S, W, H, FPS = yuv.S, yuv.W, yuv.H, yuv.FPS
AT = (0.5, 2.9, 1.7, 3.2)                       # seconds of the file: four cuts, not in order, of 5 frames
FRAMES = 5 * len(AT)
TS, OWN = "TS, 2.5 s between key frames", "KiaseCut 渲染器"


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL and yuv.mlt_works(), "needs ffmpeg, OpenGL 3.3 and MLT")
class WindowExportTests(files.Unlisted):
    MLT = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.home = tempfile.mkdtemp(dir=cls.dir)
        for name, value in (("app_root", lambda self: cls.home), ("default_library_root", lambda self: os.path.join(cls.home, "Library"))):
            p = mock.patch.object(MainWindow, name, value)
            p.start()
            cls.addClassCleanup(p.stop)
        cls.files["MP4"] = cls.video("thirty.mp4", ["-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate={FPS}:duration=4"], "scale=out_color_matrix=bt709:out_range=tv,")
        cls.addClassCleanup(cls.files.pop, "MP4")

    def setUp(self):
        super().setUp()
        self.out, self.boxes = os.path.join(self.dir, "window.mp4"), []
        self.addCleanup(lambda: os.path.exists(self.out) and os.remove(self.out))
        answers = {"exec": lambda dlg: QDialog.Accepted, "frames": lambda dlg: (0, FRAMES - 1), "spec": lambda dlg: {"format": "mp4_h264", "audio": True},
                   "result_options": lambda dlg: (self.out, 0.0, FRAMES / FPS, {"width": W, "height": H, "fps": FPS}, {"crf": 12, "preset": "ultrafast"})}
        for of, name, value in ([(main_window.ExportDialog, n, v) for n, v in answers.items()] + [(gpu, "enabled", False)]
                                + [(QMessageBox, n, lambda *a, n=n: self.boxes.append((n, a[2]))) for n in ("information", "warning", "critical")]):
            p = mock.patch.object(of, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.win = MainWindow()
        self.addCleanup(self.win.player.shutdown)        # (closed alone it goes on: it drew the frame it rested on while the next test forgot what is known of the file)
        self.addCleanup(self.win.close)
        self.addCleanup(setattr, self.win, "dirty", False)
        self.win.relink = lambda pr: True
        self.win.cache_dir = lambda: os.path.join(self.dir, "cache")
        self.win.show()

    def pump(self, until, seconds=60):
        end = time.monotonic() + seconds
        while not until() and time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)
        return until()

    def cuts(self, name, i=0, **more):
        """Four cuts into the file, one after the other; more: of each clip."""
        return [dict(self.clip(f"{i}{n}", self.files[name], 5 * n, 5, **more), source_start_us=round(t * S)) for n, t in enumerate(AT)]

    def exported(self, *tracks, frames=(0, FRAMES - 1)):
        """(who made it: what its window said as it ended, what the one at the end says) of the project exported from the window."""
        proj, panels, real = self.project(*tracks), [], window_export.ExportProgress
        self.win.set_project(proj)
        self.boxes.clear()
        if os.path.exists(self.out):
            os.remove(self.out)                          # (asked whether to write over it, the window would wait)
        with mock.patch.object(main_window.ExportDialog, "frames", lambda dlg: frames), \
                mock.patch.object(window_export, "ExportProgress", lambda *a: panels.append(real(*a)) or panels[0]), \
                mock.patch.object(EngineClient, "export", autospec=True, side_effect=EngineClient.export) as mlt, \
                mock.patch.object(renderexport, "export", side_effect=renderexport.export) as own:
            self.win.export()
            self.assertTrue(self.pump(lambda: self.win.export_panel is None and self.boxes))
        self.assertEqual([kind for kind, _text in self.boxes], ["information"], self.boxes)
        by = panels[0].what.text().rsplit(" · ", 1)[-1]
        self.assertEqual((mlt.called, own.called), (by == "MLT", by == OWN))       # (what it says is what it did)
        return by, self.boxes[0][1]

    def right(self, name, out):
        """Whether every frame of the file out is the picture the cuts have there: [(the frame, that one, the one there)] of the others."""
        path, inf, want, light = self.of(name)
        got = [self.nearest(y, light) for y, _c in yuv.planes(out)]
        there = [want[math.floor((round(t * S) + round(i * S / FPS)) * inf["fps"] / S + 1e-3)] for t in AT for i in range(5)]
        self.assertEqual(len(got), FRAMES)
        return [(i, a, b) for i, (a, b) in enumerate(zip(there, got)) if a != b]

    def test_cuts_alone(self):
        """Such a file: the pictures the preview shows. An MP4: MLT's, as ever, which are right."""
        for name, by in ((TS, OWN), ("MPG", OWN), ("MP4", "MLT")):
            with self.subTest(name):
                made, told = self.exported(self.cuts(name))
                self.assertEqual((made, self.right(name, self.out)), (by, []))
                self.assertIn("x264 (CPU)", told)

    def test_where_it_is_not_seen(self):
        """Such a file on a hidden or a 參考 track, before or after the frames exported, or as sound: MLT's as if it were not there."""
        mp4, ts = self.cuts("MP4"), self.cuts(TS, 1)
        proj = lambda *more: self.project(mp4, *more)
        late = [dict(c, start_us=c["start_us"] + 2 * S) for c in ts]
        for what, tracks, flag, frames, by in (("on a track over it", (mp4, ts), None, (0, FRAMES - 1), OWN), ("hidden", (mp4, ts), "hidden", (0, FRAMES - 1), "MLT"),
                                               ("reference", (mp4, ts), "reference", (0, FRAMES - 1), "MLT"), ("after it", (mp4 + late,), None, (0, FRAMES - 1), "MLT"),
                                               ("before it", (ts + [dict(c, start_us=c["start_us"] + 2 * S) for c in mp4],), None, (60, 60 + FRAMES - 1), "MLT"),
                                               ("its last frame", (ts + [dict(c, start_us=c["start_us"] + 2 * S) for c in mp4],), None, (FRAMES - 1, 70), OWN)):
            p = self.project(*tracks)
            if flag:
                p["tracks"][1][flag] = True
            with self.subTest(what):
                self.assertEqual(renderexport.needs_renderer(p, (FPS, *frames)), by == OWN)
        p = proj()
        p["tracks"].append({"id": "a", "kind": "audio", "name": "a", "clips": [dict(c, type="audio") for c in ts]})
        self.assertFalse(renderexport.needs_renderer(p, (FPS, 0, FRAMES - 1)))
        self.assertEqual(self.exported(mp4 + late)[0], "MLT")                       # (the window hands on the frames it exports)
        self.assertEqual(self.exported(ts + [dict(c, start_us=c["start_us"] + 2 * S) for c in mp4], frames=(60, 60 + FRAMES - 1))[0], "MLT")

    def test_anywhere_in_a_long_one(self):
        """Far from the beginning, in frames of the export's own rate; without a range all of the project counts."""
        p = self.project(self.cuts("MP4") + [dict(c, start_us=c["start_us"] + 25 * S) for c in self.cuts(TS, 1)])
        for frames, own in (((FPS, 0, 25 * FPS - 1), False), ((FPS, 0, 25 * FPS), True), ((60, 0, 25 * 60 - 1), False), ((60, 25 * 60, 25 * 60), True), ((10, 0, 249), False),
                            ((10, 250, 250), True), ((FPS, 26 * FPS, 27 * FPS), False), (None, True)):
            with self.subTest(frames):
                self.assertEqual(renderexport.needs_renderer(p, frames), own)
        self.assertFalse(renderexport.needs_renderer(self.project([])))

    def test_inside_compounds(self):
        """In a compound, however deep, for as long as that shows it."""
        inner = {"id": "k0", "name": "k", "width": W, "height": H, "tracks": [{"id": "x", "kind": "video", "name": "x", "clips": self.cuts("MP4") + [
            dict(c, start_us=c["start_us"] + 2 * S) for c in self.cuts(TS, 1)]}]}
        for depth in (1, 9):
            p, comp = self.project([]), inner
            for n in range(depth):
                holder = {"id": f"c{n}", "type": "compound", "name": "c", "start_us": 0, "duration_us": 3 * S, "source_start_us": 0, "compound_id": comp["id"], "compound": comp,
                          "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
                comp = {"id": f"k{n + 1}", "name": "k", "width": W, "height": H, "tracks": [{"id": f"y{n}", "kind": "video", "name": "y", "clips": [holder]}]}
            p["tracks"][0]["clips"] = [holder]
            with self.subTest(depth=depth):
                self.assertEqual([renderexport.needs_renderer(p, (FPS, *frames)) for frames in ((0, 59), (0, 60), (60, 70))], [False, True, True])
            holder["duration_us"] = 2 * S
            self.assertFalse(renderexport.needs_renderer(p, (FPS, 0, 90)))

    def test_what_counts_is_what_mlt_would_show(self):
        """The same list as the check for files that cannot be read goes by (unread.uses)."""
        clear = self.cuts(TS, 1)
        for c in clear:
            c["transform"] = dict(c["transform"], opacity=0.0)
        self.assertFalse(renderexport.needs_renderer(self.project(self.cuts("MP4"), clear)))
        half = self.cuts(TS)                             # (nothing is passed over in silence: a clip without its picture's size)
        for c in half:
            del c["media"]["width"]
        self.assertTrue(renderexport.needs_renderer(self.project(half)))

    def test_one_frame_of_it_at_another_rate(self):
        """A 24 fps project exported at 30: MLT has the cut inside the compound on frame 2, for its times are rounded as build.Builder.fr does."""
        at = lambda n: round(n * S / 24)
        mp4, ts = (dict(self.clip(n, self.files[name], 0, 1), start_us=at(a), duration_us=at(b) - at(a)) for n, (name, a, b) in enumerate((("MP4", 0, 3), (TS, 3, 23))))
        comp = {"id": "k", "name": "k", "width": W, "height": H, "tracks": [{"id": "x", "kind": "video", "name": "x", "clips": [mp4, ts]}]}
        p = self.project([])
        p["fps"], p["tracks"][0]["clips"] = 24.0, [{"id": "c", "type": "compound", "name": "c", "start_us": 0, "duration_us": at(12), "source_start_us": at(1), "compound_id": "k",
                                                    "compound": comp, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}]
        self.assertEqual([renderexport.needs_renderer(p, (30, f, f)) for f in range(4)], [False, False, True, True])

    def test_no_file_is_asked_about_again(self):
        """What kind of file each is, is known from the preview."""
        p = self.project(self.cuts(TS), self.cuts("MP4", 1))
        for name in (TS, "MP4"):
            videoreader.info(self.files[name])
        with mock.patch.object(videoreader.subprocess, "run", side_effect=AssertionError("asked again")), \
                mock.patch.object(videoreader.subprocess, "Popen", side_effect=AssertionError("asked again")):
            self.assertTrue(renderexport.needs_renderer(p, (FPS, 0, FRAMES - 1)))
            p["tracks"][0]["hidden"] = True
            self.assertFalse(renderexport.needs_renderer(p, (FPS, 0, FRAMES - 1)))

    @contextlib.contextmanager
    def silent(self, name):
        """ffprobe says nothing of that file for as long as this lasts, or until the event given is set (which it is after a while, so that an
        export that waits for it is a test that fails, not one that hangs). Yields (that event, [(file, whether the window waited for it)])."""
        real, go, asked = videoreader._probe, threading.Event(), []

        def probe(path):
            asked.append((path, threading.current_thread() is threading.main_thread()))
            if path == self.files[name]:
                go.wait()
            return real(path)
        late = threading.Timer(20, go.set)
        late.start()
        try:
            with mock.patch.object(videoreader, "_probe", probe):
                yield go, asked
        finally:
            late.cancel()
            go.set()

    def test_the_window_waits_for_no_file(self):
        """What kind of file each is, is asked on the export's thread, with its progress there to see and 取消 at hand."""
        with self.silent("MP4") as (go, asked), mock.patch.object(renderexport, "ANSWER_S", 1000):
            self.win.set_project(self.project(self.cuts("MP4")))
            self.win.export()
            self.assertFalse(go.is_set(), "export() waited for ffprobe")
            panel = self.win.export_panel
            self.assertTrue(self.pump(lambda: panel.stage.text() == "檢查檔案 1 / 1" and (self.files["MP4"], False) in asked, 15))
            self.assertNotIn("MLT", panel.what.text())                              # (not known yet)
            self.assertNotIn(OWN, panel.what.text())
            panel.cancel()
            self.assertTrue(self.pump(lambda: self.win.export_panel is None, 15))
            self.assertFalse(go.is_set(), "取消 waited for ffprobe")
            self.assertEqual([main for _path, main in asked if main], [])
        self.assertEqual((self.boxes, os.path.exists(self.out), [f for f in os.listdir(self.dir) if f.startswith(".kiasecut-render")]), ([], False, []))

    def test_a_file_that_does_not_answer(self):
        """The program's own renderer makes it: its pictures are right whatever the file is."""
        said, real = io.StringIO(), window_export.ExportProgress.set_what
        with self.silent("MP4") as (go, _asked), mock.patch.object(renderexport, "ANSWER_S", 0.1), contextlib.redirect_stderr(said), \
                mock.patch.object(window_export.ExportProgress, "set_what", lambda panel, text: (OWN in text and go.set(), real(panel, text))):       # (it answers once that is decided)
            self.assertEqual(self.exported(self.cuts("MP4"))[0], OWN)
        self.assertIn("thirty.mp4", said.getvalue())
        self.assertEqual(self.right("MP4", self.out), [])

    def test_a_file_that_did_not_answer_before(self):
        """... to the preview, say: nothing is known of it, which is not that it is no .ts. One that ffprobe cannot read is none."""
        p, path = self.project(self.cuts("MP4")), self.files["MP4"]
        for what, own in ((subprocess.TimeoutExpired("ffprobe", 30), True), (OSError("broken"), False)):
            self.forget()
            with self.subTest(what), mock.patch.object(videoreader.subprocess, "run", side_effect=what), contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertIsNone(videoreader.info(path))
                self.assertEqual((renderexport.needs_renderer(p), "thirty.mp4" in said.getvalue()), (own, own))
        self.forget()
        self.assertFalse(renderexport.needs_renderer(p))

    @contextlib.contextmanager
    def late_once(self, name, first=lambda: None, counts=lambda: True):
        """The first ffprobe that asks what kind of file it is runs into its time (after first()), any other answers. Yields [one for each]; those
        begun while not counts() are as ever."""
        real, asked = subprocess.run, []

        def run(cmd, *a, **k):
            if cmd[-1] == self.files[name] and any("alpha_mode" in str(x) for x in cmd) and counts():
                asked.append(cmd)
                if len(asked) == 1:
                    first()
                    raise subprocess.TimeoutExpired(cmd, 30)
            return real(cmd, *a, **k)
        with mock.patch.object(videoreader.subprocess, "run", run), contextlib.redirect_stderr(io.StringIO()):
            yield asked

    def test_a_file_that_answers_the_second_time(self):
        """The preview had no answer, the export gets one: every picture is there, whoever makes it, and nobody is asked."""
        for who, by in ((None, "MLT"), (lambda _p: True, OWN)):
            self.forget()
            with self.subTest(by), self.late_once("MP4") as asked, mock.patch.object(renderexport, "beyond_mlt", who or renderexport.beyond_mlt), \
                    mock.patch.object(window_export.UnreadFiles, "ask", side_effect=AssertionError("asked about")):
                self.assertIsNone(videoreader.info(self.files["MP4"]))
                self.assertEqual(self.exported(self.cuts("MP4"))[0], by)
                self.assertEqual(len(asked), 2)
            self.forget()
            self.assertEqual(self.right("MP4", self.out), [])

    def test_a_first_answer_that_runs_late(self):
        """The export gave up waiting for the first ffprobe, which runs into its time only after that: nothing is empty from then on."""
        decided, real, path = threading.Event(), window_export.ExportProgress.set_what, self.files["MP4"]
        self.addCleanup(decided.set)
        looking, over, searched, export = threading.Event(), threading.Event(), renderexport.searched, renderexport.export

        def look(*args):
            end = time.monotonic() + 20                  # (nothing is known from the preview, nor asked by it)
            while videoreader._asking and time.monotonic() < end:
                time.sleep(0.005)
            videoreader._info.clear()
            looking.set()
            return searched(*args)

        def first():
            decided.wait(20)
            end = time.monotonic() + 1                   # (where a second one is asked meanwhile: until it has answered)
            while time.monotonic() < end and not videoreader.known_info(path):
                time.sleep(0.001)
            over.set()

        def draw(*args):
            """Not before what comes late has come."""
            over.wait(20)
            end = time.monotonic() + 0.5
            while time.monotonic() < end and videoreader.known_info(path):
                time.sleep(0.005)
            return export(*args)
        with self.late_once("MP4", first, looking.is_set) as asked, mock.patch.object(renderexport, "ANSWER_S", 0.1), mock.patch.object(renderexport, "searched", look), \
                mock.patch.object(renderexport, "export", draw), \
                mock.patch.object(window_export.ExportProgress, "set_what", lambda panel, text: (OWN in text and decided.set(), real(panel, text))), \
                mock.patch.object(window_export.UnreadFiles, "ask", side_effect=AssertionError("asked about")):
            self.assertEqual(self.exported(self.cuts("MP4"))[0], OWN)
            self.assertEqual(len(asked), 2)
        self.forget()
        self.assertEqual(self.right("MP4", self.out), [])

    def test_a_broken_file_is_asked_about_once(self):
        self.files["broken"] = os.path.join(self.dir, "broken.ts")
        self.addCleanup(self.files.pop, "broken")
        with open(self.files["broken"], "wb") as fh:
            fh.write(b"no film " * 500)
        for name, by in (("MP4", "MLT"), (TS, OWN)):
            asked = []
            with self.subTest(name), mock.patch.object(window_export.UnreadFiles, "ask", lambda _asks, found: asked.append({u.path for u in found}) or True):
                self.assertEqual(self.exported(self.cuts(name), self.cuts("broken", 1))[0], by)
                self.assertEqual((asked, self.right(name, self.out)), ([{self.files["broken"]}], []))

    def test_the_clips_are_gone_through_once(self):
        real, times = unread.uses, []
        with mock.patch.object(unread, "uses", lambda *a, **k: times.append(a) or real(*a, **k)):
            self.exported(self.cuts("MP4"))
        self.assertEqual(len(times), 1)

    def test_from_the_command_line(self):
        """It has always been made by the program's own renderer there, whatever the files are."""
        proj, file, out = self.project(self.cuts(TS)), os.path.join(self.dir, "cuts.kcp"), os.path.join(self.dir, "line.mp4")
        project.save(proj, file)
        with mock.patch.object(EngineClient, "export", side_effect=AssertionError("MLT")):
            self.assertEqual(cli.main(["render", file, "--out", out, "--crf", "12"]), 0)
        self.assertEqual(self.right(TS, out), [])


if __name__ == "__main__":
    unittest.main()
