"""粗體 of a text: every letter thicker, whatever the font - the letters' widths (and so the line breaks) stay, nothing changes while it
is off, the stand-in font for a letter the font lacks is thick too, and it is a field of the text node, the style and the keyframes."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from kiasecut import edit, textlayout, userlib  # noqa: E402
from kiasecut.nodegraph import graph  # noqa: E402


def spec(**kw):
    return dict({"content": "Subtitle 字幕 WgAV", "size": 8.0, "color": [1, 1, 1]}, **kw)


def ink(im):
    return int(np.asarray(im.getchannel("A")).astype(int).sum() // 255)


class BoldTests(unittest.TestCase):
    def test_bold_is_thicker_and_the_widths_stay(self):
        plain, bold = textlayout.render(spec(), 1.0), textlayout.render(spec(bold=True), 1.0)
        self.assertGreater(ink(bold), ink(plain) * 1.2)
        self.assertEqual(textlayout.box_size(spec()), textlayout.box_size(spec(bold=True)))
        a, b = textlayout._layout(spec(), 1.0, 1080), textlayout._layout(spec(bold=True), 1.0, 1080)
        self.assertEqual([g[0] for g in a["lines"][0][0]], [g[0] for g in b["lines"][0][0]])
        self.assertGreaterEqual(bold.width, plain.width)             # (room for the thicker edge)

    def test_off_is_what_it_was(self):
        self.assertEqual(textlayout.render(spec(), 1.0).tobytes(), textlayout.render(spec(bold=False), 1.0).tobytes())
        self.assertEqual(textlayout.render(spec(), 1.0).size, textlayout.render(spec(bold=False), 1.0).size)

    def test_a_range_can_be_bold_alone(self):
        sp = spec(content="abcdef", styles=[{"range": [0, 3], "bold": True}])
        whole, none = textlayout.render(spec(content="abcdef", bold=True), 1.0), textlayout.render(spec(content="abcdef"), 1.0)
        part = textlayout.render(sp, 1.0)
        self.assertTrue(ink(none) < ink(part) < ink(whole))

    def test_outline_and_shadow_still_follow_the_thicker_letters(self):
        sp = spec(stroke_on=True, stroke=3.0, stroke_color=[1.0, 0.0, 0.0, 1.0], shadow_on=True)
        self.assertGreater(ink(textlayout.render(dict(sp, bold=True), 1.0)), ink(textlayout.render(sp, 1.0)))

    def test_it_is_a_field_everywhere_a_text_has_its_look(self):
        self.assertIn("bold", textlayout.DECOR)
        self.assertIn("bold", edit.TEXT_FIELDS)
        self.assertIn("bold", edit.STYLE_TEXT_FIELDS)
        self.assertIn("bold", userlib.STYLE_FIELDS)
        self.assertIn("bold", [f[0] for f in graph.TEXT_FIELDS])
        self.assertIs(edit.DISCRETE_DEFAULTS["bold"], False)

    def test_set_text_and_a_saved_style_keep_it(self):
        from kiasecut import project
        p = project.new()
        c = edit.add_text(p, 0)
        edit.set_text(p, c["id"], bold=True)
        self.assertTrue(c["text"]["bold"])
        style = userlib.style_from_clip(c)
        self.assertTrue(style["text"]["bold"])
        d = edit.add_text(p, 5_000_000)
        edit.apply_text_style(p, d["id"], style)
        self.assertTrue(d["text"]["bold"])


class InspectorTests(unittest.TestCase):
    def test_the_checkbox_is_in_the_text_panel_and_shows_the_state(self):
        from PySide6.QtWidgets import QApplication
        from kiasecut import project
        from kiasecut.ui.inspector import Inspector
        QApplication.instance() or QApplication([])
        p = project.new()
        c = edit.add_text(p, 0, "hi")
        ins = Inspector()
        got = []
        ins.paramEdited.connect(lambda *a: got.append(a))
        ins.show_clips([c], 0, 30)
        box = ins.widgets["bold"]
        self.assertFalse(box.isChecked())
        box.click()
        self.assertEqual(got[-1][1:4], ("text", "bold", True))
        edit.set_text(p, c["id"], bold=True)
        ins.show_clips([c], 0, 30)
        self.assertTrue(ins.widgets["bold"].isChecked())


if __name__ == "__main__":
    unittest.main()
