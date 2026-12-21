"""文字動畫器 (textanim.py): which letters a range reaches, and what is done to them."""
import unittest

import numpy as np

from kiasecut import edit, project, textanim, textlayout


def spec(**kw):
    return dict({"content": "Hello World", "size": 6.0}, **kw)


def lines_of(text):
    return [([(0.0, ch, None, None, 1.0) for ch in line], 0.0) for line in text.split("\n")]


class AnimatorTests(unittest.TestCase):
    def test_off_changes_nothing(self):
        self.assertIsNone(textanim.states(spec(an1_pos_y=-50.0), lines_of("abc")))     # (not on)
        a = textlayout.render(spec(), 1.0)
        b = textlayout.render(spec(an1_pos_y=-50.0), 1.0)
        self.assertEqual(a.tobytes(), b.tobytes())

    def test_range_reaches_the_letters_in_it(self):
        s = textanim.states(spec(an1_on=True, an1_pos_y=-10.0, an1_start=0.0, an1_end=0.5, an1_smooth=0.0), lines_of("abcd"))
        self.assertEqual([st["dy"] for st in s[0]], [-10.0, -10.0, 0.0, 0.0])

    def test_a_range_over_the_end_reaches_no_letter(self):
        s = textanim.states(spec(an1_on=True, an1_pos_x=100.0, an1_start=1.05, an1_end=1.0, an1_smooth=1.0), lines_of("abcdefgh"))
        self.assertEqual({st["dx"] for st in s[0]}, {0.0})
        s = textanim.states(spec(an1_on=True, an1_pos_x=100.0, an1_start=0.0, an1_end=1.0, an1_smooth=1.0), lines_of("abcdefgh"))
        self.assertEqual({st["dx"] for st in s[0]}, {100.0})
        s = textanim.states(spec(an1_on=True, an1_pos_x=100.0, an1_start=0.5, an1_end=1.0, an1_smooth=1.0), lines_of("abcdefgh"))
        self.assertEqual([round(st["dx"]) for st in s[0]][:4], [0, 0, 0, 0])
        self.assertTrue(0 < s[0][4]["dx"] < 100 or s[0][4]["dx"] == 100.0)
        self.assertEqual(s[0][7]["dx"], 100.0)

    def test_offset_moves_the_range_and_words_and_lines(self):
        s = textanim.states(spec(an1_on=True, an1_rotation=90.0, an1_end=0.5, an1_offset=0.5, an1_smooth=0.0, an1_based="word"),
                            lines_of("aa bb"))
        self.assertEqual([st["rot"] for st in s[0]], [0.0, 0.0, 0.0, 90.0, 90.0])
        s = textanim.states(spec(an1_on=True, an1_opacity=0.0, an1_based="line", an1_end=0.5, an1_smooth=0.0), lines_of("a\nb"))
        self.assertEqual([s[0][0]["alpha"], s[1][0]["alpha"]], [0.0, 1.0])

    def test_random_order_is_kept_for_a_seed(self):
        f = dict(an1_on=True, an1_pos_x=5.0, an1_end=0.3, an1_smooth=0.0, an1_random=True, an1_seed=3.0)
        a = textanim.states(spec(**f), lines_of("abcdefghij"))
        self.assertEqual(a, textanim.states(spec(**f), lines_of("abcdefghij")))
        self.assertEqual(sum(1 for st in a[0] if st["dx"]), 3)

    def test_tracking_widens_and_pictures_stay_whole(self):
        a, b = (textlayout.render(spec(**k), 1.0) for k in ({}, dict(an1_on=True, an1_tracking=1.0)))
        self.assertGreater(b.size[0], a.size[0])
        moved = textlayout.render(spec(an1_on=True, an1_pos_y=-80.0, an1_scale=2.0, an1_blur=5.0, an1_opacity=0.5), 1.0)
        self.assertGreater(moved.size[1], a.size[1])
        self.assertTrue(moved.getbbox())

    def test_keyframes_and_choices(self):
        p = project.new()
        cid = edit.add_text(p, 0, "Hi")["id"]
        edit.set_param(p, cid, "text", "an1_on", True, 0)
        edit.set_param(p, cid, "text", "an1_based", "word", 0)
        with self.assertRaises(edit.EditError):
            edit.set_param(p, cid, "text", "an1_shape", "zigzag", 0)
        edit.set_param(p, cid, "text", "an1_start", 0.0, 0)


class PathTests(unittest.TestCase):
    def test_animators_and_typography_reach_text_on_a_path(self):
        pts = [[-300, 60], [-100, -60], [100, 60], [300, -60]]
        for style in ("rotate", "upright", "skew", "bend", "radial"):
            base = spec(path_pts=pts, path_style=style)
            plain = textlayout.render(base, 1.0)
            for extra in (dict(an1_on=True, an1_pos_y=-40.0, an1_rotation=40.0, an1_scale=1.6, an1_end=0.5),
                          dict(scale_h=1.8), dict(script="super")):
                moved = textlayout.render(dict(base, **extra), 1.0)
                self.assertNotEqual(plain.tobytes(), moved.tobytes(), (style, extra))


