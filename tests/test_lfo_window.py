"""The LFO dialog as the window opens it: what is set shows in the preview's project at once, is let go when it is given up, and
is one undo step when it is kept."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, lfo, library, project, rack, workspace  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def wait(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class LfoWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kiasecut.ui.main_window import MainWindow
        cls.tmp = library.norm(tempfile.mkdtemp(prefix="lfowin-"))
        cls.file = cls.tmp + "/one/one.kiasecut.json"
        os.makedirs(cls.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, cls.file)
        params = assets.make(assets.get("solid.2"), "#808080", "#000000", 640, 360)
        path = assets.store(workspace.media_dir(cls.tmp + "/one"), params)
        library.place_item(p, assets.item(params, path), None, 0)["asset"] = params
        edit.add_rack_param(p, "a", 5)
        workspace.save(p, cls.file, backup=False)
        cls.win = w = MainWindow()
        w.resize(1200, 800)
        w.show()
        assert w.open_path(cls.file)
        wait()
        cls.cid = w.proj["tracks"][0]["clips"][0]["id"]

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close_project()
        cls.win.close()
        shutil.rmtree(cls.tmp, True)

    def drive(self, ask, steps):
        """Run ask() - which opens the LFO dialog and waits for it - with steps(dialog) done in the dialog."""
        from kiasecut.ui import lfodialog
        failed = []

        def go():
            d = next((x for x in APP.topLevelWidgets() if isinstance(x, lfodialog.LfoDialog) and x.isVisible()), None)
            if d is None:
                QTimer.singleShot(20, go)
                return
            try:
                steps(d)
            except BaseException as exc:
                failed.append(exc)
                d.reject()
        QTimer.singleShot(0, go)
        ask()
        if failed:
            raise failed[0]

    def clip(self, view=None):
        return edit.find(view or self.win.container(), self.cid)[1]

    def test_a_clip_number_shows_while_it_is_set_and_goes_when_given_up(self):
        w, before = self.win, project.dumps(self.win.proj, sort_keys=True)
        steps_before = w.history.version

        def steps(d):
            d.amp.setValue(42)
            wait(0.1)
            seen = self.clip(w.snapshot(shared=True, known=True))["expr"]["transform.x"]
            self.assertEqual(seen["amp"], 42)
            self.assertNotIn("expr", self.clip())                              # (not an edit yet)
            self.assertAlmostEqual(d.preview.end, self.clip()["duration_us"] / S)
            self.assertEqual(d.preview.now, 0.0)
            d.reject()
        self.drive(lambda: w.ask_prop_lfo([self.cid], "transform.x"), steps)
        self.assertEqual(project.dumps(w.proj, sort_keys=True), before)
        self.assertEqual(w.history.version, steps_before)
        self.assertFalse(w.sync.holds.values)
        self.assertNotIn("expr", self.clip(w.snapshot(shared=True)))

    def test_kept_it_is_one_undo_step(self):
        w = self.win

        def steps(d):
            for v in (3, 4, 5):
                d.amp.setValue(v)
                wait(0.05)
            d.accept()
        self.drive(lambda: w.ask_prop_lfo([self.cid], "transform.x"), steps)
        self.assertEqual(self.clip()["expr"]["transform.x"]["amp"], 5)
        self.assertFalse(w.sync.holds.values)
        w.do_undo()
        self.assertNotIn("expr", self.clip())

    def test_a_global_parameter_too(self):
        w = self.win
        rid = rack.by_name(w.proj, "a")["id"]

        def steps(d):
            d.amp.setValue(2)
            d.phase.setValue(90)
            wait(0.1)
            self.assertAlmostEqual(rack.values(w.snapshot(shared=True, known=True), 0)["a"], 7.0)
            self.assertAlmostEqual(rack.values(w.proj, 0)["a"], 5.0)
            d.reject()
        self.drive(lambda: w.on_rack_action(rid, "lfo", None), steps)
        self.assertFalse(lfo.is_lfo(rack.by_name(w.proj, "a").get("lfo")))
        self.assertAlmostEqual(rack.values(w.snapshot(shared=True), 0)["a"], 5.0)

    def test_copy_and_paste(self):
        w, rid = self.win, rack.by_name(self.win.proj, "a")["id"]
        w.apply("LFO", edit.set_prop_expr, self.cid, "transform.x", lfo.make("saw", rate=3, amp=20, offset=7))
        w.copy_prop_lfo(self.cid, "transform.x")
        w.paste_prop_lfo([self.cid], "transform.rotation")
        got, c = self.clip()["expr"]["transform.rotation"], self.clip()
        self.assertEqual((got["wave"], got["rate"], got["offset"]), ("saw", 3.0, 0.0))        # (about the rotation it has)
        spans = [w.field_range(c, "transform." + k) for k in ("rotation", "x")]
        self.assertAlmostEqual(got["amp"], 20 * (spans[0][1] - spans[0][0]) / (spans[1][1] - spans[1][0]))
        w.on_rack_action(rid, "lfo_paste", None)
        self.assertEqual((rack.by_name(w.proj, "a")["lfo"]["amp"], rack.by_name(w.proj, "a")["lfo"]["offset"]), (20.0, 5.0))
        for _ in range(3):
            w.do_undo()
        self.assertNotIn("expr", self.clip())


if __name__ == "__main__":
    unittest.main()
