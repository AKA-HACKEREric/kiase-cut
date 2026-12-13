"""KiaseDesign's 文字 card (font, size in px, 行距 / 字距 / 段距, alignment, how the box is sized, OpenType) and 段落樣式
(textstyles.py, as Figma's: a text follows a style; the style changed through one text, every text following it takes it
where it had not changed it itself; 還原 / 解除 / 刪除)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, project  # noqa: E402
from kiasedesign import document, shots, textstyles  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


class StyleModelTests(unittest.TestCase):
    def setUp(self):
        self.root = {"compounds": {"a": {"tracks": [{"id": "t", "kind": "video", "clips": [
            {"id": "x", "type": "text", "text": {"content": "One", "size": 8.0}},
            {"id": "y", "type": "text", "text": {"content": "Two", "size": 3.0, "align": "left"}}]}]}}}
        clips = self.root["compounds"]["a"]["tracks"][0]["clips"]
        self.x, self.y = clips[0]["text"], clips[1]["text"]

    def test_follow_override_update_reset_detach_delete(self):
        sid = textstyles.create(self.root, "標題", self.x)
        textstyles.apply(self.root, self.y, sid)
        self.assertEqual((self.y["size"], self.y["align"]), (8.0, "center"))
        self.assertEqual(textstyles.overrides(self.root, self.y), [])
        self.y["letter_spacing"] = 0.2                                     # (its own)
        self.assertEqual(textstyles.overrides(self.root, self.y), ["letter_spacing"])
        self.x["size"] = 12.0
        self.assertEqual(textstyles.update(self.root, self.x), 1)
        self.assertEqual((self.y["size"], self.y["letter_spacing"]), (12.0, 0.2))     # (what it overrode stays its own)
        textstyles.reset(self.root, self.y)
        self.assertEqual(self.y["letter_spacing"], 0.0)
        textstyles.detach(self.y)
        self.assertNotIn("style_id", self.y)
        textstyles.delete(self.root, sid)
        self.assertNotIn("style_id", self.x)
        self.assertEqual(self.x["size"], 12.0)                             # (the values stay)


class CardTests(unittest.TestCase):
    def setUp(self):
        self.w = DesignWindow(*document.demo())
        self.w.resize(1400, 950)
        self.w.show()
        shots.settle(5)
        self.addCleanup(lambda: (self.w.shutdown(), self.w.close(), self.w.deleteLater(), shots.settle()))
        s = self.w.session
        self.t = next(c for c in project.walk_clips(s.level()["tracks"]) if project.clip_name(c) == "Title")
        s.select({self.t["id"]}, self.t["id"])
        shots.settle()

    def spec(self):
        return edit.find(self.w.session.level(), self.t["id"])[1]["text"]

    def test_the_card_sets_the_text(self):
        w, H = self.w, self.w.session.level()["height"]
        self.assertIn("text_section", w.design.fields)
        w.set_text("size_px", 100)
        self.assertAlmostEqual(self.spec()["size"] * 11.13 * H / 1080, 100, 3)
        w.set_text("space_after", 20)
        self.assertAlmostEqual(self.spec()["space_after"] * H / 1080, 20, 3)
        w.set_text("letter_spacing", 10)
        self.assertAlmostEqual(self.spec()["letter_spacing"], 0.1)
        w.set_text("align", "left")
        self.assertEqual(self.spec()["align"], "left")
        w.set_text("sizing", "fixed")
        self.assertTrue(self.spec()["box_w"] > 0 and self.spec()["box_h"] > 0)
        w.set_text("sizing", "height")
        self.assertTrue(self.spec()["box_w"] > 0 and not self.spec()["box_h"])
        w.set_text("sizing", "auto")
        self.assertFalse(self.spec()["box_w"] or self.spec()["box_h"])
        w.set_text("feature", ("tnum", True))
        w.set_text("set", "ss02")
        w.set_text("set", "ss03")
        w.set_text("kerning", True)
        self.assertEqual(sorted(self.spec()["ot_features"]), ["ss03", "tnum"])
        self.assertTrue(self.spec()["kerning"])
        w.set_text("feature", ("tnum", False))
        self.assertEqual(self.spec()["ot_features"], ["ss03"])
        shots.settle()
        self.assertTrue(w.design.fields["ot_kerning"].isChecked())
        w.undo()
        self.assertEqual(sorted(self.spec()["ot_features"]), ["ss03", "tnum"])

    def test_styles_through_the_window(self):
        from kiasecut.ui import inplace
        w, s = self.w, self.w.session
        was = inplace.ask_name
        inplace.ask_name = lambda parent, text, anchor=None: ("標題", True)
        self.addCleanup(setattr, inplace, "ask_name", was)
        sid = w.text_style("create")
        self.assertEqual(self.spec()["style_id"], sid)
        made = s.apply("文字", lambda lvl: edit.add_text(lvl, 0, "Other"))
        s.select({made["id"]}, made["id"])
        w.text_style("apply", sid)
        self.assertEqual(edit.find(s.level(), made["id"])[1]["text"]["style_id"], sid)
        s.select({self.t["id"]}, self.t["id"])
        w.set_text("size_px", 140)
        shots.settle()
        self.assertTrue(w.design.fields["text_style"].text().endswith("*"))       # (changed here: an override)
        w.text_style("update")
        o = edit.find(s.level(), made["id"])[1]["text"]
        self.assertAlmostEqual(o["size"], self.spec()["size"])
        shots.settle()
        self.assertEqual(w.design.fields["text_style"].text(), "標題")
        w.text_style("delete", sid)
        self.assertNotIn("style_id", self.spec())


if __name__ == "__main__":
    unittest.main()
