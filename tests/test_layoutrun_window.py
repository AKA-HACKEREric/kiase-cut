"""自動排版 in KiaseCut's window: an edit stores it, what is dragged is followed at once, and what the canvas picks is where the
layers are drawn at the playhead."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import canvasgeo, edit, project, render  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from tests.test_layoutrun import FPS, S, H, W, shape, words  # noqa: E402


def wait(s=0.15):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.005)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = w = MainWindow()
        w.resize(1500, 950)
        w.show()

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()

    def open(self, text, **var):
        p = project.new(W, H, fps=FPS)
        back, tx = shape(p, 50, 50), words(p, text)
        back["layout"] = {"absolute": True, "w": "fill", "h": "fill"}
        if var:
            tx["text"]["vars"] = [dict({"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss"})]
        g = edit.make_group(p, p, [back["id"], tx["id"]])
        g["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "at": [100.0, 200.0], "pad": [10, 20, 10, 20]}
        self.back, self.tx, self.gid = back["id"], tx["id"], g["id"]
        self.win.dirty = False
        self.win.set_project(project.link(p))
        self.win.apply("x", lambda lvl: None)
        self.win.timeline.set_selection({self.tx}, self.tx)
        wait()

    def drawn(self, view, frame=0):
        """{id: width} of the group's layers in what the renderer is given."""
        g = edit.find(view, self.gid)[1]
        t = round(frame / view["fps"] * S)
        from kiasecut import layoutrun
        with layoutrun.forcing(view.get("laying")):
            tracks = render.group_content(g, W, H, t, view["fps"])["tracks"]
        return {c["id"]: canvasgeo.Box(c, W, H, t).w for tr in tracks for c in tr["clips"]}

    def boxes(self):
        g = next(b for b in self.win.preview.visible_boxes() if b.clip["id"] == self.gid)
        return {k.clip["id"]: k for k in g.kids}

    def test_words_changed_and_a_value_dragged(self):
        self.open("one")
        a = self.boxes()
        self.assertAlmostEqual(a[self.back].w, a[self.tx].w + 40, delta=0.2)
        self.win.apply("x", lambda lvl: edit.set_param(lvl, self.tx, "text", "content", "one and more"))
        wait()
        b = self.boxes()
        self.assertGreater(b[self.back].w, a[self.back].w + 50)
        self.assertAlmostEqual(b[self.back].w, b[self.tx].w + 40, delta=0.2)
        self.win.live_params(self.tx, "text", {"size": 15.0})
        self.assertTrue(self.win.sync.holds.values)
        live, view = self.boxes(), self.win.snapshot(shared=True)
        self.assertGreater(live[self.back].w, b[self.back].w + 50)       # (the box goes with the drag, before it is an edit)
        self.assertAlmostEqual(live[self.back].w, live[self.tx].w + 40, delta=0.2)
        self.assertAlmostEqual(self.drawn(view)[self.back], live[self.back].w, delta=0.2)
        self.win.sync.holds.clear()

    def test_the_canvas_picks_a_running_box_where_it_is(self):
        self.open("{T}", clock=True)
        wide = {}
        for f in (59, 60):
            self.win.seek(round(f * self.win.fps / FPS))
            wait()
            b = self.boxes()
            wide[f] = b[self.back].w
            self.assertAlmostEqual(b[self.back].w, b[self.tx].w + 40, delta=0.2)
        self.assertGreater(wide[60], wide[59] + 10)


if __name__ == "__main__":
    unittest.main()
