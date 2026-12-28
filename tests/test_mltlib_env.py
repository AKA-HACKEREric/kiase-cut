"""The engine's environment: MLT modules it never uses are not loaded (mltlib.DENY)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiasecut import mltlib  # noqa: E402


class DenyTest(unittest.TestCase):
    def setUp(self):
        try:
            mltlib.locate()
        except FileNotFoundError:
            self.skipTest("no MLT")

    def test_ladspa_is_denied(self):
        e = mltlib.env({"PATH": os.environ.get("PATH", "")})
        self.assertIn("libmltladspa", e["MLT_REPOSITORY_DENY"].split(":"))

    def test_a_picture_of_any_size_is_read(self):
        """(Qt 6 has a limit, which MLT raises to 1 GB; the test that exports such a picture: test_mlt_unread)"""
        self.assertEqual(mltlib.env({"PATH": ""})["QT_IMAGEIO_MAXALLOC"], "0")
        self.assertEqual(mltlib.env({"PATH": "", "QT_IMAGEIO_MAXALLOC": "2048"})["QT_IMAGEIO_MAXALLOC"], "2048")

    def test_a_deny_list_of_ones_own_is_kept(self):
        e = mltlib.env({"PATH": os.environ.get("PATH", ""), "MLT_REPOSITORY_DENY": "libmltqt6:libmltladspa"})
        self.assertEqual(e["MLT_REPOSITORY_DENY"].split(":"), ["libmltqt6", "libmltladspa"])


if __name__ == "__main__":
    unittest.main()
