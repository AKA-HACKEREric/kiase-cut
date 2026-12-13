"""A copy of KiaseCut without the kiasedesign package (the installers, the AppImage, the APK): features.has_design() says
so, and the File menu's 匯入 KiaseDesign 設計檔 and a .kdesign dropped in are left alone."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import features  # noqa: E402


class NoDesign(unittest.TestCase):
    def tearDown(self):
        features._design = None

    def test_found_or_not(self):
        features._design = None
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertFalse(features.has_design())
        features._design = None
        with mock.patch("importlib.util.find_spec", return_value=object()):
            self.assertTrue(features.has_design())

    def test_missing_package_is_false_not_an_error(self):
        features._design = None
        with mock.patch("importlib.util.find_spec", side_effect=ValueError("kiasedesign.__spec__ is None")):
            self.assertFalse(features.has_design())

    def test_spec_of_the_installers_leaves_it_out(self):
        spec = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging", "kiasecut.spec"), encoding="utf-8").read()
        self.assertIn('"kiasedesign"', spec)


if __name__ == "__main__":
    unittest.main()
