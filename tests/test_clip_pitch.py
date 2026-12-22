"""A clip's 保持音高 and 目標長度: played twice as fast its 440 Hz stays 440 Hz (off: 880 Hz, as a
tape), and a length asked for sets the speed that gives it."""
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kiasecut import audiomix, build, edit, project, stretch  # noqa: E402
from test_edit import S  # noqa: E402

FFMPEG = build.find_ffmpeg()


def pitch(pcm):
    a = pcm.astype(np.float32).mean(axis=1)
    f = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    return np.argmax(f) * audiomix.RATE / len(a)


class StretchTests(unittest.TestCase):
    def test_all_at_once(self):
        t = np.arange(audiomix.RATE) / audiomix.RATE
        tone = (np.sin(2 * np.pi * 440 * t) * 10000).astype(np.int16)
        a = np.stack([tone, tone], axis=1)
        out = stretch.stretch_all(a, 2.0)
        self.assertEqual(len(out), audiomix.RATE // 2)
        self.assertAlmostEqual(pitch(out[2000:-2000]), 440, delta=8)


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class ClipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "a440.wav")
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                        "-ac", "2", "-c:a", "pcm_s16le", cls.path], check=True)

    def proj(self):
        c = {"id": "s", "type": "audio", "name": "x", "start_us": 0, "duration_us": 4 * S, "source_start_us": 0,
             "media": {"path": self.path, "duration_us": 4 * S}, "volume": 1.0}
        return project.link(dict(project.new(), tracks=[{"id": "a", "kind": "audio", "name": "a", "clips": [c]}]))

    def mixed(self, p):
        mix = audiomix.Mixer(self.dir)
        mix.set_view(p)
        mix.thread.join()
        return np.frombuffer(b"".join(mix.mix(f, 30) for f in range(5, 35)), np.int16).reshape(-1, 2)

    def test_keep_pitch(self):
        p = self.proj()
        edit.set_speed(p, "s", 2.0)
        self.assertAlmostEqual(pitch(self.mixed(p)), 880, delta=10)          # a tape
        edit.set_keep_pitch(p, "s", True)
        self.assertAlmostEqual(pitch(self.mixed(p)), 440, delta=10)          # its own pitch

    def test_target_length(self):
        p = self.proj()
        c = edit.set_duration_by_speed(p, "s", 1 * S)
        self.assertEqual((round(project.speed(c), 3), c["duration_us"]), (4.0, S))
        c = edit.set_duration_by_speed(p, "s", 2 * S)
        self.assertEqual((round(project.speed(c), 3), c["duration_us"]), (2.0, 2 * S))


class SpeedCurveTests(unittest.TestCase):
    def clip(self):
        c = {"id": "v", "type": "video", "name": "x", "start_us": 0, "duration_us": 4 * S, "source_start_us": S,
             "media": {"path": "x.mp4", "duration_us": 20 * S, "width": 10, "height": 10}, "transform": {},
             "volume": 1.0, "fade_in_us": S}
        p = project.new()
        p["tracks"] = [{"id": "t", "kind": "video", "name": "v", "clips": [c]}]
        project.link(p)
        return p, c

    def test_same_source_new_length(self):
        p, c = self.clip()
        edit.set_speed_curve(p, "v", [[0, 1], [0.5, 4], [1, 1]])
        self.assertAlmostEqual(project.source_time(c, 0), S)
        self.assertAlmostEqual(project.source_time(c, c["duration_us"]), 5 * S, delta=5)    # the same 4 s of it
        self.assertLess(c["duration_us"], 2 * S)                                             # mean above 2x
        self.assertAlmostEqual(project.speed(c), 4 * S / c["duration_us"], delta=1e-3)
        mid = project.source_time(c, c["duration_us"] / 2) - S
        self.assertAlmostEqual(mid, 2 * S, delta=S * 0.01)                                   # (symmetric)
        early = project.source_time(c, c["duration_us"] * 0.1) - S
        self.assertLess(early / (c["duration_us"] * 0.1), project.speed(c))                  # slow at the start
        self.assertLess(c["fade_in_us"], S)                                                  # stretched with it
        edit.set_speed_curve(p, "v", False)
        self.assertNotIn("speed_curve", c)
        self.assertAlmostEqual(project.speed(c), 4 * S / c["duration_us"], delta=1e-3)       # its mean, plain

    def test_points_cleaned(self):
        p, c = self.clip()
        edit.set_speed_curve(p, "v", [[0.2, 50], [0.6, 0.01]])
        self.assertEqual(c["speed_curve"]["points"], [[0.0, 10.0], [1.0, 0.1]])
        with self.assertRaises(edit.EditError):
            edit.set_speed_curve(p, "v", [[0.5, 1]])
        edit.set_speed(p, "v", 2.0)                                                          # a plain speed: off
        self.assertNotIn("speed_curve", c)


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class SpeedCurveSoundTests(ClipTests):
    def test_pitch_follows_the_curve(self):
        p = self.proj()
        edit.set_speed_curve(p, "s", [[0, 2], [1, 2]])                                       # flat 2x: a tape at 880
        self.assertAlmostEqual(pitch(self.mixed(p)), 880, delta=10)

    def test_keep_pitch_along_a_curve(self):
        """1x to 4x and back: with 保持音高 the note stays 440 Hz all the way, without it it rises with the speed."""
        p = self.proj()
        edit.set_keep_pitch(p, "s", True)
        c = edit.set_speed_curve(p, "s", [[0, 1], [0.5, 4], [1, 1]])
        self.assertTrue(c["keep_pitch"])                                                     # (a curve does not take it away)
        frames = int(c["duration_us"] / S * 30)
        for keep in (True, False):
            edit.set_keep_pitch(p, "s", keep)
            mix = audiomix.Mixer(self.dir)
            mix.set_view(p)
            mix.thread.join()
            out = np.frombuffer(b"".join(mix.mix(f, 30) for f in range(frames)), np.int16).reshape(-1, 2)
            mid = len(out) // 2
            got = [pitch(out[i - 3000:i + 3000]) for i in (4000, mid, len(out) - 5000)]
            if keep:
                for f in got:
                    self.assertAlmostEqual(f, 440, delta=12)
                self.assertGreater(np.abs(out[:480]).max(), 1000)                            # (it does not fade in)
            else:
                self.assertGreater(got[1], 1500)

    test_keep_pitch = test_target_length = None


