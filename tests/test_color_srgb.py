"""色彩管理: a picture whose file carries another colour profile (Display P3, Adobe RGB...) is drawn in sRGB - converted when
it is read (render.to_srgb, Mips) - and one in sRGB or with no profile is drawn as it is."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QColorSpace, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut import render  # noqa: E402

COLOUR = QColor(200, 90, 40)


def picture(path, space=None, size=(80, 60)):
    img = QImage(*size, QImage.Format_RGB32)
    img.fill(COLOUR)
    if space is not None:
        img.setColorSpace(QColorSpace(space))
    img.save(path)
    return path


class SrgbTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="srgb-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def colour(self, path, w=80, h=60):
        im = render.Mips(path).at(w, h)
        return im.pixelColor(im.width() // 2, im.height() // 2).getRgb()[:3]

    def test_a_display_p3_picture_is_converted(self):
        p3 = picture(os.path.join(self.dir, "p3.png"), QColorSpace.DisplayP3)
        want = QImage(1, 1, QImage.Format_RGB32)
        want.fill(COLOUR)
        want.setColorSpace(QColorSpace(QColorSpace.DisplayP3))
        want = want.convertedToColorSpace(QColorSpace(QColorSpace.SRgb)).pixelColor(0, 0).getRgb()[:3]
        got = self.colour(p3)
        self.assertNotEqual(got, COLOUR.getRgb()[:3])                  # (P3's orange is a louder one in sRGB)
        for a, b in zip(got, want):
            self.assertLessEqual(abs(a - b), 1)

    def test_srgb_and_no_profile_stay_as_they_are(self):
        for name, space in (("srgb.png", QColorSpace.SRgb), ("plain.png", None)):
            got = self.colour(picture(os.path.join(self.dir, name), space))
            self.assertEqual(got, COLOUR.getRgb()[:3], name)

    def test_a_shape_s_picture_fill_and_the_thumbnails_are_converted_too(self):
        from kiasecut import vector
        from kiasecut.ui import filepicker, library
        p3 = picture(os.path.join(self.dir, "p3.png"), QColorSpace.DisplayP3)
        want = self.colour(p3)
        brush = vector.paint_of({"fill_type": "image", "fill_image": p3, "color": "#ffffff"}, "fill", 80, 60)
        img = brush.textureImage()
        for got in (img.pixelColor(img.width() // 2, img.height() // 2).getRgb()[:3],
                    (lambda im: im.pixelColor(im.width() // 2, im.height() // 2).getRgb()[:3])(library.thumb_image(p3)),
                    (lambda im: im.pixelColor(im.width() // 2, im.height() // 2).getRgb()[:3])(filepicker.picture_of(p3))):
            for a, b in zip(got, want):
                self.assertLessEqual(abs(a - b), 2)

    def test_a_smaller_level_read_straight_is_converted_too(self):
        p3 = picture(os.path.join(self.dir, "p3.jpg"), QColorSpace.DisplayP3, size=(1024, 768))
        whole, small = self.colour(p3, 1024, 768), self.colour(p3, 100, 80)
        for a, b in zip(whole, small):
            self.assertLessEqual(abs(a - b), 3)
        self.assertNotEqual(small, COLOUR.getRgb()[:3])


if __name__ == "__main__":
    unittest.main()
