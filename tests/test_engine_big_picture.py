"""A video bigger than the engine client's shared buffer (4096 x 2160 against 3840 x 2160): the client makes a bigger buffer and
asks again, so a jump to such a clip shows its picture instead of an error and a black frame."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiasecut.build import find_ffmpeg  # noqa: E402
from kiasecut.client import EngineClient  # noqa: E402


def mlt_works():
    try:
        from kiasecut.mltlib import Mlt
        Mlt()
        return True
    except Exception:
        return False


@unittest.skipUnless(find_ffmpeg() and mlt_works(), "no ffmpeg or MLT")
class BigPicture(unittest.TestCase):
    def test_picture_bigger_than_the_buffer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "big.mp4")
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=1",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True)
            engine = EngineClient(64, 36)                                   # (a buffer far smaller than the picture)
            try:
                px, w, h = engine.media_frame(path, 200_000, 24, 640, 360)
                self.assertEqual((w, h, len(px)), (640, 360, 640 * 360 * 4))
                self.assertGreater(sum(px[::997]), 0)
                px, w, h = engine.media_frame(path, 500_000, 24, 640, 360)  # (the bigger buffer stays)
                self.assertEqual(len(px), 640 * 360 * 4)
            finally:
                engine.close()


if __name__ == "__main__":
    unittest.main()
