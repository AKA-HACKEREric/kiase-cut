"""The one table of a clip's numbers (numberinfo.py): what it says is what the property fields, the curve editor and what sets a
number from outside (expressions, LFOs, parameters) go by; a number that can have keyframes and is not in it is found here."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import components, edit, numberinfo, textlayout  # noqa: E402

# what an expression on these reads and writes, as it was before there was one table: units and limits are in saved projects
BEFORE = {
    "transform.x": ('位置 X', 0.0, 1, None, None),
    "transform.y": ('位置 Y', 0.0, 1, None, None),
    "transform.scale": ('縮放 X', 1.0, 1, 0.0, None),
    "transform.scale_y": ('縮放 Y', 1.0, 1, 0.0, None),
    "transform.rotation": ('旋轉 °', 0.0, 1, None, None),
    "transform.opacity": ('不透明度 %', 1.0, 100, 0.0, 1.0),
    "transform.anchor_x": ('錨點 X', 0.0, 1, None, None),
    "transform.anchor_y": ('錨點 Y', 0.0, 1, None, None),
    "transform.radius_tl": ('圓角 左上', 0.0, 1, 0.0, None),
    "transform.radius_tr": ('圓角 右上', 0.0, 1, 0.0, None),
    "transform.radius_bl": ('圓角 左下', 0.0, 1, 0.0, None),
    "transform.radius_br": ('圓角 右下', 0.0, 1, 0.0, None),
    "text.size": ('文字大小', 5.0, 1, 0.0, None),
    "text.stroke": ('邊框粗細 px', 2.0, 1, 0.0, None),
    "text.stroke_dash_len": ('虛線長度 px', 12.0, 1, 0.0, None),
    "text.stroke_dash_gap": ('虛線間隔 px', 8.0, 1, 0.0, None),
    "text.stroke_dash_offset": ('虛線偏移 px', 0.0, 1, None, None),
    "text.letter_spacing": ('字距', 0.0, 1, None, None),
    "text.line_spacing": ('行距', 0.0, 1, None, None),
    "text.italic_deg": ('斜體角度', 0.0, 1, -89.0, 89.0),
    "text.box_w": ('文字框寬', 0.0, 1, 0.0, None),
    "text.box_h": ('文字框高', 0.0, 1, 0.0, None),
    "text.shadow_x": ('陰影 X px', 4.0, 1, None, None),
    "text.shadow_y": ('陰影 Y px', 4.0, 1, None, None),
    "text.shadow_blur": ('陰影模糊 px', 6.0, 1, 0.0, None),
    "text.bg_pad": ('背景內間隔 px（四邊）', 12.0, 1, None, None),
    "text.bg_pad_l": ('背景內間隔 左 px', 12.0, 1, None, None),
    "text.bg_pad_r": ('背景內間隔 右 px', 12.0, 1, None, None),
    "text.bg_pad_t": ('背景內間隔 上 px', 12.0, 1, None, None),
    "text.bg_pad_b": ('背景內間隔 下 px', 12.0, 1, None, None),
    "text.bg_radius": ('背景圓角 px', 0.0, 1, 0.0, None),
    "mask.cx": ('遮罩 中心 X', 0.0, 1, None, None),
    "mask.cy": ('遮罩 中心 Y', 0.0, 1, None, None),
    "mask.w": ('遮罩 寬', 1.0, 1, 0.0, None),
    "mask.h": ('遮罩 高', 1.0, 1, 0.0, None),
    "mask.rotation": ('遮罩 旋轉 °', 0.0, 1, None, None),
    "mask.feather": ('遮罩 羽化', 0.0, 1, 0.0, None),
    "clip.volume": ('音量 %', 1.0, 100, 0.0, None),
}
NOT_NUMBERS = {"transform": {"shadow_on", "shadow_color"}, "mask": {"kind", "invert", "paths"}, "clip": {"blend"}, "light": {"color"}}


class TableTests(unittest.TestCase):
    def test_what_expressions_have_always_set_is_as_it_was(self):
        for prop, info in BEFORE.items():
            self.assertEqual(components.NUMBERS[prop], info, prop)
        self.assertEqual(list(components.NUMBERS)[:4], list(BEFORE)[:4])

    def test_every_keyframable_number_is_in_the_table(self):
        given = {**textlayout.DECOR, **textlayout.PATH}
        for group, keys in edit.GROUP_FIELDS.items():
            for key in keys:
                if numberinfo.row(group, key) is not None or key in NOT_NUMBERS.get(group, ()):
                    continue
                self.assertEqual(group, "text", f"{group}.{key} can have keyframes: add it to numberinfo.PARAMS")
                number = isinstance(given.get(key), (int, float)) and not isinstance(given.get(key), bool)
                self.assertFalse(number and key not in ("bg_pad", "an_count"), f"text.{key}: add it to numberinfo.PARAMS")

    def test_every_row_can_have_keyframes(self):
        for group, rows in numberinfo.PARAMS.items():
            self.assertEqual(len({r[0] for r in rows}), len(rows), group)
            for r in rows:
                self.assertIn(r[0], edit.GROUP_FIELDS[group])
                self.assertLessEqual(r[2] * 1.0, r[7] * r[6], r)                 # (the default is on the field's scale)
                self.assertGreaterEqual(r[3], r[7] * r[6], r)

    def test_the_fields_go_by_it(self):
        from kiasecut.ui import inspector
        self.assertIs(inspector.PARAMS, numberinfo.PARAMS)
        self.assertIs(inspector.HARD, numberinfo.HARD)


if __name__ == "__main__":
    unittest.main()
