"""仍然匯出: the export window's question about files that cannot be read (unread_dialog.py). Real exports, through MLT and through KiaseCut's
renderer, with a picture in the project that is broken: what is asked, that 取消 is what Enter, Esc and closing it mean, and what the film has
when it goes on."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import test_upright as files  # noqa: E402
from kiasecut import build, edit, gpu, project, renderexport, unread, upright  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.ui import unread_dialog, window_export  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from test_mlt_fit import mlt_works  # noqa: E402
from test_mlt_unread import clip, project_of, track  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = files.S


class Window(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.good, self.bad, self.unseen = files.photo(self.tmp, 1, ".png"), f"{self.tmp}/bad.png", f"{self.tmp}/unseen.png"
        with open(self.good, "rb") as fh:
            head = fh.read(40)
        for path in (self.bad, self.unseen):
            with open(path, "wb") as fh:
                fh.write(head)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.cache_dir = lambda: os.path.join(self.tmp, "cache")
        win.show()
        self.told, self.asked, self.timer = [], [], None
        for name in ("information", "warning", "critical"):
            self.patch(QMessageBox, name, lambda *a, name=name: self.told.append((name, a[1], a[2])))
        self.patch(gpu, "mlt_video_opts", lambda *a: None)
        self.out = f"{self.tmp}/film.mp4"

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def export(self, project, answer, own=False):
        """The export of all of project; answer(box): what is done with the question. own: one that KiaseCut's renderer draws."""
        self.assertEqual(renderexport.needs_renderer(project), own)
        self.win.set_project(project)
        test, real = self, window_export.ExportDialog.exec

        def run(dlg):
            dlg.path.setText(test.out)
            QTimer.singleShot(0, dlg.accept)
            return real(dlg)
        self.patch(window_export.ExportDialog, "exec", run)

        self.answering(answer)
        self.win.export()
        end = time.monotonic() + 40
        while self.win.export_panel is not None and time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.005)
        APP.processEvents()
        self.assertIsNone(self.win.export_panel)

    def answering(self, answer):
        test = self

        def look():
            box = APP.activeModalWidget()
            if isinstance(box, QMessageBox) and box.isVisible() and not test.asked:
                test.asked.append((box.windowTitle(), box.text(), box.defaultButton().text(), [b.text() for b in box.buttons()]))
                answer(box)
        if self.timer is not None:
            self.timer.stop()                            # (the answer before)
        timer = self.timer = QTimer()
        timer.timeout.connect(look)
        timer.start(50)
        self.addCleanup(timer.stop)

    def broken(self):
        """0 - 1 s the good picture, 1 - 2 s the broken one; one more broken on a hidden track."""
        return project_of(track("主要", clip("a", self.good), clip("b", self.bad, start=S)), track("藏起來", clip("c", self.unseen), hidden=True))

    def film(self):
        """The 20 frames of the film exported."""
        raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", self.out, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60).stdout
        return np.frombuffer(raw, np.uint8).reshape(20, files.UP[1], files.UP[0], 3)


