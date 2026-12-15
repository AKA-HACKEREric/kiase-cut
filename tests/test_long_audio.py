"""A long recording (a 3 hour film is 2 GB of sound) is not held in memory: ffmpeg's sound goes to the cache file as it comes and
is read from there as it plays; the peaks of the waveform are found a piece at a time; a number nobody asked for (the peak of a clip
that is not normalized) is not found by reading all of it."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import audiomix, build, normalize, waveform  # noqa: E402

FFMPEG = build.find_ffmpeg()
US = 1_000_000


def tone(path, seconds=4.0):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}:sample_rate=44100",
                    "-ac", "2", path], check=True, timeout=60)
    return path


def raw(path, seconds):
    r = subprocess.run([FFMPEG, "-v", "error", "-t", f"{seconds + 0.1:.6f}", "-i", path, "-map", "0:a:0", "-vn", "-f", "s16le",
                        "-ac", "2", "-ar", "48000", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.int16).reshape(-1, 2)


class StreamedDecode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.file = tone(os.path.join(self.dir, "a.wav"))
        self.cache = os.path.join(self.dir, "cache")
        self.key = (self.file, 0, 3 * US, 0)

    def test_the_sound_is_what_ffmpeg_gives(self):
        pcm, offset = audiomix.decode(self.cache, self.key)
        want = raw(self.file, 3)
        self.assertEqual(offset, 0)
        self.assertEqual(pcm.shape, want.shape)
        self.assertTrue(np.array_equal(np.asarray(pcm), want))
        self.assertEqual([n for n in os.listdir(os.path.join(self.cache, "audio")) if n.endswith(".part")], [])

    def test_a_long_one_is_read_from_the_file_not_held(self):
        with mock.patch.object(audiomix, "KEEP_IN_RAM_BYTES", 1000):
            pcm, _ = audiomix.decode(self.cache, self.key)
            self.assertIsInstance(pcm, np.memmap)
            self.assertTrue(np.array_equal(np.asarray(pcm), raw(self.file, 3)))
            again, _ = audiomix.decode(self.cache, self.key)                   # (from the cache file: no ffmpeg)
            with mock.patch.object(audiomix.subprocess, "Popen", side_effect=AssertionError("ffmpeg started")):
                again, _ = audiomix.decode(self.cache, self.key)
            self.assertTrue(np.array_equal(np.asarray(again), np.asarray(pcm)))
            part, _ = audiomix.decode(self.cache, (self.file, 1 * US, 1 * US, 0))   # (inside it: a window of the file)
            self.assertTrue(np.array_equal(np.asarray(part[:48000]), np.asarray(pcm[48000:96000])))

    def test_memory_stays_a_piece(self):
        """No array of the whole sound is made: the biggest thing allocated while it is written is a piece of ffmpeg's output."""
        import tracemalloc
        long_ = tone(os.path.join(self.dir, "long.wav"), 60.0)               # 60 s: 11.5 MB of sound
        tracemalloc.start()
        try:
            with mock.patch.object(audiomix, "KEEP_IN_RAM_BYTES", 1000):         # (a long one: read from the file)
                audiomix.decode(self.cache, (long_, 0, 60 * US, 0))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 6 << 20)

    def test_a_failed_decode_leaves_no_half_written_file(self):
        with self.assertRaises(Exception):
            audiomix.decode(self.cache, (os.path.join(self.dir, "nothing.wav"), 0, 3 * US, 0))
        folder = os.path.join(self.cache, "audio")
        self.assertEqual(os.listdir(folder) if os.path.isdir(folder) else [], [])

    def test_a_cache_that_cannot_be_written_keeps_a_short_one_in_memory(self):
        with mock.patch.object(audiomix, "_decode_to_file", side_effect=OSError(28, "No space left on device")):
            pcm, _ = audiomix.decode(self.cache, self.key)
        self.assertTrue(np.array_equal(pcm, raw(self.file, 3)))
        with mock.patch.object(audiomix, "_decode_to_file", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                audiomix.decode(self.cache, (self.file, 0, 2 * 3600 * US, 0))   # (two hours: not in memory)

    def test_a_part_left_by_a_closed_run_goes(self):
        folder = os.path.join(self.cache, "audio")
        os.makedirs(folder)
        old, new = os.path.join(folder, "old.npy.part"), os.path.join(folder, "new.npy.part")
        for f in (old, new):
            open(f, "wb").write(b"x")
        os.utime(old, (time.time() - 3600,) * 2)
        audiomix.drop_stale_parts(folder)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))


class OtherLongReads(unittest.TestCase):
    def test_the_peak_a_piece_at_a_time(self):
        a = np.random.default_rng(1).integers(-20000, 20000, (9_000_000, 2)).astype(np.int16)
        a[5_000_003, 1] = -32768
        self.assertEqual(normalize.peak_of(a), 1.0)
        self.assertEqual(normalize.peak_of(a[:1000]), float(np.abs(a[:1000].astype(int)).max()) / 32768)
        self.assertEqual(normalize.peak_of(a[:0]), 0.0)

    def test_nobody_asked_for_the_peak_of_a_clip_that_is_not_normalized(self):
        class Boom:
            def __len__(self):
                raise AssertionError("read")

            def __getitem__(self, i):
                raise AssertionError("read")
        normalize.remember(("never-read.wav", 0, US, 0), Boom(), {"id": "c"})            # (no "normalize": not read)

    def test_the_peaks_are_the_same_found_in_pieces(self):
        with tempfile.TemporaryDirectory() as d:
            f = tone(os.path.join(d, "a.wav"), 7.3)
            pk = waveform.Peaks(os.path.join(d, "cache"))
            got, start = pk._decode(f)
            r = subprocess.run([FFMPEG, "-v", "error", "-i", f, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(waveform.RATE), "-f", "s16le", "-"],
                               capture_output=True, check=True)
            n = round(waveform.RATE * waveform.BIN_S)
            pcm = np.frombuffer(r.stdout, np.int16)
            pcm = pcm[: len(pcm) // n * n].reshape(-1, n)
            want = np.stack([pcm.max(axis=1), pcm.min(axis=1)], axis=1).astype(np.float32) / 32768.0
            self.assertTrue(np.array_equal(np.asarray(got), want))
            self.assertEqual(start, 0.0)
            again, _ = pk._decode(f)                                           # (from the cache file)
            self.assertTrue(np.array_equal(np.asarray(again), want))


class ReadAheadAfterAJump(unittest.TestCase):
    def test_a_jump_reads_ahead_and_going_on_does_not(self):
        mix = audiomix.Mixer(tempfile.mkdtemp())
        src = mock.Mock(win=(0, 10 ** 12), start_us=0, rate=1.0, offset=0, pitched=False, clip={"duration_us": 10 ** 9}, gain=1.0, xfade=None)
        src.pcm = np.zeros((3 * 48000, 2), np.int16)
        mix.sources = [src]
        asked = []
        with mock.patch.object(audiomix, "KEEP_IN_RAM_BYTES", 100), mock.patch.object(threading, "Thread") as th:
            th.side_effect = lambda target, daemon: asked.append(target) or mock.Mock(start=lambda: None, is_alive=lambda: False)
            mix.mix(300, 30)                      # a jump (the first)
            mix.mix(301, 30)                      # going on
            mix.mix(302, 30)
            self.assertEqual(len(asked), 1)
            mix.mix(900, 30)                      # another jump
            self.assertEqual(len(asked), 2)
            asked[0]()                            # reading ahead is harmless
            src.pcm = np.zeros((10, 2), np.int16)
            asked[1]()


if __name__ == "__main__":
    unittest.main()
