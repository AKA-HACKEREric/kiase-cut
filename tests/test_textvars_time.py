"""Times that run by themselves in a text (textvars.SOURCES)."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import edit, project, stillspans, textvars  # noqa: E402

S = 1_000_000


def at(*when):
    return time.mktime((*when, 0, 0, -1))


class TimeTests(unittest.TestCase):
    def test_the_clock(self):
        for fmt, when, want in (("HH:mm:ss", at(2026, 12, 23, 9, 5, 7), "09:05:07"), ("hh:mm A", at(2026, 12, 23, 0, 5, 0), "12:05 AM"),
                                ("tt h:mm", at(2026, 12, 23, 21, 5, 0), "下午 9:05"), ("hh:mm", at(2026, 12, 23, 21, 5, 0), "21:05"),
                                ("yyyy/MM/dd", at(2026, 1, 2, 0, 0, 0), "2026/01/02"), ("yy M d", at(2026, 1, 2, 0, 0, 0), "26 1 2"),
                                ("M月d日 星期W", at(2026, 12, 23, 0, 0, 0), "12月23日 星期三"),
                                ("ddd MMM d", at(2026, 12, 23, 0, 0, 0), "Wed Dec 23"), ("dddd MMMM", at(2026, 12, 27, 0, 0, 0), "Sunday December"),
                                ("ss.SS", at(2026, 12, 23, 0, 0, 7) + 0.255, "07.25")):
            self.assertEqual(textvars.format_clock(when, fmt), want)

    def text(self, source):
        p = project.new(640, 360, 30)
        c = edit.add_time(p, 0, source)
        c["duration_us"] = 20 * S
        return p, c, c["text"]

    def test_the_clock_a_picture_is_drawn_for(self):
        _p, _c, tx = self.text("clock")
        with textvars.clock_at(at(2026, 12, 23, 9, 5, 7)):
            self.assertEqual(textvars.expand(tx, 5 * S), "09:05:07")
            tx["vars"][0]["value"] = 3600.0                      # (another time zone)
            self.assertEqual(textvars.expand(tx, 0), "10:05:07")
        self.assertLess(abs(textvars.now() - time.time()), 1)

    def test_how_long_it_has_shown(self):
        _p, _c, tx = self.text("elapsed")
        self.assertEqual([textvars.expand(tx, t) for t in (0, S - 1000, S, 3723 * S, 100 * 3600 * S)],
                         ["00:00:00", "00:00:00", "00:00:01", "01:02:03", "100:00:00"])
        for fps in (24, 29.97, 60, 100):                         # (each second begins with its own frame)
            f = round(fps * 7)
            self.assertEqual(textvars.expand(tx, f / fps * S if fps != 29.97 else 7 * S, fps), "00:00:07")

    def test_it_is_no_still(self):
        p, c, tx = self.text("elapsed")
        self.assertTrue(textvars.animated(tx))
        self.assertEqual(stillspans.frame_spans(p, 300), [])
        self.assertEqual(stillspans.frame_spans(p, 300, apart=[c["id"]]), [(0, 300)])
        self.assertEqual(stillspans.frame_spans(p, 300), [])

    def test_changing_what_it_is(self):
        p, c, tx = self.text("elapsed")
        v = edit.set_text_var(p, c["id"], "時間", fmt="mm:ss")
        v = edit.set_text_var(p, c["id"], "時間", source="clock")
        self.assertEqual((v["source"], v["format"]), ("clock", "HH:mm:ss"))
        v = edit.set_text_var(p, c["id"], "時間", source="")
        self.assertEqual((v.get("source"), v["format"], textvars.animated(tx)), (None, "mm:ss", False))
        edit.set_text_var(p, c["id"], "時間", source="clock")
        v = edit.set_text_var(p, c["id"], "時間", kind="number")
        self.assertNotIn("source", v)
        self.assertRaises(edit.EditError, lambda: (edit.set_text_var(p, c["id"], "時間", kind="time"), edit.set_text_var(p, c["id"], "時間", source="x")))


if __name__ == "__main__":
    unittest.main()
