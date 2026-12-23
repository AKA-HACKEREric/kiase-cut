"""滾動 (filters/scroll.glsl): within the clip's own box (捲動範圍 物件) or round the whole frame, and what an old project keeps."""
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, nodegraph, project, render  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
SCROLL = "builtin:scroll"


@unittest.skipUnless(HAVE_GL, "no OpenGL")
class ScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kiasecut import glrender
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "p.png").replace("\\", "/")
        im = QImage(200, 100, QImage.Format_ARGB32_Premultiplied)       # left half red, right half blue
        im.fill(QColor("red"))
        p = QPainter(im)
        p.fillRect(100, 0, 100, 100, QColor("blue"))
        p.end()
        im.save(cls.path)
        cls.renderers = [glrender.GLRenderer(), render.Renderer()]

    @classmethod
    def tearDownClass(cls):
        cls.renderers[0].close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def shot(self, r, t_s, transform=None, **params):
        """The pixels of a canvas of 800 x 400 with a picture as big as it shown at half its size in its middle, t_s seconds on (a
        speed is px of the object before its scale: 200 a second go 100 on the canvas)."""
        p = project.new(800, 400, 10)
        c = clip("a", 0, 10 * S, type="image", media={"path": self.path, "width": 200, "height": 100})
        c["transform"].update(dict({"scale": 0.5}, **(transform or {})))
        e = fx.new_effect(SCROLL, "e")
        e["params"].update(params)
        c["effects"] = [e]
        p["tracks"][:] = [{"id": "t", "kind": "video", "name": "", "clips": [c]}]
        project.link(p)
        project.refresh_duration(p)
        im = r.render(p, round(t_s * 10), 800, 400, alpha=True).convertToFormat(QImage.Format_RGBA8888_Premultiplied)
        return np.frombuffer(im.constBits(), np.uint8).reshape(400, 800, 4).astype(int)

    def test_it_goes_round_in_the_objects_own_box(self):
        for r in self.renderers:
            still, on = self.shot(r, 0, speed_x=200.0), self.shot(r, 1, speed_x=200.0)
            self.assertTrue((on[..., 3] == still[..., 3])[:, 202:598].all())          # (its outline stays where it was)
            self.assertEqual(int(on[:, :199, 3].sum() + on[:, 601:, 3].sum()), 0)
            self.assertGreater(still[200, 250, 0], 250)
            self.assertGreater(on[200, 250, 2], 250)                                  # the blue end came in on the left
            self.assertGreater(on[200, 350, 0], 250)                                  # (100 px on: red from 300 to 500)
            self.assertGreater(on[200, 550, 2], 250)
            self.assertGreater(on[200, 202:598, 3].min(), 250)                        # no line where its ends meet
            self.assertLess(np.abs(self.shot(r, 4, speed_x=200.0) - still)[:, 203:597].max(), 6)      # once round

    def test_without_loop_it_leaves_the_box(self):
        on = self.shot(self.renderers[0], 1, speed_x=200.0, loop=False)
        self.assertEqual(int(on[200, 210:295, 3].max()), 0)
        self.assertGreater(on[200, 350, 0], 250)
        self.assertEqual(int(on[:, 601:, 3].max()), 0)
        self.assertEqual(int(self.shot(self.renderers[0], 5, speed_x=200.0, loop=False)[..., 3].max()), 0)

    def test_it_turns_with_the_object(self):
        on = self.shot(self.renderers[0], 1, {"rotation": 90.0}, speed_x=200.0)
        self.assertEqual(int(on[:, :298, 3].max()), 0)
        column = [int(np.argmax(on[y, 400, :3])) for y in (50, 150, 350)]
        self.assertIn(column, ([2, 0, 2], [2, 0, 2][::-1]))

    def test_the_whole_frame_as_before(self):
        on = self.shot(self.renderers[0], 3, speed_x=100.0, area="整個畫面")
        self.assertGreater(on[200, 50, 2], 250)                                       # (out on the right, in on the left)
        self.assertGreater(on[200, 550, 0], 250)
        self.assertEqual(int(on[200, 110:490, 3].max()), 0)

    def test_an_old_project_scrolls_as_it_did(self):
        p = project.new(800, 400, 10)
        c = clip("a", 0, S)
        p["tracks"][:] = [{"id": "t", "kind": "video", "name": "", "clips": [c]}]
        project.link(p)
        edit.put_effect(p, "a", SCROLL)
        g = edit.put_effect(p, "a", fx.GRAPH)
        nid = edit.add_graph_node(p, "a", g["id"], {"type": nodegraph.FILTER, "ref": SCROLL})
        key = nodegraph.param_key(nid, "area")
        for version, want in ((17, "整個畫面"), (project.VERSION, "物件")):
            raw = json.loads(project.dumps(p))
            raw["version"] = version
            if version == 17:
                for cc in project.all_clips(raw):
                    for e in cc["effects"]:
                        e["params"].pop("area", None)
                        e["params"].pop(key, None)
            path = os.path.join(self.dir, f"{version}.kcut")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(raw, fh)
            es = next(project.all_clips(project.load(path)))["effects"]
            self.assertEqual((es[0]["params"]["area"], es[1]["params"][key]), (want, want))


if __name__ == "__main__":
    unittest.main()
