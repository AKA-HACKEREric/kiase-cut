"""What an export makes of the kinds of file phones and cameras write - 10-bit, BT.2020, whole range, larger than the project - with the MLT
engine there, as it is for most, and without: the colours are the file's own, computed here from the numbers put into it, and the first frame
after a cut is like the ones after it. (The engine gave that one once: a file larger than the project it makes smaller in another way, and
some versions of it show BT.2020 in the colours of BT.709 and a 10-bit file in whole range as noise.)
(Skipped without ffmpeg or OpenGL; a 10-bit kind ffmpeg cannot write here, without x265, is skipped and named.)"""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from kiasecut import videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from tests import test_export_yuv as yuv  # noqa: E402

W, H, FPS = yuv.W, yuv.H, yuv.FPS
KR_KB = {"bt709": (0.2126, 0.0722), "bt2020nc": (0.2627, 0.0593), "smpte170m": (0.299, 0.114)}
# 8 x 4 fields: greys, and colours no kind has to cut off
FIELDS = np.array([[(g, g, g) for g in (16, 40, 80, 120, 150, 180, 215, 240)],
                   [(200, 60, 60), (60, 200, 60), (60, 60, 200), (200, 200, 60), (60, 200, 200), (200, 60, 200), (220, 140, 90), (90, 140, 220)],
                   [(180, 30, 40), (40, 150, 30), (30, 40, 160), (230, 180, 150), (150, 100, 80), (100, 120, 60), (70, 90, 130), (120, 70, 110)],
                   [(100, 20, 20), (20, 90, 20), (20, 20, 100), (240, 220, 200), (200, 220, 240), (60, 50, 40), (40, 50, 60), (128, 100, 128)]], float) / 255
# name -> (matrix, bits, whole range, how many times the project's size, the transfer it says it has)
KINDS = {"8-bit BT.709": ("bt709", 8, False, 1, "bt709"),
         "8-bit BT.601": ("smpte170m", 8, False, 1, "smpte170m"),
         "8-bit whole range": ("bt709", 8, True, 1, "bt709"),
         "8-bit BT.2020": ("bt2020nc", 8, False, 1, "bt2020-10"),
         "10-bit BT.709": ("bt709", 10, False, 1, "bt709"),
         "10-bit whole range": ("bt709", 10, True, 1, "bt709"),
         "10-bit BT.2020": ("bt2020nc", 10, False, 1, "bt2020-10"),
         "10-bit BT.2020 HLG": ("bt2020nc", 10, False, 1, "arib-std-b67"),
         "10-bit BT.2020, twice the size": ("bt2020nc", 10, False, 2, "bt2020-10"),
         "8-bit, twice the size": ("bt709", 8, False, 2, "bt709")}


def coded(rgb, matrix, bits=8, full=False):
    """(Y, Cb, Cr) of the colours (0 .. 1), as numbers of so many bits."""
    kr, kb = KR_KB[matrix]
    r, g, b = np.moveaxis(rgb, -1, 0)
    y = kr * r + (1 - kr - kb) * g + kb * b
    cb, cr = (b - y) / (2 * (1 - kb)), (r - y) / (2 * (1 - kr))
    one, most = 1 << (bits - 8), (1 << bits) - 1
    if full:
        return tuple(np.rint(v) for v in (y * most, cb * most + 128 * one, cr * most + 128 * one))
    return tuple(np.rint(v) for v in ((16 + 219 * y) * one, (128 + 224 * cb) * one, (128 + 224 * cr) * one))