@unittest.skipUnless(find_ffmpeg() and mlt_works(), "no ffmpeg or MLT")
class Question(Window):
    def test_going_on(self):
        self.export(self.broken(), lambda box: next(b for b in box.buttons() if b.text() == "仍然匯出").click())
        (title, text, default, buttons), = self.asked
        self.assertEqual((title, default, sorted(buttons)), ("有檔案讀不到", "取消", sorted(["取消", "仍然匯出"])))
        self.assertIn(f"{self.bad}\n    軌道「主要」 00:01.00 – 00:02.00", text)
        self.assertNotIn("unseen", text)
        (kind, title, text), = self.told
        self.assertEqual((kind, title), ("information", "匯出完成"))
        self.assertIn(f"這幾段是空的，因為檔案讀不到：\n{self.bad}\n    軌道「主要」 00:01.00 – 00:02.00", text)
        got = self.film()
        self.assertEqual([files.look(f) for f in got[:10]], [files.LOOK] * 10)
        self.assertLess(int(got[10:].max()), 20, "black, not white and not the picture before")

    def test_a_picture_made_smaller_is_told(self):
        self.patch(build, "FFMPEG_MOST", 1000)
        self.patch(build, "BIG_PX", 144)
        self.export(project_of(track("主要", clip("a", self.good))), lambda box: None)
        self.assertEqual(self.asked, [])
        (kind, title, text), = self.told
        self.assertEqual((kind, title), ("information", "匯出完成"))
        w, h = files.UP
        k = (144 / (w * h)) ** 0.5
        self.assertIn(f"這些圖片太大，縮小後才匯出：\n{self.good}\n    {w}×{h} → {round(w * k)}×{round(h * k)}", text)

    def test_cancel_is_what_everything_else_means(self):
        with open(self.out, "wb") as fh:
            fh.write(b"the film before")
        self.patch(QMessageBox, "question", lambda *a: QMessageBox.Yes)          # (覆寫嗎)
        for name, answer in (("enter", lambda box: QTest.keyClick(box, Qt.Key_Return)), ("esc", lambda box: QTest.keyClick(box, Qt.Key_Escape)),
                             ("closed", lambda box: box.close())):
            with self.subTest(name):
                self.asked.clear()
                self.export(self.broken(), answer)
                self.assertEqual(len(self.asked), 1)
                self.assertEqual(self.told, [])
                with open(self.out, "rb") as fh:
                    self.assertEqual(fh.read(), b"the film before")
                self.assertEqual([f for f in os.listdir(self.tmp) if f.startswith(".kiasecut-render")], [])

    def test_stopped_while_it_asks(self):
        """(low memory stops an export by itself: the question goes too)"""
        self.export(self.broken(), lambda box: self.win.export_panel.cancel())
        self.assertEqual((len(self.asked), os.path.exists(self.out)), (1, False))
        self.assertIsNone(APP.activeModalWidget())

    def test_nothing_is_asked_about_what_is_not_drawn(self):
        self.export(project_of(track("主要", clip("a", self.good)), track("藏起來", clip("c", self.unseen), hidden=True)), lambda box: box.close())
        self.assertEqual(self.asked, [])
        self.assertEqual([t[:2] for t in self.told], [("information", "匯出完成")])
        self.assertNotIn("讀不到", self.told[0][2])