class CurveStretchTests(unittest.TestCase):
    R = audiomix.RATE

    def clip(self, pts, reverse=False, dur=4 * S):
        c = {"id": "s", "type": "audio", "name": "x", "start_us": 0, "duration_us": dur, "source_start_us": 0,
             "media": {"path": "x.wav", "duration_us": dur}, "volume": 1.0, "keep_pitch": True}
        p = project.link(dict(project.new(), tracks=[{"id": "a", "kind": "audio", "name": "a", "clips": [c]}]))
        return p, edit.set_speed_curve(p, "s", pts, reverse=reverse)

    def middle(self, x, where):
        """The second round `where` that the sound of x there has its middle at."""
        i, w = int(where * self.R), int(0.1 * self.R)
        lo = max(0, i - w)
        a = np.abs(x[lo:i + w, 0].astype(float))
        return (lo + (a * np.arange(len(a))).sum() / a.sum()) / self.R

    def test_the_sound_stays_with_the_picture(self):
        """Beeps every half second of the source are heard where the curve shows those moments."""
        t = np.arange(4 * self.R) / self.R
        x = np.where((t % 0.5 > 0.2) & (t % 0.5 < 0.24), np.sin(2 * np.pi * 900 * t) * 12000, 0)
        pcm = np.stack([x, x], 1).astype(np.int16)
        _p, c = self.clip([[0, 1], [0.3, 2.5], [0.7, 0.5], [1, 1.5]])
        out, offset = audiomix.at_own_pitch(c, pcm, 0)
        self.assertEqual(offset, 0)
        ts = np.linspace(0, c["duration_us"], 20001)
        src = project.curve_source_offsets(c, ts) / S
        for beep in np.arange(0.22, 4.0, 0.5):
            at = ts[np.searchsorted(src, beep)] / S
            self.assertAlmostEqual(self.middle(out, at), at, delta=0.012, msg=beep)

    def test_silence_before_the_sound(self):
        """A file whose sound starts late (offset) is silent till then."""
        t = np.arange(3 * self.R) / self.R
        x = (np.sin(2 * np.pi * 440 * t) * 12000).astype(np.int16)
        _p, c = self.clip([[0, 1], [1, 1]])
        out, _o = audiomix.at_own_pitch(c, np.stack([x, x], 1), self.R)
        self.assertLess(np.abs(out[:int(0.96 * self.R)]).max(), 50)
        self.assertGreater(np.abs(out[int(1.05 * self.R):int(1.2 * self.R)]).max(), 9000)

    def test_backwards_is_played_as_a_tape(self):
        t = np.arange(4 * self.R) / self.R
        x = (np.sin(2 * np.pi * 440 * t) * 12000).astype(np.int16)
        _p, c = self.clip([[0, -2], [1, -2]], reverse=True)
        out, _o = audiomix.at_own_pitch(c, np.stack([x, x], 1), 0)
        self.assertAlmostEqual(pitch(out[4000:-4000]), 880, delta=10)
        _p, c = self.clip([[0, 1], [0.4, 1], [0.6, -1], [1, -1]], reverse=True)
        out, _o = audiomix.at_own_pitch(c, np.stack([x, x], 1), 0)
        step = np.abs(np.diff(out[:, 0].astype(float)))
        self.assertLess(step.max(), 1500)                                    # (no click where it turns: 440 Hz itself steps 690)

    def test_cut_clip_has_no_hole(self):
        t = np.arange(4 * self.R) / self.R
        x = (np.sin(2 * np.pi * 440 * t) * 12000).astype(np.int16)
        p, c = self.clip([[0, 1], [0.5, 4], [1, 1]])
        right = edit.split(p, "s", c["duration_us"] // 3)
        a = right["source_start_us"] * self.R // S
        out, _o = audiomix.at_own_pitch(right, np.stack([x, x], 1)[a:], 0)
        self.assertGreater(np.abs(out[:240]).max(), 9000)


if __name__ == "__main__":
    unittest.main()
