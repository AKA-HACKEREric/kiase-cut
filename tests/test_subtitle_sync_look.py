"""字幕 同步外觀: one line's look (font, size, colours, outline, shadow, bold, place) on the others - never their words or times."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, project  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def make(n=4):
    p = project.new()
    clips = [edit.add_text(p, i * 2 * S, f"line {i}") for i in range(n)]
    return p, clips


class SyncLookTests(unittest.TestCase):
    def test_the_look_goes_over_and_the_words_and_times_stay(self):
        p, cs = make()
        edit.set_text(p, cs[0]["id"], size=11.0, color=[1.0, 0.8, 0.0], bold=True, stroke_on=True, stroke=4.0, shadow_on=True,
                      italic_deg=12.0)
        cs[0]["transform"].update(x=0.1, y=-0.7, scale=1.3)
        times = [(c["start_us"], c["duration_us"], c["text"]["content"], c["name"]) for c in cs[1:]]
        done = edit.sync_text_look(p, cs[0]["id"], [c["id"] for c in cs])
        self.assertEqual(len(done), 3)                                       # (not itself)
        for c in cs[1:]:
            self.assertEqual(c["text"]["size"], 11.0)
            self.assertEqual(c["text"]["color"], [1.0, 0.8, 0.0])
            self.assertTrue(c["text"]["bold"] and c["text"]["stroke_on"] and c["text"]["shadow_on"])
            self.assertEqual(c["text"]["italic_deg"], 12.0)
            self.assertEqual((c["transform"]["x"], c["transform"]["y"], c["transform"]["scale"]), (0.1, -0.7, 1.3))
        self.assertEqual([(c["start_us"], c["duration_us"], c["text"]["content"], c["name"]) for c in cs[1:]], times)

    def test_what_the_source_does_not_have_goes_from_the_others(self):
        p, cs = make(3)
        edit.set_text(p, cs[1]["id"], bold=True, underline=True)
        cs[1]["text"]["styles"] = [{"range": [0, 2], "color": [1, 0, 0]}]
        edit.sync_text_look(p, cs[0]["id"], [cs[1]["id"]])
        self.assertNotIn("bold", cs[1]["text"])
        self.assertNotIn("underline", cs[1]["text"])
        self.assertNotIn("styles", cs[1]["text"])

    def test_copies_are_separate(self):
        p, cs = make(3)
        edit.set_text(p, cs[0]["id"], color=[0.2, 0.3, 0.4])
        edit.sync_text_look(p, cs[0]["id"], [cs[1]["id"], cs[2]["id"]])
        cs[1]["text"]["color"][0] = 0.9
        self.assertEqual(cs[0]["text"]["color"][0], 0.2)
        self.assertEqual(cs[2]["text"]["color"][0], 0.2)

    def test_only_text_and_not_locked_tracks(self):
        p, cs = make(3)
        edit.set_text(p, cs[0]["id"], size=9.0)
        keep = copy.deepcopy(cs[2])
        for t in p["tracks"]:
            if any(c["id"] == cs[2]["id"] for c in t["clips"]):
                t["locked"] = True
        done = edit.sync_text_look(p, cs[0]["id"], [c["id"] for c in cs])
        self.assertEqual([c["id"] for c in done], [cs[1]["id"]])
        self.assertEqual(cs[2], keep)

    def test_nothing_to_do_says_so(self):
        p, cs = make(2)
        with self.assertRaises(edit.EditError):
            edit.sync_text_look(p, cs[0]["id"], [cs[0]["id"]])
        with self.assertRaises(edit.EditError):
            edit.sync_text_look(p, cs[0]["id"], [])

    def test_the_list_button_and_menu(self):
        from kiasecut.ui.subtitle_list import SubtitleList
        p, cs = make(3)
        top = p["tracks"][0]                                                # (all the lines on one track, as 自動字幕 makes them)
        top["clips"] = cs
        p["tracks"] = [top]
        lst = SubtitleList()
        ran = []
        lst.run = lambda label, fn, *a: ran.append((label, a)) or fn(p, *a)
        lst.tracks_source = lambda: p["tracks"]
        lst.show_level(p["tracks"])
        self.assertEqual(len(lst.clips), 3)
        lst.table.selectRow(0)
        self.assertEqual(lst.current_id(), lst.clips[0]["id"])
        edit.set_text(p, lst.clips[0]["id"], size=14.0)
        lst._sync_menu()
        self.assertTrue(lst.sync_all.isEnabled())
        self.assertFalse(lst.sync_sel.isEnabled())                          # (one line selected)
        lst.sync_look(lst.current_id(), "all")
        self.assertEqual(ran[-1][0], "同步字幕外觀")
        self.assertEqual({c["text"]["size"] for c in lst.clips}, {14.0})


if __name__ == "__main__":
    unittest.main()
