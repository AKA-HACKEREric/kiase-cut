"""AI 去背… in the main window: the 遮罩 tab's button opens the dialog for the selected picture; what the dialog hands back becomes the clip's
路徑 mask (one undo step) and the path is open for the pen; a video's keyframes land in the same mask."""
import os
import shutil
import sys
import tempfile
import time
import unittest

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from kiasecut import curves, library, project, workspace  # noqa: E402
from test_edit import clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def wait(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


def box(shift=0.0):
    return [{"nodes": [[0.2 + shift, 0.2, 0, 0, 0, 0], [0.6 + shift, 0.2, 0, 0, 0, 0], [0.6 + shift, 0.7, 0, 0, 0, 0],
                       [0.2 + shift, 0.7, 0, 0, 0, 0]], "closed": True}]


class AICut(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="aicut-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        png = self.tmp + "/one/pic.png"
        Image.new("RGB", (640, 360), (120, 130, 140)).save(png)
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        p["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": [
            clip("c1", 0, 2 * S, media={"path": png, "width": 640, "height": 360})]}]
        project.refresh_duration(p)
        project.link(p)
        workspace.save(p, self.file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1300, 850)
        w.show()
        self.assertTrue(w.open_path(self.file))
        wait()
        self.cid = w.proj["tracks"][0]["clips"][0]["id"]
        w.timeline.selected_id = self.cid
        w.timeline.selected_ids = {self.cid}
        w.refresh_inspector()
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def run_dialog(self, result):
        """do_ai_cut with the dialog's answer given at once instead of by a person."""
        from kiasecut.ui import matting_dialog
        seen = {}
        old_exec, old_init = matting_dialog.MattingDialog.exec, matting_dialog.MattingDialog.__init__

        def init(dlg, clip, t, fps, parent=None):
            seen["clip"], seen["t"] = clip, t
            old_init(dlg, clip, t, fps, parent)

        def run(dlg):
            dlg.cutReady.emit(result)
            return 0
        matting_dialog.MattingDialog.exec, matting_dialog.MattingDialog.__init__ = run, init
        self.addCleanup(lambda: (setattr(matting_dialog.MattingDialog, "exec", old_exec),
                                 setattr(matting_dialog.MattingDialog, "__init__", old_init)))
        self.win.do_ai_cut()
        wait()
        return seen

    def mask(self):
        return self.win.proj["tracks"][0]["clips"][0].get("mask")

    def test_the_button_is_in_the_mask_tab(self):
        buttons = [b.text() for b in self.win.mask_panel.findChildren(QPushButton)]
        self.assertTrue(any("AI" in t for t in buttons), buttons)

    def test_a_picture_becomes_a_path_mask_and_undoes(self):
        seen = self.run_dialog({"mode": "frame", "paths": box(), "t_us": 0, "feather": 0.01})
        self.assertEqual(seen["clip"]["id"], self.cid)
        m = self.mask()
        self.assertEqual((m["kind"], m["paths"], m["feather"]), ("path", box(), 0.01))
        self.assertIsNotNone(self.win.preview.pen)                     # (the nodes are open for the pen: adjusting by hand is next)
        self.win.do_undo()                                              # (undoing it with the pen still open: the pen just ends)
        wait()
        self.assertIsNone(self.mask())
        self.assertIsNone(self.win.preview.pen)

    def test_a_video_comes_back_as_keyframes(self):
        seen = self.run_dialog({"mode": "video", "frames": [(0, box()), (S // 2, box(0.1))], "feather": 0.0})
        m = self.mask()
        self.assertEqual([k[0] for k in m["paths"]["keys"]], [0, S // 2])
        self.assertAlmostEqual(curves.value(m["paths"], S // 4)[0]["nodes"][0][0], 0.25)
        self.assertEqual(seen["t"], 0)


if __name__ == "__main__":
    unittest.main()