def file_of(cls, name):
    """A still of FIELDS as a second of video of that kind; None: ffmpeg cannot write it here."""
    matrix, bits, full, times, transfer = KINDS[name]
    w, h = W * times, H * times
    y, cb, cr = coded(FIELDS, matrix, bits, full)
    grow = lambda plane, pw, ph: np.kron(plane, np.ones((ph // 4, pw // 8))).astype(np.uint8 if bits == 8 else "<u2").tobytes()
    frame = grow(y, w, h) + grow(cb, w // 2, h // 2) + grow(cr, w // 2, h // 2)
    pix, path = "yuv420p" if bits == 8 else "yuv420p10le", os.path.join(cls.dir, name.replace(",", "") + ".mp4").replace("\\", "/")
    tags = f"setparams=colorspace={matrix}:color_primaries={'bt2020' if 'bt2020' in matrix else 'bt709'}:color_trc={transfer}:range={'pc' if full else 'tv'}"
    x = (["-c:v", "libx264", "-preset", "ultrafast", "-crf", "0"] if bits == 8 else
         ["-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "lossless=1:log-level=none"])
    r = subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pix, "-color_range", "pc" if full else "tv", "-s", f"{w}x{h}", "-r", str(FPS),
                        "-i", "-", "-vf", tags, *x, "-g", "10", "-pix_fmt", pix, path], input=frame * 30, capture_output=True, timeout=60)
    return path if r.returncode == 0 else None


class Colours:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kinds = {name: path for name in KINDS if (path := file_of(cls, name))}

    def middles(self, plane):
        """The values in the middle of each field, away from its edges: (4, 8, how many)."""
        h, w = plane.shape[0] // 4, plane.shape[1] // 8
        return np.array([[plane[i * h + h // 4:(i + 1) * h - h // 4, j * w + w // 4:(j + 1) * w - w // 4].ravel() for j in range(8)] for i in range(4)])

    def test_the_colours_of_each_kind(self):
        """Two pieces of it one after the other, the second from further back: 8 frames, all of the same picture, in the file's colours."""
        want = coded(FIELDS, "bt709")
        for name in KINDS:
            path = self.kinds.get(name)
            if path is None:
                with self.subTest(name):                 # (every ffmpeg the program works with has x264. Said by name: without x265 all of the 10-bit ones were gone, and nobody knew)
                    self.assertGreater(KINDS[name][1], 8, f"{name}: ffmpeg could not write it")
                    self.skipTest(f"not checked, this ffmpeg cannot write it: {name}")
                continue
            proj = self.project([self.clip(0, path, 0, 4, 12), self.clip(1, path, 4, 4, 3)])
            shots = yuv.planes(self.export(proj, 8)[0])
            self.assertEqual(len(shots), 8)
            with self.subTest(name):
                for i, (y, c) in enumerate(shots):
                    for plane, ideal, what in ((y, want[0], "Y"), (c[..., 0], want[1], "Cb"), (c[..., 1], want[2], "Cr")):
                        off = np.abs(self.middles(plane) - ideal[..., None]).max()
                        self.assertLessEqual(off, 2, f"frame {i}, {what}")
                    self.assertLessEqual(max(np.abs(y - shots[1][0]).max(), np.abs(c - shots[1][1]).max()), 1, f"frame {i}: another picture")

    def test_the_files_are_what_they_are_to_be(self):
        for name, path in self.kinds.items():
            matrix, bits, full, times, _transfer = KINDS[name]
            inf = videoreader.info(path)
            with self.subTest(name):
                self.assertEqual((inf["w"], inf["full"], "10" in inf["pix"]), (W * times, full, bits == 10))
                self.assertEqual(inf["space"], matrix)


class KindsTests(Colours, yuv.ExportCase):
    pass


@unittest.skipUnless(yuv.mlt_works(), "no MLT")
class KindsWithMltTests(Colours, yuv.ExportCase):
    MLT = True


# what test_export_yuv.py checks without the engine, with it
@unittest.skipUnless(yuv.mlt_works(), "no MLT")
class SamePicturesWithMltTests(yuv.SamePicturesTests):
    MLT = True


@unittest.skipUnless(yuv.mlt_works(), "no MLT")
class GreyWithMltTests(yuv.GreyTests):
    MLT = True


@unittest.skipUnless(yuv.mlt_works(), "no MLT")
class StreamsWithMltTests(yuv.StreamTests):
    MLT = True


if __name__ == "__main__":
    unittest.main()
