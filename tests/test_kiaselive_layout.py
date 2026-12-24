"""自動排版 (kiasecut/layoutrun.py) in a scene OBS shows: a value dragged in the editor moves what is laid out with it at once, and the
box of a clock slides to its new width though nothing but the clock's words moves in the scene."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import edit, layoutrun, project, stillspans  # noqa: E402
from kiaselive import follow, scenes, show  # noqa: E402
from tests.test_layoutrun import H, S, W, shape, words  # noqa: E402

FPS = 60.0


class SceneTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def scene(self, text, *variables, timeline=False, **layout):
        """A project with a scene "a" (timeline: a timeline, that plays): a blue box round these words, laid out. (the project, the words'
        clip)."""
        p = project.new(W, H, FPS)
        p["compounds"]["a"] = dict(scenes.new_scene("a", W, H), **({"static": False, "fit": True} if timeline else {}))
        project.link(p)
        ids = {}

        def fn(root):
            lvl = root["compounds"]["a"]
            back, tx = shape(lvl, 900, 300), words(lvl, text)
            tx["text"]["vars"] = [dict(v) for v in variables]
            g = edit.make_group(root, lvl, [back["id"], tx["id"]])
            layoutrun.add(root, lvl, g["id"], 0)
            g["compound"]["auto_layout"].update(align=["center", "center"], at=[W / 2, H / 2], pad=[40, 40, 40, 40], **layout)
            if not timeline:
                edit.flatten_static(lvl, FPS)
            ids["tx"] = tx["id"]
        edit.History(p).do("x", fn)
        return p, edit.find(p["compounds"]["a"], ids["tx"])[1]

    def show(self, p):
        path = os.path.join(self.dir, "p.kiasecut.json")
        project.save(p, path)
        s = show.Show({"project": path, "compound": "a"}, 960, 540, FPS)
        self.addCleanup(s.close)
        return s

    def wide(self, s, frame=0):
        """How wide the box is in the picture."""
        at = np.flatnonzero(s.draw(frame)[..., 3].any(axis=0))
        return int(at[-1] - at[0] + 1)

    def test_a_value_dragged_moves_the_box(self):
        for timeline in (False, True):
            with self.subTest(timeline=timeline):
                self.dragged(*self.scene("one", timeline=timeline))

    def dragged(self, p, c):
        s = self.show(p)
        was = self.wide(s)
        said = {"changes": [{"level": "a", "canvas": [W, H], "values": [[c["id"], "text", "size", 20.0, False]], "file": None}], "editing": None}
        s.hear(json.loads(json.dumps(said)))
        s.relay()
        self.assertFalse(s.trouble)
        self.assertGreater(self.wide(s), was + 60)
        s.hear(follow.NOTHING)
        s.relay()
        self.assertEqual(self.wide(s), was)

    def test_words_being_typed_move_the_box(self):
        p, c = self.scene("one")
        s = self.show(p)
        was = self.wide(s)
        s.hear({"changes": [{"level": "a", "canvas": [W, H], "values": [], "words": [c["id"], None, "one and many more", None], "file": None}],
                "editing": None})
        s.relay()
        self.assertFalse(s.trouble)
        self.assertGreater(self.wide(s), was + 60)

    CLOCK = {"name": "T", "kind": "time", "source": "elapsed", "value": 598.0, "format": "m:ss"}

    def test_the_box_of_a_clock_slides(self):
        """The scene is drawn again only when its clock's words change - but not while that is where its box begins to slide."""
        p, _c = self.scene("{T}", self.CLOCK, slide_us=S // 2)
        s = self.show(p)
        got = {f: self.wide(s, f) for f in (110, 119, 121, 135, 145, 160, 200)}         # (10:00 from frame 120 on)
        self.assertEqual(got[110], got[119])
        self.assertGreater(got[200], got[110] + 10)
        self.assertEqual(got[160], got[200])
        self.assertLess(got[121], got[110] + 3)
        self.assertAlmostEqual(got[135], (got[110] + got[200]) / 2, delta=2)
        self.assertGreater(got[145], got[135])
        view = s.content.view
        self.assertEqual(stillspans.frame_spans(view, 1000, apart=[c["id"] for c in s.content.clocks]), [])     # (never said to stand still)

    def test_one_that_jumps_is_drawn_when_its_words_change(self):
        p, _c = self.scene("{T}", self.CLOCK, slide_us=0)
        s = self.show(p)
        self.assertGreater(self.wide(s, 121), self.wide(s, 110) + 10)


if __name__ == "__main__":
    unittest.main()
