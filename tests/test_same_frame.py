"""Which picture a frame shows depends on the file alone, not on where the stream that reads it was started (videoreader.counted): two
exports of one project, the next clips' streams opened ahead or at the cut (short of memory), are the same to the last value. The files are
those that went wrong: an MKV's times (whole milliseconds) copied into an MP4, a variable rate, sound that begins before the picture.
(Skipped without ffmpeg; the exports without OpenGL.)"""
import json
import math
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from kiasecut import startsahead, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg, find_ffprobe  # noqa: E402
from tests import test_export_yuv as yuv  # noqa: E402

S, W, H = yuv.S, yuv.W, yuv.H
# pictures at a third of a 60th here and there, one shown for 17 frames, and a run at twice the rate
UNEVEN = "select='not(between(n,20,51))*if(lt(n,90),not(mod(n,2)),if(lt(n,120),1,not(mod(n,3))))'"


class Files(yuv.ExportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        run = lambda *a: subprocess.run([find_ffmpeg(), "-v", "error", "-y", *a], check=True, timeout=60)
        at = lambda name: os.path.join(cls.dir, name).replace("\\", "/")
        x264 = ["-c:v", "libx264", "-crf", "8", "-preset", "ultrafast", "-g", "15"]
        src = lambda rate, what="testsrc2": ["-f", "lavfi", "-i", f"{what}=size={W}x{H}:rate={rate}:duration=3"]
        look = f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{yuv.MARKED}"
        cls.files = {}
        for name, rate in (("remuxed", "30"), ("remuxed 29.97", "30000/1001")):
            run(*src(rate), "-vf", look, *x264, at("a.mkv"))
            cls.files[name] = at(name + ".mp4")
            run("-i", at("a.mkv"), "-c", "copy", cls.files[name])
        cls.files["variable"] = at("variable.mp4")
        run(*src("60"), "-vf", UNEVEN + "," + look, "-fps_mode", "vfr", *x264, "-bf", "2", cls.files["variable"])
        cls.files["variable, remuxed"] = at("variable2.mp4")
        run("-i", cls.files["variable"], "-c", "copy", at("b.mkv"))
        run("-i", at("b.mkv"), "-c", "copy", cls.files["variable, remuxed"])
        cls.files["late"] = at("late.mp4")                       # (its picture begins 0.11 s after its sound)
        run("-f", "lavfi", "-i", "sine=duration=3", "-itsoffset", "0.11", "-i", cls.files["variable"], "-map", "1:v", "-map", "0:a", "-c:v", "copy", "-c:a", "aac",
            cls.files["late"])


def pictures(path):
    """[(the time it begins at, in seconds from the beginning of the file, its bytes)] of all the file's pictures, as NV12."""
    said = json.loads(subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time:format=start_time", "-of", "json", path],
                                     capture_output=True, text=True, check=True, timeout=60).stdout)
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "nv12", "-"],
                         capture_output=True, check=True, timeout=60).stdout
    size = W * H * 3 // 2
    times = [float(f["pts_time"]) - float(said["format"]["start_time"]) for f in said["frames"]]
    assert len(times) * size == len(raw), (path, len(times), len(raw) / size)
    return [(t, raw[i * size:(i + 1) * size]) for i, t in enumerate(times)]


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class StreamTests(Files):
    def shown(self, path):
        """[which of the file's pictures is on its frame k]: the last one that begins before the middle of that frame."""
        inf, all_ = videoreader.info(path), pictures(path)
        n = math.ceil(all_[-1][0] * inf["fps"]) + 1
        last = lambda k: max((i for i, (t, _b) in enumerate(all_) if t * inf["fps"] < k + 0.5 - 1e-3), default=0)
        return inf, [last(k) for k in range(n)], {b: i for i, (_t, b) in enumerate(all_)}

    def test_every_frame_from_every_place(self):
        """A stream started at any frame of the file gives, there and for the next ones, the pictures those frames have."""
        for name, path in self.files.items():
            inf, want, number = self.shown(path)
            fmt = videoreader.yuv_format(inf)
            for first in [*range(0, 60, 7), *range(8, 30), len(want) - 2]:
                s = videoreader.Stream(path, round((first + 0.5) * S / inf["fps"]), W, H, inf["fps"], None, inf["matrix"], None, inf["codec"], fmt)
                try:
                    got = [number.get(bytes(s.read_to(i).data)) for i in range(min(20, len(want) - first))]
                finally:
                    s.close()
                with self.subTest(name, first=first):
                    self.assertEqual(got, want[first:first + len(got)])

    def test_the_files_are_what_they_are_to_be(self):
        """The times that went wrong are in them."""
        early = lambda name: [t for t, _b in pictures(self.files[name]) if 0 < math.ceil(t * 30) / 30 - t < 0.0006]
        self.assertGreater(len(early("remuxed")), 20)
        times = [t for t, _b in pictures(self.files["variable"])]
        self.assertGreater(max(b - a for a, b in zip(times, times[1:])), 0.5)
        self.assertGreater(pictures(self.files["late"])[0][0], 0.1)


class Either:
    """The project exported with the next streams opened ahead, and opened at the cut."""

    def cuts(self, path, fps):
        """A cut into the file every 8 frames, each at another place in it and never where a stream can read on; speed and 補格 too."""
        at = [1.45, 0.3, 1.1, 0.42, 0.9, 0.55, 1.8, 0.2]
        more = [{}, {}, {}, {}, {"speed": 0.5}, {"speed": 2.0}, {"speed": 0.4, "frame_interp": "blend"}, {}]
        return self.project([dict(self.clip(i, path, 8 * i, 8, **more[i]), source_start_us=round(t * S)) for i, t in enumerate(at)])

    def test_the_same_export(self):
        for name, path in self.files.items():
            proj = self.cuts(path, 30)
            ahead = yuv.planes(self.export(proj, 64, "out-ahead.mp4")[0])
            with mock.patch.object(startsahead.StartsAhead, "look", lambda *a, **k: None):
                late = yuv.planes(self.export(proj, 64, "out-late.mp4")[0])
            self.assertEqual((len(ahead), len(late)), (64, 64))
            with self.subTest(name):
                self.assertEqual([i for i, (a, b) in enumerate(zip(ahead, late)) if not all(np.array_equal(x, y) for x, y in zip(a, b))], [])


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class ExportTests(Either, Files):
    pass


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL and yuv.mlt_works(), "no MLT")
class WithMltTests(Either, Files):
    """With the engine there, which gave the first picture after each cut that no stream was opened for."""
    MLT = True


if __name__ == "__main__":
    unittest.main()
