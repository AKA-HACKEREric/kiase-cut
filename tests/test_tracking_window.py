"""動態追蹤 and 示波器 in the main window: the 追蹤 panel on a video clip, its points on the preview (dragged with the mouse),
tracking to the clip's end as one undo step, applying it to another clip, and the scopes reading the preview."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, curves, library, project, tracking, workspace  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from tests.test_tracking import FPS, FRAMES, H, W, make_video, path_of  # noqa: E402

APP = QApplication.instance() or QApplication([])


def wait(s=0.3, until=None):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.01)
    return until() if until else True


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class TrackingWindow(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="tracking-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one/media")
        video = make_video(self.tmp + "/one/media")
        p = project.new(W, H, FPS)
        workspace.ensure_info(p, self.file)
        (it,) = library.add_files(p, [video])
        v = library.place_item(p, it, None, 0)
        params = assets.make(assets.get("solid.2"), "#ff0000", "#000000", 40, 40)
        path = assets.store(workspace.media_dir(self.tmp + "/one"), params)
        g = library.place_item(p, assets.item(params, path), None, 0)
        g["asset"] = params
        workspace.save(p, self.file, backup=False)
        self.vid, self.gid = v["id"], g["id"]
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1400, 900)
        w.show()
        self.assertTrue(w.open_path(self.file))
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def clip(self, cid):
        from kiasecut import edit
        return edit.find(self.win.container(), cid)[1]

    def select(self, cid):
        self.win.timeline.select(self.clip(cid))
        wait(0.2)

    def screen_of(self, u, v):
        """Where (u, v) of the video (filling the canvas) is on the preview widget."""
        pv = self.win.preview
        r = pv._rect()
        return QPoint(round(r.x() + u * r.width()), round(r.y() + v * r.height()))

    def test_track_and_apply(self):
        w = self.win
        w.on_clip_action("track_motion", self.vid)
        self.select(self.vid)
        w.seek(0)
        wait(0.3)
        tv = w.preview.track_view
        self.assertIsNotNone(tv)
        self.assertEqual(tv["points"], [[0.5, 0.5]])
        # the point dragged with the mouse onto the moving patch at frame 0
        x0, y0 = path_of(0)
        a, b = self.screen_of(0.5, 0.5), self.screen_of(x0 / W, y0 / H)
        QTest.mousePress(w.preview, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(w.preview, b)
        QTest.mouseRelease(w.preview, Qt.LeftButton, Qt.NoModifier, b)
        wait(0.2)
        moved = self.clip(self.vid)["track"]["points"][0]
        self.assertAlmostEqual(moved[0] * W, x0, delta=W / w.preview._rect().width() * 1.5)
        self.assertAlmostEqual(moved[1] * H, y0, delta=H / w.preview._rect().height() * 1.5)
        tracking.put_points(self.clip(self.vid)["track"], 0, [[x0 / W, y0 / H]])     # (exactly on it: the drag lands within a screen px)
        steps = len(w.history.undo_stack) if hasattr(w.history, "undo_stack") else None
        w.track_control.start(1, False)
        self.assertTrue(wait(60, lambda: w.track_control.task is None))
        tk = self.clip(self.vid)["track"]
        self.assertEqual(len(tk["samples"]), FRAMES)
        u, v, _s = tk["samples"][-1][1][0]
        xe, ye = path_of(FRAMES - 1)
        self.assertAlmostEqual(u * W, xe, delta=1.0)
        self.assertAlmostEqual(v * H, ye, delta=1.0)
        if steps is not None:
            self.assertEqual(len(w.history.undo_stack), steps + 1)
        # applied to the solid: its 位置 follows the patch
        w.seek(0)
        wait(0.2)
        w.track_control.apply(self.gid, "position")
        tf = self.clip(self.gid)["transform"]
        self.assertTrue(curves.is_animated(tf["x"]))
        end = tk["samples"][-1][0]
        x_at = curves.value(tf["x"], end) - curves.value(tf["x"], 0)
        self.assertAlmostEqual(x_at * W / 2, xe - x0, delta=1.0)
        # as global parameters: the offset follows the patch, in canvas px (y up)
        w.track_control.make_rack()
        from kiasecut import rack
        names = [p["name"] for p in rack.params(w.proj)]
        self.assertEqual(names, ["track1_offset", "track1_pos"])
        off = rack.values(w.proj, end).typed["track1_offset"][1]
        self.assertAlmostEqual(off[0], xe - x0, delta=1.0)
        self.assertAlmostEqual(off[1], -(ye - y0), delta=1.0)
        w.show_rack() if hasattr(w, "show_rack") else None
        wait(0.2)
        row = w.rack_panel.rows[rack.by_name(w.proj, "track1_offset")["id"]]
        self.assertFalse(row.follow.isHidden())
        self.assertFalse(row.editor.isEnabled())
        rid = rack.by_name(w.proj, "track1_offset")["id"]
        w.seek(round(end / 1_000_000 * FPS))
        wait(0.2)
        w.on_rack_action(rid, "track_ref", None)
        self.assertAlmostEqual(rack.values(w.proj, end).typed["track1_offset"][1][0], 0.0, delta=0.01)
        w.on_rack_action(rid, "track_off", None)
        self.assertNotIn("track", rack.by_name(w.proj, "track1_offset"))

    def test_right_click_shows_the_points_whatever_was_selected_and_wherever_the_playhead_was(self):
        w = self.win
        c = self.clip(self.vid)
        c["start_us"] = 2_000_000                       # (the video later on its track: the playhead at 0 is not on it)
        w.rebuild()
        self.select(self.gid)
        w.seek(0)
        wait(0.3)
        w.on_clip_action("track_motion", self.vid)
        self.assertTrue(wait(5, lambda: w.preview.track_view is not None and w.preview.selected_box() is not None
                             and w.preview.selected_box().clip["id"] == self.vid))
        self.assertEqual(w.timeline.selected["id"], self.vid)
        self.assertFalse(w.track_panel.note.isVisible())

    def test_not_a_video(self):
        w = self.win
        w.panels.show("track")
        self.select(self.gid)
        wait(0.2)
        self.assertIsNone(w.preview.track_view)
        self.assertTrue(w.track_panel.note.isVisible())

    def test_scopes_follow_the_preview(self):
        w = self.win
        w.panels.show("scopes")
        w.seek(3)
        self.assertTrue(wait(5, lambda: w.scopes.view.data is not None))


if __name__ == "__main__":
    unittest.main()
