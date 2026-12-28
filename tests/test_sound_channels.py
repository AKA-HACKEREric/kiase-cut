"""What sound of more than two channels becomes in the mix: stereo at the levels MLT gives it (libswresample's own matrix, not turned down for
all channels to fit) - and mono and stereo sample for sample what they always were. (Skipped without ffmpeg.)"""
import math
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import numpy as np  # noqa: E402

from kiasecut import audiomix, build, normalize, soundfx, waveform  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from tests import test_export_yuv as yuv, test_sound_times as times  # noqa: E402

S, RATE = times.S, times.RATE
HALF, QUARTER = math.sqrt(0.5), 0.5
# what each channel gives (left, right), in the order they are in the file: worked out by hand from ITU-R BS.775's 3 dB, no LFE
LAYOUTS = {
    "3.0": [(1, 0), (0, 1), (HALF, HALF)],
    "4.0": [(1, 0), (0, 1), (HALF, HALF), (QUARTER, QUARTER)],
    "quad": [(1, 0), (0, 1), (HALF, 0), (0, HALF)],
    "5.0": [(1, 0), (0, 1), (HALF, HALF), (HALF, 0), (0, HALF)],
    "5.1": [(1, 0), (0, 1), (HALF, HALF), (0, 0), (HALF, 0), (0, HALF)],
    "5.1(side)": [(1, 0), (0, 1), (HALF, HALF), (0, 0), (HALF, 0), (0, HALF)],
    "7.1": [(1, 0), (0, 1), (HALF, HALF), (0, 0), (HALF, 0), (0, HALF), (HALF, 0), (0, HALF)],
}
TONES = [500, 700, 900, 1100, 1300, 1500, 1700, 1900]         # (a channel each)


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class ChannelTests(times.BaseTestCase):
    def tones(self, layout, amp, codec="pcm_s16le", ext="wav", seconds=2):
        path = os.path.join(self.dir, f"{layout}-{amp}-{codec}.{ext}")
        if not os.path.exists(path):
            n = {"mono": 1, "stereo": 2}.get(layout) or len(LAYOUTS[layout])
            each = "|".join(f"{amp}*sin(2*PI*{f}*t)" for f in TONES[:n])
            self.ffmpeg("-f", "lavfi", "-i", f"aevalsrc={each}:c={layout}:s={RATE}:d={seconds}", "-c:a", codec, path)
        return path

    @staticmethod
    def levels(pcm, amp, n):
        """[(left, right)]: how much of each of the n tones is in the sound, for one of amp."""
        a = np.asarray(pcm[RATE // 2:RATE // 2 + RATE], float) / 32768           # (a second: each tone is a bin of its own)
        spec = np.abs(np.fft.rfft(a, axis=0)) * 2 / RATE / amp
        return [tuple(spec[f]) for f in TONES[:n]]

    def assertLevels(self, got, want, near=0.01):
        self.assertLess(np.abs(np.array(got) - np.array(want, float)).max(), near, got)

    def test_each_layout(self):
        for layout, want in LAYOUTS.items():
            with self.subTest(layout):
                got = self.mixed(self.tones(layout, 0.1), [(0, 0, 2)], kind="audio")
                self.assertLevels(self.levels(got, 0.1, len(want)), want)

    def test_other_codecs(self):
        for codec, ext in (("ac3", "ac3"), ("flac", "flac"), ("aac", "m4a"), ("ac3", "vob"), ("ac3", "ts")):
            with self.subTest(ext):
                got = self.mixed(self.tones("5.1", 0.1, codec, ext), [(0, 0, 2)], kind="audio")
                self.assertLevels(self.levels(got, 0.1, 6), LAYOUTS["5.1"], 0.02)

    def test_loud_sound_turned_down_by_the_clip_is_not_clipped(self):
        """All channels loud together go past full scale: only what is still past it after the volume is cut off."""
        path, amp = self.tones("5.1", 0.9), 0.9
        proj = times.project_of(path, [(0, 0, 2)], "audio")
        proj["tracks"][0]["clips"][0]["volume"] = 0.25
        mix = audiomix.Mixer(tempfile.mkdtemp(dir=self.dir))
        mix.set_view(proj)
        mix.thread.join(60)
        got = np.concatenate([np.frombuffer(mix.mix(f, 25.0), np.int16).reshape(-1, 2) for f in range(50)])
        self.assertLevels(self.levels(got, amp * 0.25, 6), LAYOUTS["5.1"])

    def test_processed_sound(self):
        """With an effect the mix goes through soundgraph: the same levels."""
        path = self.tones("5.1", 0.1)
        proj = times.project_of(path, [(0, 0, 2)], "audio")
        proj["tracks"][0]["pan"] = 0.0
        view = dict(proj, meter_channels=True)
        mix = audiomix.Mixer(tempfile.mkdtemp(dir=self.dir))
        mix.set_view(view)
        self.assertIsNotNone(mix.engine)
        mix.thread.join(60)
        got = np.concatenate([np.frombuffer(mix.mix(f, 25.0), np.int16).reshape(-1, 2) for f in range(50)])
        self.assertLevels(self.levels(got, 0.1, 6), LAYOUTS["5.1"])
        self.assertFalse(soundfx.used(proj))

    def test_normalized(self):
        """標準化 measures the sound as it is heard."""
        path = self.tones("5.1", 0.1)
        for mode, target in (("peak", -6.0), ("lufs", -20.0)):
            with self.subTest(mode):
                proj = times.project_of(path, [(0, 0, 2)], "audio")
                clip = proj["tracks"][0]["clips"][0]
                clip.update(normalize=target, **({"normalize_mode": "lufs"} if mode == "lufs" else {}))
                mix = audiomix.Mixer(tempfile.mkdtemp(dir=self.dir))
                mix.set_view(proj)
                mix.thread.join(60)
                got = np.concatenate([np.frombuffer(mix.mix(f, 25.0), np.int16).reshape(-1, 2) for f in range(50)])
                is_ = 20 * math.log10(np.abs(got.astype(int)).max() / 32768) if mode == "peak" else normalize.loudness(got.astype(np.float32) / 32768)
                self.assertAlmostEqual(is_, target, delta=0.1)

    def test_the_waveform_is_as_loud_as_the_sound(self):
        path = self.tones("5.1", 0.1)
        heard = self.mixed(path, [(0, 0, 2)], kind="audio").astype(float).mean(axis=1) / 32768
        peaks, _start = waveform.Peaks(self.dir)._decode(path)
        self.assertAlmostEqual(float(peaks[:, 0].max()), heard.max(), delta=0.01)

    def test_mono_and_stereo_are_as_they_were(self):
        """Sample for sample what ffmpeg makes of them by itself, and nothing to multiply them by."""
        for layout in ("mono", "stereo"):
            for codec, ext in (("pcm_s16le", "wav"), ("aac", "mp4"), ("aac", "mkv"), ("libmp3lame", "mp3")):
                with self.subTest(layout, codec=codec):
                    path = self.tones(layout, 0.5, codec, ext)
                    self.assertEqual(build.sound_scale(path), 1.0)
                    lead = max(0.25, build.media_start(path))
                    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-ss", f"{lead:.6f}", "-t", "1.100000", "-i", path, "-map", "0:a:0", "-vn", "-f", "s16le",
                                          "-ac", "2", "-ar", str(RATE), "-"], capture_output=True, timeout=60).stdout
                    pcm, _offset = audiomix.decode(tempfile.mkdtemp(dir=self.dir), (path, S // 4, S, 0))
                    self.assertEqual(pcm.tobytes(), raw)

    @unittest.skipUnless(yuv.mlt_works(), "no MLT")
    def test_as_loud_as_mlt(self):
        from kiasecut.client import EngineClient
        for layout in ("mono", "stereo", *LAYOUTS):
            with self.subTest(layout):
                path, n = self.tones(layout, 0.1), {"mono": 1, "stereo": 2}.get(layout) or len(LAYOUTS[layout])
                proj, cache = times.project_of(path, [(0, 0, 2)], "audio"), tempfile.mkdtemp(dir=self.dir)
                xml, eng = build.build(proj, cache, os.path.join(cache, "e.mlt")), EngineClient(16, 16)
                try:
                    eng.export(xml, os.path.join(cache, "o.mp4"), lambda *_: None, threads=1, **{"in": 0, "out": 49})
                finally:
                    eng.close()
                raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", os.path.join(cache, "o.mp4"), "-vn", "-f", "s16le", "-ac", "2", "-ar", str(RATE), "-"],
                                     capture_output=True, timeout=60).stdout
                ours = self.levels(self.mixed(path, [(0, 0, 2)], kind="audio"), 0.1, n)
                self.assertLevels(ours, self.levels(np.frombuffer(raw, np.int16).reshape(-1, 2), 0.1, n))


if __name__ == "__main__":
    unittest.main()
