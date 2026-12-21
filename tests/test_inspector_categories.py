"""屬性面板的分類: the tab row splits the long form into 參數 / 形變 / 外觀 / 文字進階 / 時間 / 聲音; only categories with content show."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit  # noqa: E402
from kiasecut.i18n import tr  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def clips():
    p = proj()
    image = edit.find(p, "c1")[1]
    video = copy.deepcopy(image)
    video.update(id="v1", type="video", volume=1.0, media={"path": "v.mp4", "width": 1920, "height": 1080, "duration_us": 9_000_000})
    sound = edit.find(p, "c3")[1]
    text = edit.add_text(p, 0, "hello")
    shape = copy.deepcopy(image)
    shape.update(id="s1", asset=assets.make(assets.get("shape.rect"), "#ffffff", "#000000", 400, 400))
    flt = {"id": "f1", "type": "filter", "name": "f", "start_us": 0, "duration_us": 1_000_000, "source_start_us": 0,
           "transform": {"opacity": 1.0}}
    return {"image": image, "video": video, "sound": sound, "text": text, "shape": shape, "filter": flt}


def build(c, on=True):
    from kiasecut.ui.inspector import Inspector
    Inspector.use_categories = on
    try:
        ins = Inspector()
        ins.show_clips([c], 0, 30)
    finally:
        Inspector.use_categories = True
    return ins


class Categories(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.inspector import Inspector
        Inspector.cat_memory = {}

    def test_which_categories_each_kind_offers(self):
        want = {"image": ["transform", "look"], "video": ["transform", "look", "time", "sound"], "sound": ["time", "sound"],
                "text": ["params", "transform", "look", "textadv"], "shape": ["params", "transform", "look"], "filter": None}
        for kind, c in clips().items():
            ins = build(c)
            if want[kind] is None:
                self.assertEqual(len(ins.cats), 1, kind)
                self.assertFalse(ins.cat_row.isVisibleTo(ins), kind)
            else:
                self.assertEqual(ins.cats, want[kind], kind)

    def test_one_category_hides_the_row(self):
        ins = build(clips()["filter"])
        self.assertEqual(ins.cats, ["params"])
        self.assertTrue(ins.cat_form.pages["params"][0].isVisibleTo(ins))

    def test_sections_land_in_the_expected_page(self):
        cs = clips()
        t = build(cs["text"])
        for key, cat in (("content", "params"), ("font", "params"), ("color", "params"), ("fill", "look"), ("stroke_on", "params"), ("stroke_color", "params"), ("fill_type", "params"),
                         (("transform", "x"), "transform"), (("transform", "opacity"), "look"), ("blend", "look")):
            self.assertEqual(t.cat_form.category_of(t.widgets[key]), cat, key)
        v = build(cs["video"])
        for key, cat in (("speed", "time"), ("freeze", "time"), (("clip", "volume"), "sound"), ("normalize_on", "sound"),
                         ("parent", "transform"), ("easing", "foot")):
            self.assertEqual(v.cat_form.category_of(v.widgets[key]), cat, key)

    def test_still_clip_read_time_is_under_params(self):
        still = copy.deepcopy(clips()["image"])
        still.update(id="k1", type="compound", compound={"static": True, "tracks": []})
        ins = build(still)
        self.assertEqual(ins.cat_form.category_of(ins.widgets["static_live"]), "params")

    def test_switching_shows_one_page(self):
        ins = build(clips()["video"])
        first = ins.cats[0]
        self.assertEqual(ins.cat, first)
        for k in ins.cats:
            self.assertEqual(ins.cat_form.pages[k][0].isVisibleTo(ins), k == first)
        ins.cat_tabs["sound"].click()
        for k in ins.cats:
            self.assertEqual(ins.cat_form.pages[k][0].isVisibleTo(ins), k == "sound")
        self.assertTrue(ins.cat_tabs["sound"].isChecked() and not ins.cat_tabs[first].isChecked())
        self.assertTrue(ins.cat_form.pages["foot"][0].isVisibleTo(ins))          # 曲線 and 類型… stay
        self.assertTrue(ins.cat_form.pages["head"][0].isVisibleTo(ins))

    def test_remembered_per_kind(self):
        from kiasecut.ui.inspector import Inspector
        Inspector.cat_memory = {}
        cs = clips()
        ins = build(cs["video"])
        ins.set_category("time")
        ins.show_clips([cs["text"]], 0, 30)
        self.assertEqual(ins.cat, "params")                                      # another kind: its first
        ins.show_clips([cs["video"]], 0, 30)
        self.assertEqual(ins.cat, "time")
        other = copy.deepcopy(cs["video"])
        other["id"] = "v2"
        ins.show_clips([other], 0, 30)                                           # another video: kept
        self.assertEqual(ins.cat, "time")
        ins.show_clips([cs["sound"]], 0, 30)
        self.assertEqual(ins.cat, "time")                                        # (sound has its own memory: first)
        ins.set_category("sound")
        ins.show_clips([cs["image"]], 0, 30)
        self.assertEqual(ins.cat, "transform")                                   # not offered / not chosen: first
        Inspector.cat_memory = {}

    def test_memory_falls_back_when_missing(self):
        from kiasecut.ui.inspector import Inspector
        Inspector.cat_memory = {"image": "sound"}
        self.assertEqual(build(clips()["image"]).cat, "transform")
        Inspector.cat_memory = {}

    def test_reveal_switches_to_the_page(self):
        ins = build(clips()["video"])
        self.assertTrue(ins.reveal("speed"))
        self.assertEqual(ins.cat, "time")
        self.assertTrue(ins.widgets["speed"].isVisibleTo(ins))
        self.assertTrue(ins.reveal("blend"))
        self.assertEqual(ins.cat, "look")
        self.assertFalse(ins.reveal("nothing"))

    def test_every_widget_is_still_there(self):
        """The same widgets as the one long form, each in a page (or the always-shown head / foot)."""
        for kind, c in clips().items():
            old, new = build(c, False), build(c, True)
            self.assertEqual(set(map(str, old.widgets)), set(map(str, new.widgets)), kind)
            self.assertEqual(old.cats, ["params"], kind)
            for key, w in new.widgets.items():
                if w.parentWidget() is None:
                    continue
                self.assertIsNotNone(new.cat_form.category_of(w), (kind, key))

    def test_values_follow_while_a_page_is_hidden(self):
        ins = build(clips()["video"])
        ins.set_category("sound")
        ins.show_live("v1", "transform", {"x": 0.25})
        self.assertAlmostEqual(ins.widgets[("transform", "x")].value(), 0.25, 3)

    def test_the_tabs_can_be_reached_by_keyboard(self):
        from PySide6.QtCore import Qt
        ins = build(clips()["video"])
        for b in ins.cat_tabs.values():
            self.assertTrue(b.focusPolicy() & Qt.TabFocus)

    def test_mask_panel_has_no_tabs(self):
        from kiasecut.ui.inspector import Inspector
        m = Inspector(part="mask")
        m.show_clips([clips()["image"]], 0, 30)
        self.assertEqual(m.cats, [])


if __name__ == "__main__":
    unittest.main()


class TextAdvanced(unittest.TestCase):
    def test_the_complex_text_settings_are_on_their_own_page(self):
        c = clips()["text"]
        c["text"]["an_count"] = 2
        ins = build(c)
        self.assertNotIn("an3_based", ins.widgets)
        for key in ("text_case", "script", "underline", "autofit", ("text", "max_chars"), ("text", "an1_start"), "an2_based"):
            self.assertEqual(ins.cat_form.category_of(ins.widgets[key]), "textadv", key)
        self.assertEqual(ins.cat_form.category_of(ins.widgets[("text", "size")]), "params")


class Folding(unittest.TestCase):
    def test_a_heading_folds_its_rows_and_is_remembered(self):
        from kiasecut.ui.inspector import Inspector
        Inspector.folded_sections = set()
        ins = build(clips()["text"])
        form = ins.cat_form
        group = next(g for g in form.groups if g["head"].text() == tr("線條"))
        rows = group["rows"]
        self.assertTrue(rows and all(form.isRowVisible(w) for w in rows))
        form.fold(group)
        self.assertFalse(any(form.isRowVisible(w) for w in rows))
        form.setRowVisible(rows[0], True)                      # (asked to show while folded: stays folded)
        self.assertFalse(form.isRowVisible(rows[0]))
        form.fold(group)
        self.assertTrue(all(form.isRowVisible(w) for w in rows))
        form.fold(group)
        again = build(clips()["text"]).cat_form
        self.assertFalse(any(again.isRowVisible(w) for w in next(g for g in again.groups if g["head"].text() == tr("線條"))["rows"]))
        Inspector.folded_sections = set()
