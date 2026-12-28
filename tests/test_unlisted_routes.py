"""The files of test_unlisted_files.py (.ts, .m2ts, .mpg, .vob) as the preview and an export ask for their pictures - a jump, playing on from
there, a clip whose stream is opened ahead, a project with cuts - with the MLT engine there and without: always the picture the file has at
that time.
(Skipped without ffmpeg or OpenGL; a kind ffmpeg cannot write here is skipped and named.)"""
import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from kiasecut import startsahead  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from tests import test_export_yuv as yuv, test_unlisted_files as files  # noqa: E402

S, W, H, KINDS = yuv.S, yuv.W, yuv.H, files.KINDS


class Routes:
    """As the preview and an export ask for pictures."""

    def test_a_jump(self):
        """What a jump shows, and the frames played from there. The engine is not asked: it goes to a key frame after the place."""
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                wrong = []
                for first in self.places(path, inf, len(want)):
                    r = self.readers()
                    got = [self.which(r.get(path, self.at(k, inf), W, H)) for k in range(first, min(first + 3, len(want)))]
                    r.close()
                    if got != want[first:first + 3]:
                        wrong.append((first, got, want[first:first + 3]))
                self.assertEqual(wrong, [], name)

    def test_opened_ahead(self):
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                wrong = []
                for first in self.places(path, inf, len(want)):
                    r, us = self.readers(), self.at(first, inf)
                    r.next_frame()
                    r.expect([(path, us, W, H)])
                    self.assertTrue(all(job.done.wait(30) and job.stream for job in r.opening.values()))
                    r.next_frame()
                    streams = [job.stream for job in r.opening.values()]
                    got = self.which(r.get(path, us, W, H))
                    self.assertEqual(r.streams, streams)
                    r.close()
                    if got != want[first]:
                        wrong.append((first, got, want[first]))
                self.assertEqual(wrong, [], name)

    def test_cuts_exported(self):
        """Each frame of an export of 8 cuts, the next streams opened ahead or at the cut."""
        at = [1.45, 0.3, 2.9, 0.42, 1.9, 0.55, 2.33, 0.2]
        proj = lambda path: self.project([dict(self.clip(i, path, 5 * i, 5), source_start_us=round(t * S)) for i, t in enumerate(at)])
        for name in KINDS:
            with self.subTest(name):
                path, inf, want, light = self.of(name)
                right = [want[math.floor((round(t * S) + round(i * S / 30)) * inf["fps"] / S + 1e-3)] for t in at for i in range(5)]
                ahead = yuv.planes(self.export(proj(path), 40, "ahead.mp4")[0])
                with mock.patch.object(startsahead.StartsAhead, "look", lambda *a, **k: None):
                    late = yuv.planes(self.export(proj(path), 40, "late.mp4")[0])
                self.assertEqual([self.nearest(y, light) for y, _c in ahead], right, name)
                self.assertEqual([i for i, (a, b) in enumerate(zip(ahead, late)) if not all(np.array_equal(x, y) for x, y in zip(a, b))], [], name)
                self.assertEqual(len(late), 40)


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class RouteTests(Routes, files.Unlisted):
    pass


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL and yuv.mlt_works(), "no MLT")
class RoutesWithMltTests(Routes, files.Unlisted):
    MLT = True


if __name__ == "__main__":
    unittest.main()
