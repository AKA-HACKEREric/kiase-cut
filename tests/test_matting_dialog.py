"""AI 去背… dialog: a picture is cut (stand-in networks), the clicks add and take away things, the sliders trace again, 套用 hands
paths back; a video clip is cut a frame at a time and comes back as keyframes. The real networks are not needed here."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import build, curves, edit, matting  # noqa: E402
from kiasecut.ui import matting_dialog, touch  # noqa: E402
from test_edit import S, clip, proj  # noqa: E402

app = QApplication.instance() or QApplication([])
W, H = 320, 180


def red_boxes(rgb):
    """What the stand-in network calls the subject: the red pixels."""
    return ((rgb[..., 0] > 180) & (rgb[..., 1] < 90)).astype(np.float32)


class FakeEngine:
    def __init__(self):
        self.segments, self.embeds, self.refines = 0, 0, []

    def segment(self, rgb):
        self.segments += 1
        return red_boxes(rgb)

    def embed(self, rgb):
        self.embeds += 1
        return rgb

    def refine(self, emb, points, labels):
        """The "thing" under a click: the blue block if the click is on it, else the whole picture."""
        self.refines.append((points, labels))
        x, y = (int(v) for v in points[0])
        blue = (emb[..., 2] > 180) & (emb[..., 0] < 90)
        return blue.astype(np.float32) if blue[y, x] else np.ones(blue.shape, np.float32)


class Dialog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = FakeEngine()
        self.patches = [(matting, name, getattr(matting, name)) for name in ("engine", "has_model", "available", "release")]
        matting.engine, matting.has_model, matting.available = lambda: self.fake, lambda key: True, lambda: True
        matting.release = lambda: None
        self.addCleanup(lambda: [setattr(m, n, v) for m, n, v in self.patches])
        im = Image.new("RGB", (W, H), (110, 110, 110))
        d = ImageDraw.Draw(im)
        d.rectangle((40, 40, 140, 140), fill=(220, 30, 30))
        d.rectangle((200, 50, 280, 120), fill=(30, 30, 220))
        self.path = os.path.join(self.tmp.name, "a.png")
        im.save(self.path)

    def clip(self):
        return clip("c1", 0, 2 * S, media={"path": self.path, "width": W, "height": H})

    def wait(self, cond, ms=15000):
        end = time.monotonic() + ms / 1000
        while not cond() and time.monotonic() < end:
            app.processEvents()                          # (not QTest.qWait: it holds the GIL, and the thread under test crawls)
            time.sleep(0.01)
        self.assertTrue(cond(), "timed out")

    def dialog(self, c=None, t=0):
        dlg = matting_dialog.MattingDialog(c or self.clip(), t, 30.0)
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        self.wait(lambda: dlg.base is not None)
        self.wait(lambda: not dlg.running())
        return dlg

    def test_cut_clicks_and_apply(self):
        dlg = self.dialog()
        self.assertEqual(len(dlg.paths), 1)
        self.assertTrue(dlg.go.isEnabled())
        self.assertEqual(self.fake.segments, 1)
        area = lambda: sum(abs(matting.signed_area(p)) for p in dlg.loops)
        before = area()
        dlg.on_click(240, 85, True)                      # (keep the blue block)
        self.wait(lambda: len(dlg.edits) == 1 and not dlg.running())
        self.assertEqual(len(dlg.paths), 2)
        self.assertGreater(area(), before * 1.5)
        dlg.on_click(240, 85, False)                     # (and take it away again)
        self.wait(lambda: len(dlg.edits) == 2 and not dlg.running())
        self.assertEqual(len(dlg.paths), 1)
        dlg.on_click(10, 10, True)                       # (the background: the whole picture: refused)
        self.wait(lambda: not dlg.running())
        self.assertEqual(len(dlg.edits), 2)
        self.assertEqual(self.fake.embeds, 1)            # (the picture was read once for three clicks)
        dlg.undo_click()
        dlg.undo_click()
        self.assertEqual(len(dlg.paths), 1)
        dlg.redo_click()
        self.assertEqual(len(dlg.paths), 2)
        got = []
        dlg.cutReady.connect(got.append)
        dlg.feather.setValue(2.0)
        dlg.go.click()
        self.assertEqual(got[0]["mode"], "frame")
        self.assertEqual(len(got[0]["paths"]), 2)
        self.assertAlmostEqual(got[0]["feather"], 0.02)
        p = proj()
        c = edit.find(p, "c1")[1]
        c["media"]["path"] = self.path
        edit.set_mask_cut(p, "c1", got[0]["paths"], got[0]["t_us"], got[0]["feather"])
        self.assertEqual(c["mask"]["kind"], "path")

    def area(self, dlg):
        return sum(abs(matting.signed_area(p)) for p in dlg.loops)

    def test_brush_paints_and_takes_away(self):
        dlg = self.dialog()
        before = self.area(dlg)
        dlg.tool.setCurrentIndex(dlg.tool.findData("brush"))
        self.assertTrue(dlg.form.isRowVisible(dlg.brush.row) or not dlg.isVisible())
        self.assertEqual(dlg.view.tool, "brush")
        dlg.on_stroke([(215, 60), (215, 110)], 12.0, True)                   # (paint a bar on the grey: kept)
        self.assertEqual(len(dlg.edits), 1)
        self.assertEqual(len(dlg.paths), 2)
        self.assertGreater(self.area(dlg), before)
        dlg.on_stroke([(30, 90), (150, 90)], 20.0, False)                    # (rub a stripe out of the red box: it splits in two)
        self.assertEqual(len(dlg.edits), 2)
        self.assertEqual(len(dlg.paths), 3)
        dlg.undo_click()
        dlg.undo_click()
        self.assertEqual(len(dlg.paths), 1)
        self.assertAlmostEqual(self.area(dlg), before, delta=1)

    def test_a_mark_finds_the_thing_and_covers_what_it_goes_over(self):
        dlg = self.dialog()
        dlg.tool.setCurrentIndex(dlg.tool.findData("mark"))
        dlg.on_stroke([(210, 60), (240, 85), (270, 110)], 4.0, True)         # (a line over the blue block)
        self.wait(lambda: len(dlg.edits) == 1 and not dlg.running())
        points, labels = self.fake.refines[-1]
        self.assertGreater(len(points), 2)                                   # (the AI is told of several points of the line)
        self.assertEqual(set(labels), {1})
        self.assertEqual(len(dlg.paths), 2)
        dlg.on_stroke([(210, 60), (270, 110)], 4.0, False)                   # (and taken away again, by the same kind of line)
        self.wait(lambda: len(dlg.edits) == 2 and not dlg.running())
        self.assertEqual(len(dlg.paths), 1)

    def test_hair_is_made_for_a_soft_cut_and_goes_with_it(self):
        from PIL import ImageFilter
        soft = lambda rgb: np.asarray(Image.fromarray((red_boxes(rgb) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(5)),
                                      np.float32) / 255.0
        self.fake.segment = soft
        dlg = self.dialog()
        dlg.store.setCurrentIndex(1)
        self.wait(lambda: dlg.hair is not None, 20000)
        self.assertTrue(dlg.view.hair is not None)
        got = []
        dlg.cutReady.connect(got.append)
        dlg.go.click()
        hair = got[0]["hair"]
        self.assertEqual((hair["w"], hair["h"]), (W, H))
        p = proj()
        c = edit.find(p, "c1")[1]
        edit.set_mask_cut(p, "c1", got[0]["paths"], got[0]["t_us"], got[0]["feather"], hair)
        self.assertEqual(c["mask"]["hair"]["png"], hair["png"])
        edit.set_mask_hair(p, "c1", False)
        self.assertIs(c["mask"]["hair_on"], False)
        edit.set_mask_cut(p, "c1", got[0]["paths"], got[0]["t_us"], got[0]["feather"])      # (cut again, with none: no old fringe stays)
        self.assertNotIn("hair", c["mask"])
        self.assertNotIn("hair_on", c["mask"])

    def test_no_hair_when_it_is_off(self):
        from PIL import ImageFilter
        self.fake.segment = lambda rgb: np.asarray(Image.fromarray((red_boxes(rgb) * 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(5)), np.float32) / 255.0
        dlg = self.dialog()
        dlg.store.setCurrentIndex(0)
        got = []
        dlg.cutReady.connect(got.append)
        dlg.go.click()
        self.assertIsNone(got[0]["hair"])

    def test_sliders_trace_again(self):
        dlg = self.dialog()
        n = sum(len(s["nodes"]) for s in dlg.paths)
        dlg.threshold.setValue(90)
        dlg.grow.setValue(10)
        self.wait(lambda: not dlg.retimer.isActive())
        big = sum(abs(matting.signed_area(p)) for p in dlg.loops)
        dlg.grow.setValue(-10)
        self.wait(lambda: not dlg.retimer.isActive())
        small = sum(abs(matting.signed_area(p)) for p in dlg.loops)
        self.assertGreater(big, small)
        self.assertGreater(n, 0)

    def test_nothing_to_apply(self):
        self.fake.segment = lambda rgb: np.zeros(rgb.shape[:2], np.float32)
        dlg = self.dialog()
        self.assertEqual(dlg.paths, [])
        self.assertFalse(dlg.go.isEnabled())

    def test_a_missing_model_is_downloaded_first(self):
        have = {"birefnet": False}
        matting.has_model = lambda key: have.get(key, True)
        from kiasecut.ui import downloads
        started = []
        m = downloads.manager()
        old = m.start
        m.start = lambda key: started.append(key)
        self.addCleanup(lambda: setattr(m, "start", old))
        dlg = matting_dialog.MattingDialog(self.clip(), 0, 30.0)
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        self.wait(lambda: bool(started))
        self.assertEqual(started, ["matting:birefnet"])
        self.assertFalse(dlg.go.isEnabled())
        self.assertFalse(dlg.background.isHidden())
        have["birefnet"] = True
        m.finished.emit("matting:birefnet", downloads.DONE)
        self.wait(lambda: dlg.base is not None)
        dlg.done(0)

    @unittest.skipUnless(build.find_ffmpeg(), "no ffmpeg")
    def test_a_video(self):
        video = os.path.join(self.tmp.name, "v.mp4")
        subprocess.run([build.find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"color=c=0x6e6e6e:s={W}x{H}:r=30:d=2",
                        "-f", "lavfi", "-i", "color=c=0xdc1e1e:s=70x70:r=30:d=2", "-filter_complex", "[0][1]overlay=x='20+t*60':y=50",
                        "-pix_fmt", "yuv420p", "-y", video], check=True)
        c = clip("c1", 0, 2 * S, type="video", media={"path": video, "width": W, "height": H, "duration_us": 2 * S})
        dlg = self.dialog(c, S)
        self.assertEqual(len(dlg.paths), 1)
        dlg.scope.setCurrentIndex(1)
        dlg.interval.setValue(0.5)
        got = []
        dlg.cutReady.connect(got.append)
        dlg.go.click()
        self.wait(lambda: bool(got), 60000)
        frames = got[0]["frames"]
        self.assertEqual(got[0]["mode"], "video")
        self.assertEqual([t for t, _ in frames], [0, 500_000, S, 1_500_000, 2 * S - round(S / 30)])
        shape = lambda paths: [len(s["nodes"]) for s in paths]
        self.assertTrue(all(shape(p) == shape(frames[0][1]) for _, p in frames))
        left = [min(n[0] for n in p[0]["nodes"]) for _, p in frames]
        self.assertTrue(all(a < b for a, b in zip(left, left[1:])))                    # (the box moves right)
        self.assertAlmostEqual(left[2] * W, 20 + 60, delta=4)
        p = proj()
        edit.find(p, "c1")[1]["duration_us"] = 2 * S
        edit.set_mask_cut_keys(p, "c1", frames, 0.0)
        mid = curves.value(edit.find(p, "c1")[1]["mask"]["paths"], 750_000)
        self.assertAlmostEqual(min(n[0] for n in mid[0]["nodes"]) * W, 20 + 45, delta=5)


class CutViewZoom(unittest.TestCase):
    def view(self):
        from PySide6.QtCore import QPointF
        v = matting_dialog.CutView()
        v.resize(800, 500)
        v.set_image(np.zeros((400, 600, 3), np.uint8))
        self.got = []
        v.clicked.connect(lambda x, y, keep: self.got.append((round(x), round(y), keep)))
        return v, QPointF

    def test_wheel_zoom_keeps_the_point_under_the_pointer(self):
        v, P = self.view()
        at = P(500, 300)
        s, ox, oy = v.where()
        was = ((at.x() - ox) / s, (at.y() - oy) / s)
        v.zoom_to(4.0, at)
        s, ox, oy = v.where()
        self.assertAlmostEqual((at.x() - ox) / s, was[0], 3)
        self.assertAlmostEqual((at.y() - oy) / s, was[1], 3)
        self.assertEqual(v.zoom, 4.0)
        v.zoom_to(0.2, at)                                  # (not smaller than the fitted size)
        self.assertEqual((v.zoom, v.pan.x(), v.pan.y()), (1.0, 0.0, 0.0))
        v.zoom_to(1000, at)
        self.assertEqual(v.zoom, v.ZOOM_MAX)

    def test_a_drag_pans_and_a_click_clicks(self):
        from PySide6.QtTest import QTest
        v, P = self.view()
        v.zoom_to(4.0, P(400, 250))
        QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, P(400, 250).toPoint())
        self.assertEqual(len(self.got), 1)
        pan = v.pan
        QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, P(300, 300).toPoint())
        QTest.mouseMove(v, P(320, 310).toPoint())
        QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, P(320, 310).toPoint())
        self.assertEqual(len(self.got), 1)                  # (the drag was no click)
        self.assertAlmostEqual(v.pan.x() - pan.x(), 20)
        self.assertAlmostEqual(v.pan.y() - pan.y(), 10)
        v.fit()
        self.assertEqual((v.zoom, v.pan.x()), (1.0, 0.0))

    def test_a_stroke_tool_draws_and_the_middle_button_pans(self):
        from PySide6.QtTest import QTest
        v, P = self.view()
        v.set_tool("brush", 10.0)
        strokes = []
        v.stroked.connect(lambda pts, r, keep: strokes.append((pts, r, keep)))
        QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, P(300, 200).toPoint())
        QTest.mouseMove(v, P(340, 220).toPoint())
        QTest.mouseMove(v, P(380, 240).toPoint())
        QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, P(380, 240).toPoint())
        self.assertEqual(self.got, [])                       # (no click: a stroke)
        self.assertEqual(len(strokes), 1)
        self.assertGreaterEqual(len(strokes[0][0]), 3)
        self.assertEqual((strokes[0][1], strokes[0][2]), (10.0, True))
        QTest.mousePress(v, Qt.RightButton, Qt.NoModifier, P(300, 200).toPoint())
        QTest.mouseRelease(v, Qt.RightButton, Qt.NoModifier, P(300, 200).toPoint())
        self.assertEqual(len(strokes), 2)
        self.assertFalse(strokes[1][2])                      # (the right button takes away; a dot is a stroke too)
        v.zoom_to(4.0, P(400, 250))
        pan = v.pan
        QTest.mousePress(v, Qt.MiddleButton, Qt.NoModifier, P(300, 300).toPoint())
        QTest.mouseMove(v, P(330, 300).toPoint())
        QTest.mouseRelease(v, Qt.MiddleButton, Qt.NoModifier, P(330, 300).toPoint())
        self.assertEqual(len(strokes), 2)
        self.assertAlmostEqual(v.pan.x() - pan.x(), 30)

    def finger(self, v):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        v.show()
        self.addCleanup(v.close)
        self.dev = QTest.createTouchDevice()
        self.addCleanup(setattr, touch, "_finger", False)
        return QTest.touchEvent(v, self.dev), QPoint, QTest

    def test_a_finger_taps_to_keep_and_holds_to_take_away(self):
        v, _P = self.view()
        s, at, QTest = self.finger(v)
        s.press(0, at(400, 250), v).commit()
        s.release(0, at(400, 250), v).commit()
        QTest.qWait(30)
        self.assertEqual([k for _x, _y, k in self.got], [True])
        s.press(0, at(300, 200), v).commit()
        QTest.qWait(touch.HOLD_MS + 80)
        s.release(0, at(300, 200), v).commit()
        QTest.qWait(30)
        self.assertEqual([k for _x, _y, k in self.got], [True, False])          # (once, and no "keep" before it)
        v.take = True                                                            # (the button: what is tapped goes)
        s.press(0, at(400, 250), v).commit()
        s.release(0, at(400, 250), v).commit()
        QTest.qWait(30)
        self.assertEqual([k for _x, _y, k in self.got], [True, False, False])

    def test_two_fingers_zoom_and_move_and_paint_nothing(self):
        v, _P = self.view()
        v.set_tool("brush", 10.0)
        strokes = []
        v.stroked.connect(lambda *a: strokes.append(a))
        s, at, QTest = self.finger(v)
        s.press(0, at(300, 250), v).commit()
        QTest.qWait(touch.PRESS_MS + 40)                                         # (the first finger's stroke has begun)
        s.press(1, at(400, 250), v).commit()
        s.move(0, at(200, 250), v).move(1, at(500, 250), v).commit()
        self.assertAlmostEqual(v.zoom, 3.0, 1)
        was = v.pan.y()
        s.move(0, at(200, 280), v).move(1, at(500, 280), v).commit()
        self.assertAlmostEqual(v.pan.y() - was, 30)
        s.release(0, at(200, 280), v).release(1, at(500, 280), v).commit()
        self.assertEqual((strokes, self.got), ([], []))

    def test_it_draws_with_hair(self):
        v, _P = self.view()
        v.set_hair(np.full((400, 600), 128, np.uint8))
        for mode in ("dim", "checker", "outline"):
            v.set_mode(mode)
            self.assertFalse(v.grab().isNull())


if __name__ == "__main__":
    unittest.main()
