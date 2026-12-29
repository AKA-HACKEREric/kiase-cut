"""videoreader.info() of a file that ffprobe says nothing of in time (a network drive that is away for a moment): that is not kept as if the
file could not be read, nor put over an answer; and one file has one ffprobe at a time. (ffprobe is a fake one here.)"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
from kiasecut import library, unread, videoreader  # noqa: E402

LATE = subprocess.TimeoutExpired("ffprobe", 30)
SAID = json.dumps({"streams": [{"width": 64, "height": 36, "avg_frame_rate": "30/1", "r_frame_rate": "30/1", "codec_name": "h264", "pix_fmt": "yuv420p"}],
                   "format": {"format_name": "mov,mp4", "duration": "4"}})


class Unanswered(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        self.addCleanup(os.remove, self.path)
        self.addCleanup(videoreader._info.pop, self.path, None)
        self.answers, self.asked = [], 0                 # what each ffprobe does, one after the other: LATE, or a call that gives what it says
        p = mock.patch.object(videoreader.subprocess, "run", self.run_)
        p.start()
        self.addCleanup(p.stop)

    def run_(self, cmd, **_kw):
        self.asked += 1
        what = self.answers.pop(0)
        what = what() if callable(what) else what
        if isinstance(what, Exception):
            raise what
        return subprocess.CompletedProcess(cmd, 0, what, "")

    def begin(self, fn, *args):
        """fn on a thread of its own: (that, [what it gives])."""
        out = []
        t = threading.Thread(target=lambda: out.append(fn(*args)), daemon=True)
        t.start()
        return t, out

    def until(self, what, seconds=20):
        end = time.monotonic() + seconds
        while not what() and time.monotonic() < end:
            time.sleep(0.005)
        self.assertTrue(what())

    def test_it_is_not_asked_at_every_frame(self):
        self.answers = [LATE]
        self.assertEqual([videoreader.info(self.path) for _ in range(5)], [None] * 5)
        with mock.patch.object(videoreader, "CHECK_S", 0):
            self.assertIsNone(videoreader.info(self.path))
        self.assertEqual((self.asked, videoreader.unanswered(self.path)), (1, True))

    def test_it_is_asked_again_after_a_while(self):
        """... and nobody who draws waits for that."""
        go = threading.Event()
        self.addCleanup(go.set)
        self.answers = [LATE, lambda: go.wait(20) and SAID]
        self.assertIsNone(videoreader.info(self.path))
        with mock.patch.object(videoreader, "CHECK_S", 0), mock.patch.object(videoreader, "RETRY_S", 0):
            self.assertEqual([videoreader.info(self.path) for _ in range(5)], [None] * 5)
            self.assertFalse(go.is_set())
            go.set()
            self.until(lambda: videoreader.known_info(self.path))
            self.assertEqual(videoreader.info(self.path)["w"], 64)
        self.assertEqual((self.asked, videoreader.unanswered(self.path)), (2, False))

    def test_asked_again_for_an_export(self):
        self.answers = [LATE, SAID]
        self.assertIsNone(videoreader.info(self.path))
        self.assertEqual(videoreader.reask(self.path)["w"], 64)
        self.assertEqual((videoreader.info(self.path)["w"], videoreader.reask(self.path)["w"], self.asked), (64, 64, 2))

    def test_two_ask_and_one_ffprobe_runs(self):
        go = threading.Event()
        self.addCleanup(go.set)
        self.answers = [lambda: go.wait(20) and SAID]
        jobs = [self.begin(videoreader.info, self.path) for _ in range(4)]
        self.until(lambda: self.asked)
        go.set()
        for t, _out in jobs:
            t.join(20)
        self.assertEqual(([out[0]["w"] for _t, out in jobs], self.asked), ([64] * 4, 1))

    def test_an_export_waits_for_the_one_running_and_asks_then(self):
        """What began before it and does not answer is not its answer."""
        go = threading.Event()
        self.addCleanup(go.set)
        self.answers = [lambda: go.wait(20) and LATE, SAID]
        first, _ = self.begin(videoreader.info, self.path)
        self.until(lambda: self.asked)
        second, out = self.begin(videoreader.reask, self.path)
        time.sleep(0.1)
        self.assertEqual((self.asked, out), (1, []))
        go.set()
        first.join(20)
        second.join(20)
        self.assertEqual((out[0]["w"], self.asked), (64, 2))

    def test_an_export_while_it_is_asked_again(self):
        """The one in the background does not answer either, nor does the export's own: that is known then, not that the file cannot be read."""
        go = threading.Event()
        self.addCleanup(go.set)
        self.answers = [LATE, lambda: go.wait(20) and LATE, LATE]
        self.assertIsNone(videoreader.info(self.path))
        with mock.patch.object(videoreader, "CHECK_S", 0), mock.patch.object(videoreader, "RETRY_S", 0):
            videoreader.info(self.path)
            self.until(lambda: self.asked == 2)
        job, out = self.begin(videoreader.reask, self.path)
        self.until(lambda: self.path not in videoreader._info)
        go.set()
        job.join(20)
        self.assertEqual((out, self.asked, videoreader.unanswered(self.path)), ([None], 3, True))

    def test_what_comes_late_is_not_put_over_an_answer(self):
        go = threading.Event()
        self.addCleanup(go.set)
        self.answers = [lambda: go.wait(20) and LATE, SAID]
        first, out = self.begin(videoreader.info, self.path)
        self.until(lambda: self.asked)
        with open(self.path, "wb") as fh:                # (another file now: what runs asks about the one before)
            fh.write(b"new")
        self.assertEqual(videoreader.info(self.path)["w"], 64)
        go.set()
        first.join(20)
        with mock.patch.object(videoreader, "CHECK_S", 0):
            self.assertEqual((videoreader.info(self.path)["w"], self.asked), (64, 2))

    def test_what_breaks_lets_the_others_go(self):
        self.answers = [RuntimeError("no such thing"), SAID]
        with self.assertRaises(RuntimeError):
            videoreader.info(self.path)
        self.assertEqual(videoreader.info(self.path)["w"], 64)

    def test_the_check_before_an_export(self):
        """One that does not answer is one that cannot be read: no other question is put to it (that took a minute more)."""
        self.answers = [LATE, LATE, SAID]
        self.assertIsNone(videoreader.info(self.path))
        with mock.patch.object(library, "probe", side_effect=AssertionError("asked in another way")):
            self.assertFalse(unread._readable(self.path, "video"))
            self.assertTrue(unread._readable(self.path, "video"))

    def test_one_that_cannot_be_read_is_asked_about_once(self):
        self.answers = ["{}"]
        with mock.patch.object(videoreader, "CHECK_S", 0), mock.patch.object(videoreader, "RETRY_S", 0, create=True):
            self.assertEqual([videoreader.info(self.path) for _ in range(3)], [None] * 3)
        self.assertEqual((self.asked, videoreader.unanswered(self.path)), (1, False))


if __name__ == "__main__":
    unittest.main()
