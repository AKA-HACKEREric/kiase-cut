"""tools/test_report.py --durations: the times that share the test files out over CI's shards, taken from CI's own reports."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import run_tests  # noqa: E402
import test_report  # noqa: E402


class DurationsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.times = os.path.join(self.dir, "test_durations.json")
        for name in ("test_a", "test_b", "test_c"):
            self.write(name + ".py", "")
        for what, value in (("TESTS", self.dir), ("DURATIONS", self.times)):
            patch = mock.patch.object(run_tests, what, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def results(self, name, **files):
        rows = [dict(name=n, status=s, secs=t) for n, (s, t) in files.items()]
        return self.write(name, json.dumps({"results": rows}))

    def update(self, *paths):
        with mock.patch("builtins.print"):
            self.assertEqual(test_report.main(["--durations", *paths]), 0)
        return run_tests.read_durations()

    def test_median_over_the_runs(self):
        runs = [self.results(f"r{i}.json", test_a=("ok", t)) for i, t in enumerate((10.04, 90, 12.26))]
        self.assertEqual(self.update(*runs), {"test_a": 12.3})

    def test_failed_and_hung_times_are_not_used(self):
        one = self.results("r1.json", test_a=("FAIL", 1), test_b=("hang", 600), test_c=("known", 7))
        two = self.results("r2.json", test_a=("ok-crash", 20), test_b=("ok", 30))
        self.assertEqual(self.update(one, two), {"test_a": 20, "test_b": 30, "test_c": 7})

    def test_other_files_keep_their_time_and_removed_ones_go(self):
        self.write("test_durations.json", json.dumps({"test_b": 5, "test_gone": 9}))
        got = self.update(self.results("r.json", test_a=("ok", 1), test_other_branch=("ok", 2)))
        self.assertEqual(got, {"test_a": 1, "test_b": 5})
        self.assertFalse(os.path.exists(self.times + ".tmp"))


if __name__ == "__main__":
    unittest.main()