class PresetTests(unittest.TestCase):
    def test_animated_presets_move_and_stills_are_plain_numbers(self):
        from kiasecut import textpresets, textvars
        for key in ("typewriter", "fade_up", "pop_in", "blur_in", "random_in", "spread_in", "wave", "bounce"):
            ident = textpresets.ident(key)
            still = textpresets.fields(ident, still=True)
            self.assertTrue(all(not isinstance(v, dict) for v in still.values()), key)
            live = textpresets.fields(ident)
            fields = textlayout.ANIM_FIELDS + tuple(textlayout.DECOR)
            a = textlayout.render(textvars.spec_at(dict(live, content="Hello", size=6.0), 0, fields), 1.0)
            b = textlayout.render(textvars.spec_at(dict(live, content="Hello", size=6.0), 2_000_000, fields), 1.0)
            self.assertTrue(a.getbbox() is None or b.getbbox() is not None, key)
        a = textvars.spec_at(dict(textpresets.fields("text:typewriter"), content="Hello"), 0, textlayout.ANIM_FIELDS + tuple(textlayout.DECOR))
        self.assertEqual(textlayout.shown_text(a), "")


class GlyphTileTest(unittest.TestCase):
    """textlayout._put_glyph makes only the part of a changed letter that has something in it: what is seen is what the whole tile,
    drawn, scaled, turned and blurred, gives."""

    @staticmethod
    def whole(mode, ch, f, fill, st, lay, adv):
        from PIL import Image, ImageDraw, ImageFilter
        T = int(np.ceil(2 * (f.size + adv / st["sx"]))) + 8
        tile = Image.new(mode, (T, T), 0)
        ImageDraw.Draw(tile).text((T / 2 - adv / st["sx"] / 2, T / 2 + (lay["asc"] - lay["desc"]) / 2), ch, font=f, fill=fill, anchor="ls")
        tile = tile.resize((round(T * st["scale"] * st["sx"]), round(T * st["scale"] * st["sy"])), Image.BICUBIC)
        tile = tile.rotate(-st["rot"], resample=Image.BICUBIC)
        return tile.filter(ImageFilter.GaussianBlur(st["blur"] * st["scale"])) if st["blur"] else tile

    @staticmethod
    def seen(im):
        a = np.asarray(im).astype(float)
        return a if a.ndim == 2 else np.concatenate([a[..., :3] * a[..., 3:] / 255, a[..., 3:]], 2)

    def test_the_part_is_what_the_whole_gives(self):
        from PIL import Image
        f = textlayout.font(None, 60)
        lay = {"asc": 54.0, "desc": 15.0}
        states = [dict(scale=k, sx=sx, sy=sy, rot=rot, blur=blur) for k, sx, sy in ((1.0, 1.0, 1.0), (2.6, 1.0, 1.0), (1.0, 0.5, 1.4), (0.5, 1.5, 1.0))
                  for rot in (0.0, 33.0, -250.0, 90.0) for blur in (0.0, 4.0)]
        for st in states:
            st = dict(st, alpha=1.0, dx=0.0, dy=0.0)
            for at in ((150.3, 100.0), (5.0, 190.7), (299.0, 4.0), (900.0, 100.0)):
                for mode, fill in (("RGBA", (255, 160, 40, 255)), ("L", 255)):
                    with self.subTest(st=st, at=at, mode=mode):
                        a, b = Image.new(mode, (300, 200), 0), Image.new(mode, (300, 200), 0)
                        adv = f.getlength("g") * st["sx"]
                        tile = self.whole(mode, "g", f, fill, st, lay, adv)
                        textlayout._put(a, tile, round(at[0] - tile.width / 2), round(at[1] - tile.height / 2))
                        textlayout._put_glyph(b, "g", f, fill, st, 1.0, lay, adv, *at)
                        self.assertLessEqual(np.abs(self.seen(a) - self.seen(b)).max(), 12)
                        if at[0] < 200:
                            self.assertGreater(self.seen(b).max(), 60)


if __name__ == "__main__":
    unittest.main()


class AddRemoveTests(unittest.TestCase):
    def test_animators_are_made_and_removed_one_by_one(self):
        p = project.new()
        cid = edit.add_text(p, 0, "Hi")["id"]
        tx = edit.find(p, cid)[1]["text"]
        self.assertEqual(textanim.count(tx), 0)
        for n in range(1, 6):
            self.assertEqual(edit.add_animator(p, cid), n)
        edit.set_param(p, cid, "text", "an2_pos_y", 5.0, 0)
        edit.set_param(p, cid, "text", "an3_pos_y", 7.0, 0)
        edit.set_param(p, cid, "text", "an3_shape", "round", 0)
        edit.remove_animator(p, cid, 2)
        self.assertEqual(textanim.count(tx), 4)
        self.assertEqual(tx["an2_pos_y"], 7.0)
        self.assertEqual(tx["an2_shape"], "round")
        self.assertNotIn("an5_on", tx)
        with self.assertRaises(edit.EditError):
            edit.remove_animator(p, cid, 5)
        for _ in range(textanim.SLOTS):
            try:
                edit.add_animator(p, cid)
            except edit.EditError:
                break
        self.assertEqual(textanim.count(tx), textanim.SLOTS)
