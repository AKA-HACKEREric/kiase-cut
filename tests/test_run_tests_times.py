"""tools/run_tests.py keeps each test's seconds in its report ("times"), and the output it shows stays as it was without them."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import run_tests  # noqa: E402

SAMPLE = '''import time
import unittest


class Two(unittest.TestCase):
    def test_slow(self):
        """With a first line of its own."""
        time.sleep(0.2)

    def test_wrong(self):
        self.assertEqual(1, 2)

    @unittest.skip("not here")
    def test_left_out(self):
        pass
'''

PYTEST = """.s                                                                       [100%]
============================= slowest durations ==============================
0.25s call     tests/test_x.py::test_one
0.10s setup    tests/test_x.py::test_one
0.00s teardown tests/test_x.py::test_one
0.01s call     tests/test_x.py::Group::test_two[a-1]
=========================== short test summary info ============================
SKIPPED [1] tests/test_x.py:9: no ffprobe
1 passed, 1 skipped in 0.36s
"""


class TimesTest(unittest.TestCase):
    @unittest.skipUnless(sys.version_info >= (3, 12), "unittest has no --durations before Python 3.12")
    def test_each_tests_seconds_are_kept(self):
        with tempfile.TemporaryDirectory() as root:
            tests = os.path.join(root, "tests")
            os.mkdir(tests)
            for name, code in (("__init__", ""), ("test_two_of_them", SAMPLE)):      # (a package: else the real tests/ is found)
                with open(os.path.join(tests, name + ".py"), "w", encoding="utf-8") as f:
                    f.write(code)
            with mock.patch.object(run_tests, "ROOT", root), mock.patch.object(run_tests, "TESTS", tests):
                res = run_tests.run_one("test_two_of_them", 60)
        self.assertEqual((res["status"], res["tests"], res["failed"]), ("FAIL", 3, ["Two.test_wrong"]))
        self.assertEqual([why for _, why in res["skipped"]], ["not here"])
        self.assertGreaterEqual(res["times"]["Two.test_slow"], 0.19)
        self.assertIn("Two.test_wrong", res["times"])
        self.assertNotIn("Slowest test durations", res["text"])
        self.assertIn("AssertionError: 1 != 2", run_tests.tail(res["text"], 12))       # (the failure is still at the end)

    def test_what_was_skipped_is_named(self):
        """The summary on GitHub lists it: a kind of file that cannot be made there was not checked, and nobody saw."""
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "test_skips.py"), "w", encoding="utf-8") as f:
                f.write("""import unittest
class T(unittest.TestCase):
    def test_a(self):
        self.skipTest("plain")
    def test_b(self):
        \'\'\'What it is about.\'\'\'
        self.skipTest("it isn't there")
    def test_c(self):
        for k in "xy":
            with self.subTest(k):
                if k == "y":
                    self.skipTest("one of two")
    def test_d(self):
        pass
""")
            said = subprocess.run([sys.executable, "-m", "unittest", "-v", "test_skips"], cwd=d, capture_output=True, text=True, timeout=60).stderr
        self.assertEqual(run_tests.skipped_tests(said), [("test_a", "plain"), ("test_b", "it isn't there"), ("test_c", "one of two")])

    def test_pytests_table(self):
        text, times = run_tests.take_times(PYTEST)
        self.assertEqual(times, {"test_one": 0.35, "Group.test_two[a-1]": 0.01})
        self.assertNotIn("slowest", text)
        self.assertIn("SKIPPED [1] tests/test_x.py:9: no ffprobe\n1 passed, 1 skipped", text)

    def test_output_without_a_table_is_left_alone(self):
        text = "Segmentation fault\n0.5s of sound\n"
        self.assertEqual(run_tests.take_times(text), (text, {}))


if __name__ == "__main__":
    unittest.main()