GO_ON = lambda box: next(b for b in box.buttons() if b.text() == "仍然匯出").click()
MASK = {"kind": "image", "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0, "img_w": files.UP[0], "img_h": files.UP[1]}


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class OwnRenderer(Window):
    """The same through KiaseCut's renderer (a blend mode is enough for it), which drew magenta and said the export was done."""

    def broken(self, **more):
        p = super().broken()
        p["tracks"][0]["clips"][0].update({"blend": "screen"}, **more)
        return p

    def test_going_on(self):
        self.export(self.broken(), GO_ON, own=True)
        (title, text, default, buttons), = self.asked
        self.assertEqual((title, default, sorted(buttons)), ("有檔案讀不到", "取消", sorted(["取消", "仍然匯出"])))
        self.assertIn(f"下面這幾段會是空的：\n\n{self.bad}\n    軌道「主要」 00:01.00 – 00:02.00", text)
        self.assertNotIn("unseen", text)
        (kind, title, text), = self.told
        self.assertEqual((kind, title), ("information", "匯出完成"))
        self.assertIn(f"這幾段是空的，因為檔案讀不到：\n{self.bad}\n    軌道「主要」 00:01.00 – 00:02.00", text)
        self.assertEqual(text.count("bad.png"), 1)
        got = self.film()
        self.assertEqual([files.look(f) for f in got[:10]], [files.LOOK] * 10)
        self.assertLess(int(got[10:].max()), 20, "black, not magenta")

    def test_cancel(self):
        with open(self.out, "wb") as fh:
            fh.write(b"the film before")
        self.patch(QMessageBox, "question", lambda *a: QMessageBox.Yes)
        self.export(self.broken(), lambda box: QTest.keyClick(box, Qt.Key_Return), own=True)
        self.assertEqual((len(self.asked), self.told), (1, []))
        with open(self.out, "rb") as fh:
            self.assertEqual(fh.read(), b"the film before")
        self.assertEqual([f for f in os.listdir(self.tmp) if f.startswith(".kiasecut-render")], [])

    def test_a_mask_s_picture(self):
        """Its clip is empty, and the one under it is not; it is not asked about twice nor told twice."""
        p = project_of(track("主要", dict(clip("a", self.good, length=2 * S), mask=dict(MASK, image=self.bad))), track("下", dict(clip("u", self.good, length=S), blend="screen")))
        p["tracks"].reverse()
        self.export(p, GO_ON, own=True)
        (_title, text, default, _buttons), = self.asked
        self.assertEqual(default, "取消")
        self.assertIn(f"會是空的：\n\n{self.bad}\n    軌道「主要」 00:00.00 – 00:02.00（遮罩）", text)
        (kind, _title, text), = self.told
        self.assertEqual((kind, text.count("bad.png")), ("information", 1))
        self.assertIn("這幾段是空的，因為檔案讀不到：", text)
        got = self.film()
        self.assertEqual([files.look(f) for f in got[:10]], [files.LOOK] * 10)
        self.assertLess(int(got[10:].max()), 20)

    def test_both_kinds_in_one_question(self):
        """What is empty, and an adjustment clip that does nothing."""
        p = self.broken()
        p["tracks"].append(track("調整", {"id": "f", "type": "filter", "name": "f", "start_us": 0, "duration_us": S, "transform": {}, "effects": [
            {"id": "l", "filter": "builtin:lut", "params": {"file": self.unseen}}]}))
        self.export(p, GO_ON, own=True)
        (_title, text, _default, _buttons), = self.asked
        self.assertIn("有 2 個讀不到", text)
        self.assertLess(text.index("bad.png"), text.index("調整效果不會作用，混響會沒有聲音"))
        self.assertLess(text.index("調整效果不會作用"), text.index("unseen.png"))

    def still(self, project, answer, start, **options):
        """A picture exported from the window by start(), its dialog answered with options."""
        self.win.set_project(project)
        spec = {"format": ".png", "scale": 1.0, "outlines": True}
        out = options.get("out", f"{self.tmp}/still.png")
        self.patch(window_export.closedwindows, "answer", lambda *a: ("圖片", out, files.UP, True, None, 92, spec))
        self.answering(answer)
        before = list(self.win.tasks)
        start()
        ours = [t for t in self.win.tasks if t not in before]                # (the window has others, which begin when they like: 整理素材庫)
        going = lambda: any(t in self.win.tasks for t in ours) or APP.activeModalWidget()
        end = time.monotonic() + 30
        while going() and time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.005)
        APP.processEvents()
        self.assertFalse(going())
        return out

    def test_a_still(self):
        """匯出目前畫面: asked as well, about what is on that frame alone."""
        p = self.broken()
        p["tracks"].append(track("上", dict(clip("m", self.good, length=S), mask=dict(MASK, image=self.unseen))))
        out = f"{self.tmp}/still.png"
        self.still(p, lambda box: QTest.keyClick(box, Qt.Key_Return), self.win.export_still)
        (title, text, default, _buttons), = self.asked
        self.assertEqual((title, default, os.path.exists(out), self.told), ("有檔案讀不到", "取消", False, []))
        self.assertIn(f"會是空的：\n\n{self.unseen}\n    軌道「上」（遮罩）", text)
        self.assertNotIn("bad.png", text)                                # (it comes a second later)
        self.asked.clear()
        self.still(p, GO_ON, self.win.export_still)
        self.assertEqual(files.look(np.asarray(Image.open(out).convert("RGB"))), files.LOOK)
        (kind, _title, text), = self.told
        self.assertEqual((kind, text.count("unseen.png")), ("information", 1))
        self.assertNotIn("畫不出來", text)

    def component(self, path):
        """A project of one component clip that has picture path put into it."""
        p = project_of(track("主要", clip("a", self.good, length=2 * S)))
        inst = edit.make_compound(p, p, ["a"], 0, component=True)
        pid = edit.add_param(p, inst["compound_id"], "image", "圖", [("a", "source")])["id"]
        next(c for t in p["tracks"] for c in t["clips"] if c["id"] == inst["id"])["params"] = {pid: path}
        return p

    def test_a_component_s_picture_that_is_gone(self):
        """Asked about before a film (素材找不到, which names it) and before a still; the clip is empty then."""
        gone = f"{self.tmp}/gone.png"
        press = lambda box: next(b for b in box.buttons() if b.text() in ("照樣匯出", "仍然匯出")).click()
        self.export(self.component(gone), press, own=True)
        (title, text, _default, _buttons), = self.asked
        self.assertEqual(title, "素材找不到")
        self.assertIn(gone, text)
        self.assertIn("元件用的會讓片段變成空的", text)
        self.assertLess(int(self.film()[5].max()), 20)
        self.asked.clear()
        self.told.clear()
        out = self.still(self.component(gone), press, self.win.export_still)
        (title, text, _default, _buttons), = self.asked
        self.assertEqual(title, "有檔案讀不到")
        self.assertIn(gone, text)
        self.assertEqual(Image.open(out).convert("RGBA").getpixel((5, 5))[3], 0)

    def test_a_still_with_nothing_wrong_on_it(self):
        out = self.still(self.broken(), GO_ON, self.win.export_still)
        self.assertEqual((self.asked, self.told, os.path.exists(out)), ([], [], True))

    def test_many_stills_are_asked_about_once(self):
        p = project.new(*files.UP, 10)
        comp = lambda name, path: {"name": name, "static": True, "width": files.UP[0], "height": files.UP[1], "duration_us": S // 10,
                                   "tracks": [track("圖層", clip(name, path, length=S // 10))]}
        items = [("甲", comp("甲", self.bad), None), ("乙", comp("乙", self.good), None), ("丙", comp("丙", self.unseen), None)]
        out = f"{self.tmp}/stills"
        self.still(p, lambda box: QTest.keyClick(box, Qt.Key_Escape), lambda: self.win.export_stills(items), out=out)
        self.assertEqual((len(self.asked), os.path.exists(out), self.told), (1, False, []))
        self.assertIn("甲 ▸ 圖層", self.asked[0][1])
        self.assertIn("丙 ▸ 圖層", self.asked[0][1])
        self.asked.clear()
        self.still(p, GO_ON, lambda: self.win.export_stills(items), out=out)
        self.assertEqual((len(self.asked), sorted(os.listdir(out))), (1, sorted(["甲.png", "乙.png", "丙.png"])))
        at = lambda name: Image.open(f"{out}/{name}.png").convert("RGBA").getpixel((5, 5))[3]
        self.assertEqual([at(x) for x in "甲乙丙"], [0, 255, 0])
        self.assertEqual(len(self.told), 1)

    def test_a_file_that_breaks_after_it_was_looked_at(self):
        """Nobody could ask: it is told when the export is done."""
        good, real = self.good, unread_dialog.UnreadFiles.look

        def look(asks, *a):
            real(asks, *a)
            with open(self.bad, "rb") as src, open(good, "wb") as fh:
                fh.write(src.read())
        self.patch(unread_dialog.UnreadFiles, "look", look)
        self.export(project_of(track("主要", dict(clip("a", good, length=2 * S), blend="screen"))), lambda box: box.close(), own=True)
        self.assertEqual(self.asked, [])
        (kind, _title, text), = self.told
        self.assertEqual(kind, "information")
        self.assertIn("讀不到畫面：" + os.path.basename(good), text)

    def test_the_files_are_looked_at_before_the_sound_is(self):
        """(a sound that something follows and that cannot be read stopped the export, and nobody was asked)"""
        done, real = [], unread_dialog.UnreadFiles.look
        self.patch(window_export.soundmeter, "wanted", lambda p: True)
        self.patch(window_export.soundmeter, "require", lambda *a, **k: done.append("measured"))
        self.patch(unread_dialog.UnreadFiles, "look", lambda asks, *a: done.append("looked") or real(asks, *a))
        self.export(self.broken(), GO_ON, own=True)
        self.assertEqual(done[:3], ["looked", "looked", "measured"])          # (once more without the broken one)
        self.assertEqual(self.told[0][:2], ("information", "匯出完成"))

    def test_nothing_is_asked_when_all_is_well(self):
        p = self.broken()
        p["tracks"][0]["clips"].pop()
        looked, real = [], unread._readable
        self.patch(unread, "_readable", lambda *a: looked.append(a) or real(*a))
        self.patch(upright, "_read", {})
        p["tracks"][0]["clips"].append(clip("again", self.good, start=S))
        self.export(p, lambda box: box.close(), own=True)
        self.assertEqual((self.asked, looked), ([], [(self.good, "image")]))
        (kind, _title, text), = self.told
        self.assertEqual(kind, "information")
        self.assertNotIn("讀不到", text)


if __name__ == "__main__":
    unittest.main()
