"""A text's letters (and outline) painted with a gradient across its frame - KiaseCut's renderer (textlayout), KiaseDesign's
colour picker on a text, .free writing and reading."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import project, textlayout  # noqa: E402
from kiasedesign import document, shots  # noqa: E402

BASE = {"content": "███████", "font_path": project.DEFAULT_FONT, "size": 12.0, "color": [1, 1, 1], "fill": True}
RAMP = {"fill_type": "gradient", "fill_gtype": "linear", "fill_stops": [[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]]}


def coloured(img):
    a = np.asarray(img.convert("RGBA")).astype(int)
    on = a[..., 3] > 250
    xs = np.nonzero(on.any(axis=0))[0]
    return a, on, xs


class TextGradientTests(unittest.TestCase):
    def test_plain_text_is_as_before(self):
        a, on, _xs = coloured(textlayout.render(BASE, 1.0))
        self.assertTrue((a[on][:, :3] == 255).all())

    def test_the_letters_go_from_one_colour_to_the_other(self):
        a, on, xs = coloured(textlayout.render(dict(BASE, **RAMP), 1.0))
        rows = np.nonzero(on.any(axis=1))[0]
        y = rows[len(rows) // 2]
        left = next(x for x in xs if on[y, x])
        right = next(x for x in reversed(xs) if on[y, x])
        self.assertGreater(a[y, left, 0], 200)
        self.assertGreater(a[y, right, 2], 200)
        self.assertLess(a[y, left, 2], 60)

    def test_a_gradient_outline(self):
        spec = dict(BASE, fill=False, stroke_on=True, stroke=6, stroke_align="outside", stroke_type="gradient",
                    stroke_gtype="linear", stroke_stops=[[0, [0, 1, 0, 1]], [1, [1, 0, 1, 1]]])
        a, on, xs = coloured(textlayout.render(spec, 1.0))
        self.assertGreater(a[on][:, 1].max(), 200)
        self.assertGreater(a[on][:, 0].max(), 200)

    def test_free_round_trip(self):
        from kiasecut import edit
        from kiasedesign import freefile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        root, kid = document.new((400, 200))
        lvl = root["compounds"][kid]
        edit.ROOTS.append(root)
        try:
            t = edit.add_text(lvl, 0, "Hello")
            for k, v in RAMP.items():
                edit.set_param(lvl, t["id"], "text", k, v, 0)
            edit.set_param(lvl, t["id"], "text", "fill_ggeo", [0, 0.5, 1, 0.5, 0, 1], 0)
        finally:
            edit.ROOTS.pop()
        path = os.path.join(d, "t.free")
        freefile.write(path, root)
        got, _src = freefile.read(path)
        texts = [c for comp in got["compounds"].values() for tr_ in comp.get("tracks", []) for c in tr_["clips"] if c.get("text")]
        self.assertEqual(len(texts), 1)
        self.assertEqual((texts[0]["text"]["fill_type"], texts[0]["text"]["fill_gtype"]), ("gradient", "linear"))


class TextGradientPanelTests(unittest.TestCase):
    def setUp(self):
        from kiasedesign.window import DesignWindow
        self.w = DesignWindow(*document.demo())
        self.w.resize(1600, 960)
        self.w.show()
        shots.settle(10)
        self.w.fit_all()
        shots.settle()
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def test_the_picker_paints_a_text_with_a_gradient(self):
        w = self.w
        t = w.pick("Title")
        shots.settle()
        pick = w.design.pick("color", w.design.fields["color"])
        shots.settle()
        self.assertFalse(pick.types["image"].isEnabled())
        pick.types["radial"].click()
        shots.settle()
        spec = w.session.clip(t["id"])["text"]
        self.assertEqual((spec["fill_type"], spec["fill_gtype"], len(spec["fill_stops"])), ("gradient", "radial", 2))
        self.assertIsNotNone(w.canvas.gradient.state())
        pick.turn(90)
        self.assertEqual(len(w.session.clip(t["id"])["text"]["fill_ggeo"]), 6)
        self.assertEqual(w.design.fields["color_name"].text(), "放射漸變")


class KiaseCutInspectorTests(unittest.TestCase):
    """屬性 ▸ 參數: 顏色 / 外框 can be 純色 or 漸變; the gradient's rows show only for a gradient."""
    def test_choosing_a_gradient_paints_the_text(self):
        from kiasecut import edit, textvars, render
        from kiasecut.ui.inspector import Inspector
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_edit import proj
        p = proj()
        c = edit.add_text(p, 0, "███")
        ins = Inspector()
        ins.show_clips([c], 0, 30)
        ed, rows = ins.widgets["fill_stops"], ins._text_paint_rows["fill"]
        self.assertFalse(ins.cat_form.isRowVisible(ed))
        edit.set_param(p, c["id"], "text", "fill_type", "gradient")
        edit.set_param(p, c["id"], "text", "fill_stops", [[0, [1, 0, 0, 1]], [1, [0, 0, 1, 1]]])
        with self.assertRaises(edit.EditError):
            edit.set_param(p, c["id"], "text", "fill_type", "image")       # (textlayout draws 純色 and 漸變 only)
        ins.show_clips([c], 0, 30)
        self.assertTrue(ins.cat_form.isRowVisible(ed))
        self.assertTrue(ins.cat_form.isRowVisible(rows[3]))                # (漸變角度)
        self.assertEqual(list(ed.stops[0][1][:3]), [1, 0, 0])
        a, on, xs = coloured(textlayout.render(textvars.spec_at(c["text"], 0, render.TEXT_FIELDS), 1.0))
        y = np.nonzero(on.any(axis=1))[0].mean().astype(int)
        row = [x for x in xs if on[y, x]]
        self.assertGreater(a[y, row[0], 0], 200)
        self.assertGreater(a[y, row[-1], 2], 200)


if __name__ == "__main__":
    unittest.main()
