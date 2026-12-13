"""OpenType 特性 and 字距調整 of a text (textlayout: ot_features, kerning): the letter-by-letter features (tabular figures,
small caps, stylistic sets...) are what the font has for them, kerning moves a pair as the font says; neither is on unless
asked for (a text made before them is drawn as it was), and one this computer cannot shape (no libraqm) is left out."""
import glob
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import ImageFont  # noqa: E402

from kiasecut import textlayout  # noqa: E402


def a_font(test):
    """A font file here whose figures change with tnum, letters with smcp, and that kerns A V (None: none here)."""
    for p in sorted(glob.glob("/usr/share/fonts/**/*.[ot]tf", recursive=True)
                    + glob.glob("C:/Windows/Fonts/*.[ot]tf"))[:800]:
        try:
            f = ImageFont.truetype(p, 100)
            if f.getlength("1") == f.getlength("1", features=["tnum"]):
                continue
            if bytes(f.getmask("a")) == bytes(f.getmask("a", features=["smcp"])):
                continue
            if abs(f.getlength("AV") - f.getlength("A") - f.getlength("V")) < 0.5:
                continue
            return p
        except Exception:
            continue
    return None


FONT = a_font(None) if textlayout.can_shape() else None


def spec(**k):
    s = {"content": "x", "size": 10.0, "color": [1, 1, 1], "font_path": FONT}
    s.update(k)
    return s


@unittest.skipUnless(FONT, "no font here with tnum, smcp and kerning (or no libraqm)")
class OpenTypeTests(unittest.TestCase):
    def width(self, **k):
        return textlayout._layout(spec(**k), 1.0, 1080)["content_w"]

    def test_tabular_figures_change_the_width_of_figures(self):
        self.assertNotAlmostEqual(self.width(content="1111"), self.width(content="1111", ot_features=["tnum"]), 1)

    def test_kerning_moves_a_pair(self):
        self.assertLess(self.width(content="AVAV", kerning=True), self.width(content="AVAV"))
        self.assertAlmostEqual(self.width(content="HHHH", kerning=True), self.width(content="HHHH"), 3)

    def test_small_caps_draw_the_fonts_own(self):
        plain = np.asarray(textlayout.render(spec(content="abc"), 1.0))
        caps = np.asarray(textlayout.render(spec(content="abc", ot_features=["smcp"]), 1.0))
        self.assertTrue(plain.shape != caps.shape or (plain != caps).any())

    def test_off_unless_asked_and_unknown_tags_left_out(self):
        self.assertEqual(textlayout.features_of(spec()), ())
        self.assertEqual(textlayout.features_of(spec(ot_features=["liga", "tnum", "tnum", "bogus"])), ("tnum",))
        self.assertEqual(textlayout.DECOR["ot_features"], [])
        self.assertFalse(textlayout.DECOR["kerning"])


class NoShapingTests(unittest.TestCase):
    def test_without_libraqm_nothing_is_asked_of_the_font(self):
        was = list(textlayout._CAN)
        textlayout._CAN[:] = [False]
        try:
            self.assertEqual(textlayout.features_of({"ot_features": ["tnum"]}), ())
        finally:
            textlayout._CAN[:] = was


if __name__ == "__main__":
    unittest.main()
