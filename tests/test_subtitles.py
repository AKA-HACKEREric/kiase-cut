"""字幕的後期編輯 (subtitles.py): character times, split / merge / explode, 重新斷句, 找與取代, 逐字時間."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kiasecut import autosub, edit, subtitles  # noqa: E402
from test_edit import S, proj  # noqa: E402


def chars(text, a, step):
    """Times of text's characters, each step long, from a."""
    return [[a + k * step, a + (k + 1) * step] for k in range(len(text))]


class Subtitles(unittest.TestCase):
    def setUp(self):
        self.p = proj()
        self.clips = edit.add_subtitles(self.p, [(0, 2 * S, "今天天氣很好", chars("今天天氣很好", 0, S // 3)),
                                                 (3 * S, 5 * S, "hello big world", None)])
        self.a, self.b = self.clips
        self.track = edit.find(self.p, self.a["id"])[0]

    def content(self, c):
        return edit.find(self.p, c["id"])[1]["text"]["content"]

    def test_times_kept_and_spread(self):
        self.assertEqual(subtitles.times(self.a)[2], [2 * (S // 3), 3 * (S // 3)])
        t = subtitles.times(self.b)
        self.assertEqual(len(t), len("hello big world"))
        self.assertEqual(t[0][0], 3 * S)
        self.assertEqual(t[-1][1], 5 * S)

    def test_times_follow_a_move_and_an_edit_elsewhere(self):
        self.a["start_us"] += 10 * S
        self.assertEqual(subtitles.times(self.a)[1][0], 10 * S + S // 3)
        self.a["text"]["content"] = "今天天氣真的很好"            # (changed in 屬性: 很 keeps its time)
        t = subtitles.times(self.a)
        self.assertEqual(len(t), 8)
        self.assertEqual(t[6][0], 10 * S + 4 * (S // 3))

    def test_split_at_a_character(self):
        right = subtitles.split_at(self.p, self.a["id"], 4)
        self.assertEqual(self.content(self.a), "今天天氣")
        self.assertEqual(self.content(right), "很好")
        self.assertEqual(right["start_us"], 4 * (S // 3))
        self.assertEqual(subtitles.times(right)[0][0], right["start_us"])
        with self.assertRaises(edit.EditError):
            subtitles.split_at(self.p, right["id"], 0)

    def test_split_with_typed_words(self):
        right = subtitles.split_at(self.p, self.b["id"], 6, new_text="hello small world")
        self.assertEqual(self.content(self.b), "hello")
        self.assertEqual(self.content(right), "small world")

    def test_merge(self):
        c = subtitles.merge(self.p, self.a["id"], self.b["id"])
        self.assertEqual(self.content(c), "今天天氣很好hello big world")
        self.assertEqual(edit.end(c), 5 * S)
        self.assertEqual(len([k for k in self.track["clips"] if k["type"] == "text"]), 1)
        self.assertEqual(subtitles.times(c)[1][0], S // 3)
        p2 = proj()
        x, y = edit.add_subtitles(p2, [(0, S, "hello", None), (S, 2 * S, "world", None)])
        self.assertEqual(subtitles.merge(p2, x["id"], y["id"])["text"]["content"], "hello world")

    def test_explode(self):
        pieces = subtitles.explode(self.p, self.a["id"], "char")
        self.assertEqual([self.content(c) for c in pieces], list("今天天氣很好"))
        self.assertEqual([c["start_us"] for c in pieces], [k * (S // 3) for k in range(6)])
        words = subtitles.explode(self.p, self.b["id"], "word")
        self.assertEqual([self.content(c) for c in words], ["hello", "big", "world"])

    def test_regroup(self):
        new = subtitles.regroup(self.p, [self.a["id"], self.b["id"]], max_chars=3, pause_us=10 * S)
        self.assertEqual([self.content(c) for c in new], ["今天天", "氣很好", "hello", "big", "world"])
        self.assertEqual(new[1]["start_us"], 3 * (S // 3))
        new = subtitles.regroup(self.p, [c["id"] for c in new], max_chars=40, pause_us=10 * S)
        self.assertEqual([self.content(c) for c in new], ["今天天氣很好hello big world"])

    def test_replace_all(self):
        n = subtitles.replace_all(self.p, [self.a["id"], self.b["id"]], "天氣", "天气")
        self.assertEqual(n, 1)
        self.assertEqual(self.content(self.a), "今天天气很好")
        self.assertEqual(subtitles.times(self.a)[4][0], 4 * (S // 3))
        with self.assertRaises(edit.EditError):
            subtitles.replace_all(self.p, [self.a["id"]], "沒有", "x")

    def test_set_char_times(self):
        t = subtitles.times(self.a)
        t[1] = [S // 2, S // 2 + 1000]
        subtitles.set_char_times(self.p, self.a["id"], t)
        self.assertEqual(subtitles.times(self.a)[1], [S // 2, S // 2 + 1000])
        self.assertGreaterEqual(subtitles.times(self.a)[2][0], S // 2)     # (kept in order)

    def test_srt_items(self):
        srt = autosub.to_srt(subtitles.items(self.track))
        self.assertIn("今天天氣很好", srt)
        self.assertEqual(len(autosub.parse_srt(srt)), 2)

    def test_lines_of_keeps_character_times(self):
        toks = [(0, 300, "就"), (300, 600, "會"), (600, 700, "，"), (1000, 1400, " hi")]
        out = autosub.lines_of(toks, 20, 10 ** 9)
        self.assertEqual(out[0][3], [[0, 300], [300, 600]])
        self.assertEqual(out[1][2], "hi")
        self.assertEqual(len(out[1][3]), 2)


if __name__ == "__main__":
    unittest.main()
