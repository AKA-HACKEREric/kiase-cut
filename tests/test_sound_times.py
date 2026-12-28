"""Where the sound of a file is heard, whatever time its container begins at (.mpg and .vob at half a second or anywhere, .ts at 1.4 s, an MKV
that was cut out of another): at the same moments as its pictures, by the file's own times - and sound that cannot be read is told.
Every file has a beep at each whole second of its picture, each second's of another pitch. (Skipped without ffmpeg.)"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import numpy as np  # noqa: E402

from kiasecut import audiomix, autosub, build, cli, project, renderexport, waveform  # noqa: E402
from kiasecut.build import find_ffmpeg, find_ffprobe  # noqa: E402

S, RATE, FPS, LONG = 1_000_000, audiomix.RATE, 25, 8
PICTURE = ["-f", "lavfi", "-i", f"testsrc2=s=160x90:r={FPS}:d={LONG}"]
BEEPS = ["-f", "lavfi", "-i", f"aevalsrc=0.5*sin(2*PI*(500+100*floor(t))*t)*lt(mod(t\\,1)\\,0.04):s=48000:d={LONG}:c=stereo"]
H264 = ["-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
MPEG2 = ["-c:v", "mpeg2video", "-b:v", "1M", "-g", "12", "-c:a", "ac3", "-b:a", "192k"]
KINDS = {"plain.mp4": H264, "plain.mkv": H264, "from100.mkv": [*H264, "-output_ts_offset", "100"], "from100.mp4": [*H264, "-output_ts_offset", "100"],
         "plain.mpg": MPEG2, "plain.vob": MPEG2, "from100.vob": [*MPEG2, "-output_ts_offset", "100"],
         "at44100.ts": [*H264, "-ar", "44100"], "plain.ts": H264, "plain.m2ts": H264, "wrapped.ts": [*H264, "-output_ts_offset", "95440"]}

# (these say that their AAC begins 21 ms before it is heard - the encoder's delay, which ffmpeg leaves out - and that is not made up for: half a picture)
NEAR = {"plain.mkv": 0.024, "from100.mkv": 0.024, "from100.mp4": 0.024}


def beeps(pcm, rate=RATE):
    """[(which second's beep, the time in seconds it begins)] in sound [n, channels]."""
    loud, out, i = np.abs(np.asarray(pcm, np.float32)).max(axis=1) > 2000, [], 0
    while True:
        there = np.flatnonzero(loud[i:])
        if not len(there):
            return out
        a = i + there[0]
        part = pcm[a:a + round(0.036 * rate), 0].astype(float)
        out.append((round((np.abs(np.fft.rfft(part * np.hanning(len(part)), rate)).argmax() - 500) / 100), a / rate))
        i = a + round(0.3 * rate)


def project_of(path, clips, kind="video"):
    """clips: [(start, source start, length)] in seconds."""
    clip = lambda i, at, src, long: {"id": f"c{i}", "type": kind, "start_us": round(at * S), "duration_us": round(long * S), "source_start_us": round(src * S),
                                     "volume": 1.0, "transform": {}, "media": {"path": path, "width": 160, "height": 90, "duration_us": 60 * S}}
    return {"width": 160, "height": 90, "fps": float(FPS), "duration_us": round(max(a + n for a, _s, n in clips) * S), "compounds": {},
            "tracks": [{"id": "t", "kind": kind, "name": "", "clips": [clip(i, *c) for i, c in enumerate(clips)]}]}


@unittest.skipUnless(find_ffmpeg(), "needs ffmpeg")
class SoundFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="kiasecut-sound-times-")
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)

    @classmethod
    def path(cls, name):
        path = os.path.join(cls.dir, name)
        if not os.path.exists(path):
            cls.make(name, path)
        return path

    @classmethod
    def make(cls, name, path):
        cls.ffmpeg(*PICTURE, *BEEPS, *KINDS[name], path)

    @staticmethod
    def ffmpeg(*args):
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", *args], check=True, timeout=120)

    @staticmethod
    def late(path):
        """How long after the file's own beginning its picture begins: its beeps are so late too."""
        said = json.loads(subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=start_time:format=start_time",
                                          "-of", "json", path], capture_output=True, text=True, timeout=60, check=True).stdout)
        return float(said["streams"][0]["start_time"]) - float(said["format"]["start_time"])

    def mixed(self, path, clips, mixer=None, kind="video"):
        proj = project_of(path, clips, kind)
        mix = mixer or audiomix.Mixer(tempfile.mkdtemp(dir=self.dir))
        mix.set_view(proj)
        while mix.thread is not None and mix.thread.is_alive():
            mix.thread.join(0.05)
        return np.concatenate([np.frombuffer(mix.mix(f, float(FPS)), np.int16).reshape(-1, 2) for f in range(round(proj["duration_us"] * FPS / S))])

    def assertBeeps(self, got, want, name=""):
        near = NEAR.get(name, 0.012)
        self.assertEqual([k for k, _t in got], [k for k, _t in want], got)
        self.assertEqual([(k, round(t, 3), round(w, 3)) for (k, t), (_k, w) in zip(got, want) if abs(t - w) > near], [], "heard at, should be at")


class SoundTimesTests(SoundFiles):
    def test_from_the_beginning(self):
        for name in KINDS:
            with self.subTest(name):
                path = self.path(name)
                late = self.late(path)
                self.assertBeeps(beeps(self.mixed(path, [(0, 0, 6)])), [(k, k + late) for k in range(6)], name)

    def test_cut(self):
        """Pieces from the middle, one before the other."""
        for name in KINDS:
            with self.subTest(name):
                path = self.path(name)
                late = self.late(path)
                self.assertBeeps(beeps(self.mixed(path, [(0, 4.5, 2), (2, 1.5, 2)])),
                                 [(5, 0.5 + late), (6, 1.5 + late), (2, 2.5 + late), (3, 3.5 + late)], name)

    def test_waveform_and_subtitles_agree(self):
        """What the timeline draws, and the times 自動字幕 goes by, are where the sound is heard."""
        for name in KINDS:
            with self.subTest(name):
                path = self.path(name)
                want = [(k, k + self.late(path)) for k in range(LONG)]
                peaks, start = waveform.Peaks(self.dir)._decode(path)
                top, _low = waveform.columns(peaks, start, 0, LONG, LONG * 1000)
                at = [i / 1000 for i in np.flatnonzero(np.diff((top > 0.06).astype(int), prepend=0) == 1) if not (top[max(0, i - 100):i] > 0.06).any()]
                self.assertEqual([round(t - w, 3) for t, (_k, w) in zip(at, want) if abs(t - w) > NEAR.get(name, 0.012)], [])
                self.assertEqual(len(at), LONG)
                pcm, start = autosub._decode(path, 0)
                self.assertBeeps([(k, t + start) for k, t in beeps(np.asarray(pcm)[:, None], autosub.RATE)], want, name)

    def test_sound_a_little_before_the_picture(self):
        """... in a file whose times are not from 0 on: what comes before the first picture is not lost, and the rest is not moved up."""
        for name in ("before.mkv", "before.ts"):
            for early in (0.063, 0.6):
                with self.subTest(name, early=early):
                    path = os.path.join(self.dir, f"{early} {name}")
                    self.ffmpeg("-itsoffset", str(early), *PICTURE, *BEEPS, *H264, "-output_ts_offset", "5", path)
                    late = self.late(path)
                    self.assertGreater(late, early - 0.03)
                    self.assertBeeps(beeps(self.mixed(path, [(0, 0, 5)])), [(k, k + late - early) for k in range(5)], "from100.mkv")
                    self.assertBeeps(beeps(self.mixed(path, [(0, 2.5, 2)])), [(k, k - 2.5 + late - early) for k in (3, 4)], "from100.mkv")

    def test_an_mp3s_delay_is_as_it_was(self):
        """A file of sound alone counts from its own time: the encoder delay an MP3 says stays."""
        path = os.path.join(self.dir, "a.mp3")
        self.ffmpeg(*BEEPS, "-c:a", "libmp3lame", path)
        start = float(subprocess.run([find_ffprobe(), "-v", "error", "-show_entries", "stream=start_time", "-of", "csv=p=0", path], capture_output=True,
                                     text=True, timeout=60).stdout)
        self.assertGreater(start, 0.01)
        self.assertEqual(audiomix.media_start(path, 0), start)

    def test_sound_kept_by_an_earlier_version_is_not_used(self):
        """It was read from another place of the file, or 5.1 turned down; an MP4's is as it was, and is still used."""
        import hashlib
        self.ffmpeg(*BEEPS, "-af", "aformat=channel_layouts=5.1", os.path.join(self.dir, "six.wav"))         # (its level is another now)
        for name, used in (("plain.vob", False), ("plain.mp4", True), ("six.wav", False)):
            with self.subTest(name):
                path, folder = self.path(name), tempfile.mkdtemp(dir=self.dir)
                key, st = (path, 0, 2 * S, 0), os.stat(path)
                old = os.path.join(folder, "audio", hashlib.sha1(repr((path, st.st_size, st.st_mtime)).encode()).hexdigest()[:16] + f"_0_{2 * S}.npy")
                os.makedirs(os.path.dirname(old))
                np.save(old, np.full((RATE * 2, 2), 7, np.int16))
                self.assertEqual(bool((audiomix.decode(folder, key)[0] == 7).all()), used)


class InterruptedTests(SoundFiles):
    """Recordings (.ts) with a hole in them: what comes after it is heard at the time the file gives it, as its pictures are shown."""

    @classmethod
    def make(cls, name, path):
        if name in KINDS:
            return super().make(name, path)
        whole = cls.path("plain.ts")
        if name == "hole.ts":                                # (reception lost: every kind of packet of a while is missing)
            with open(whole, "rb") as fh:
                data = fh.read()
            n = len(data) // 188
            with open(path, "wb") as fh:
                fh.write(data[:n * 42 // 100 * 188] + data[n * 60 // 100 * 188:])
        elif name == "long hole.ts":                         # (more than 10 s, which ffmpeg closes by itself unless it is told not to)
            parts = [os.path.join(cls.dir, p) for p in ("before.ts", "after.ts")]
            cls.ffmpeg(*PICTURE, *BEEPS, "-t", "4", *H264, parts[0])
            cls.ffmpeg(*PICTURE, *BEEPS, "-t", "4", *H264, "-output_ts_offset", "20", parts[1])
            with open(path, "wb") as fh:
                for p in parts:
                    with open(p, "rb") as part:
                        fh.write(part.read())
        elif name == "late sound.ts":
            cls.ffmpeg("-i", whole, "-itsoffset", "0.4", "-i", whole, "-map", "0:v", "-map", "1:a", "-c", "copy", path)
        else:                                                # "late picture.ts": the sound before the first picture is there too
            cls.ffmpeg("-itsoffset", "0.4", "-i", whole, "-i", whole, "-map", "0:v", "-map", "1:a", "-c", "copy", path)

    @staticmethod
    def holes(path):
        """[(from, to)] of the stretches without sound, by the packets' own times, from the file's beginning on."""
        said = json.loads(subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "a:0", "-show_entries", "packet=pts_time:format=start_time",
                                          "-of", "json", path], capture_output=True, text=True, timeout=60, check=True).stdout)
        times = sorted(float(p["pts_time"]) - float(said["format"]["start_time"]) for p in said["packets"])
        return [(a, b) for a, b in zip(times, times[1:]) if b - a > 0.05]

    @staticmethod
    def begins(path, stream):
        return float(subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", stream, "-show_entries", "stream=start_time", "-of", "json", path],
                                    capture_output=True, text=True, timeout=60, check=True).stdout.split('"start_time": "')[1].split('"')[0])

    def test_after_a_hole(self):
        path = self.path("hole.ts")
        late, ((lost, back),) = self.late(path), self.holes(path)
        self.assertGreater(back - lost, 0.5)
        heard = [k for k in range(LONG) if k + late + 0.05 < lost or k + late > back]
        self.assertLess(len(heard), LONG)
        for name, clips in (("whole", [(0, 0, LONG)]), ("cut", [(0, 0, 2), (2, 2, 3.5), (5.5, 5.5, 2.5)])):
            with self.subTest(name):
                self.assertBeeps(beeps(self.mixed(path, clips)), [(k, k + late) for k in heard])
        first = heard[-2]
        self.assertBeeps(beeps(self.mixed(path, [(0, first - 0.3, 1)])), [(first, 0.3 + late)])

    def test_after_a_long_hole(self):
        path = self.path("long hole.ts")
        late, again = self.late(path), self.begins(os.path.join(self.dir, "after.ts"), "v:0") - self.begins(path, "a:0")
        self.assertGreater(again, 19)
        self.assertBeeps(beeps(self.mixed(path, [(0, 0, 24)])), [(k, k + late) for k in range(4)] + [(k, k + again) for k in range(4)])
        self.assertBeeps(beeps(self.mixed(path, [(0, 10, 12)])), [(k, k - 10 + again) for k in range(2)])

    def test_filled_in_pieces(self):
        """A long sound heard while it is being filled (decode_progressive): the same samples as in one go, over the hole too."""
        path, got = self.path("hole.ts"), []
        whole = audiomix.decode(tempfile.mkdtemp(dir=self.dir), (path, 0, LONG * S, 0))[0]
        with mock.patch.object(audiomix, "SEG_S", 3):
            pcm, offset = audiomix.decode_progressive(tempfile.mkdtemp(dir=self.dir), (path, 0, LONG * S, 0), lambda *a: got.append(a), lambda: 0)
        self.assertEqual((len(got), offset), (1, 0))
        n = min(len(whole), len(pcm))
        self.assertLessEqual(np.abs(pcm[:n].astype(int) - whole[:n]).max(), 200)
        self.assertBeeps(beeps(pcm), beeps(whole))

    def test_one_of_them_begins_later(self):
        for name, sound in (("late sound.ts", 0.4), ("late picture.ts", 0.0)):
            with self.subTest(name):
                path = self.path(name)
                late = self.late(self.path("plain.ts")) + sound          # (that is where they were, before one of the two was moved)
                self.assertBeeps(beeps(self.mixed(path, [(0, 0, 6)])), [(k, k + late) for k in range(6)])

    def test_waveform_and_subtitles(self):
        path = self.path("hole.ts")
        want = beeps(self.mixed(path, [(0, 0, LONG)]))
        peaks, start = waveform.Peaks(self.dir)._decode(path)
        top, _low = waveform.columns(peaks, start, 0, LONG, LONG * 1000)
        self.assertEqual([k for k, t in want if top[round(t * 1000) + 2:round(t * 1000) + 30].min() < 0.06], [])
        pcm, start = autosub._decode(path, 0)
        self.assertBeeps([(k, t + start) for k, t in beeps(np.asarray(pcm)[:, None], autosub.RATE)], want)


class StopTests(SoundFiles):
    """Looking at a file before its sound is read is ended by 停止 as reading it is (a drive that does not answer)."""

    def test_each_program_is_ended(self):
        path, real, asked = self.path("plain.mp4"), subprocess.Popen, []
        hangs = lambda cmd, **kw: asked.append((os.path.basename(cmd[0]), real([sys.executable, "-c", "import time; time.sleep(60)"], **kw))) or asked[-1][1]
        for known in (False, True):                          # (ffprobe hangs; then ffmpeg, once the file is known)
            with self.subTest(known=known):
                asked.clear()
                build._sounds.pop((path, 0), None)
                if known:
                    build.sound_info(path)
                with mock.patch.object(build.subprocess, "Popen", hangs), self.assertRaises(autosub.Cancelled):
                    autosub._decode(path, 0, lambda: bool(asked))
                self.assertEqual([name.split(".")[0] for name, _p in asked], ["ffmpeg" if known else "ffprobe"])
                self.assertIsNotNone(asked[0][1].returncode)             # (it is gone)
                self.assertEqual((path, 0) in build._sounds, known)      # (and what was not found out is asked again)

    def test_one_that_does_not_answer(self):
        """Nobody stops it: it is given up after its time, and ended."""
        real, made = subprocess.Popen, []
        with mock.patch.object(build.subprocess, "Popen", lambda cmd, **kw: made.append(real([sys.executable, "-c", "import time; time.sleep(60)"], **kw)) or made[-1]):
            with self.assertRaises(subprocess.TimeoutExpired):
                build.run(["ffprobe"], timeout=0)
        self.assertIsNotNone(made[0].returncode)


class UnheardTests(SoundFiles):
    """Sound that cannot be read is silent, and it is said."""

    def broken(self, name="broken.wav"):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fh:
            fh.write(b"this is no sound" * 200)
        return path

    def test_said_once(self):
        path, said = self.broken(), io.StringIO()
        with contextlib.redirect_stderr(said):
            mix = audiomix.Mixer(tempfile.mkdtemp(dir=self.dir))
            for _ in range(2):
                self.assertFalse(self.mixed(path, [(0, 0, 1)], mix, "audio").any())
        self.assertEqual(list(mix.unheard), [path])
        self.assertEqual(said.getvalue().count("could not be read, it is silent"), 1)

    def test_a_stretch_ffmpeg_gives_nothing_of(self):
        """ffmpeg ends well and sends nothing, where the file says there is sound."""
        path = self.path("plain.vob")
        mix = audiomix.Mixer(tempfile.mkdtemp(dir=self.dir))
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(audiomix, "_decode_to_file", lambda cmd, dest, _t: (open(dest, "wb").close(), 0)[1]):
            self.mixed(path, [(0, 1, 2)], mix)
        self.assertEqual(list(mix.unheard), [path])

    def test_silence_that_is_right_is_not_said(self):
        """A video without sound, and a clip that goes on after its file's sound."""
        silent = os.path.join(self.dir, "silent.mp4")
        self.ffmpeg(*PICTURE, *H264[:-4], silent)
        mix = audiomix.Mixer(tempfile.mkdtemp(dir=self.dir))
        self.mixed(silent, [(0, 0, 1)], mix)
        self.mixed(self.path("plain.vob"), [(0, LONG + 1, 1)], mix)
        self.assertEqual(mix.unheard, {})

    def exported(self, clips, kind="video", path=None):
        """(what the renderer's export says, the exit code of `kiasecut render`, whether that left a file)."""
        proj = project_of(path, clips, kind)
        folder = tempfile.mkdtemp(dir=self.dir)
        with contextlib.redirect_stderr(io.StringIO()):
            said = renderexport.export(proj, os.path.join(folder, "a.wav"), (160, 90), 25.0, 0, 24, {}, cache_dir=folder, spec={"format": "wav"})["errors"]
            whole, kept, out = project.new(160, 90, 25.0), os.path.join(folder, "p.kiasecut.json"), os.path.join(folder, "b.wav")
            whole["tracks"][:] = json.loads(json.dumps(proj["tracks"]))
            project.refresh_duration(whole)
            project.save(whole, kept)
            code = cli.main(["render", kept, "--out", out, "--format", "wav"])
        return said, code, os.path.exists(out)

    def test_after_the_end_of_the_sound(self):
        """The picture goes on without it: silence that is right, whether the container says how long its sound is (MP4) or not (MKV, WebM)."""
        for name, coded in (("short.mkv", H264), ("short.webm", ["-c:v", "libvpx-vp9", "-cpu-used", "8", "-deadline", "realtime", "-c:a", "libopus"]),
                            ("short.mp4", H264), ("short.ts", H264), ("short.vob", MPEG2)):
            with self.subTest(name):
                path = os.path.join(self.dir, name)
                self.ffmpeg(*PICTURE, *BEEPS, "-af", "atrim=end=3", *coded, path)
                self.assertEqual(self.exported([(0, 3.6, 1)], path=path), ([], 0, True))

    def test_in_a_hole_of_the_sound(self):
        """It stops and begins again: a clip that lies in between is silent, by right."""
        for name in ("hole.mkv", "hole.mp4", "hole.mov", "hole.ts"):
            with self.subTest(name):
                path = os.path.join(self.dir, "inside " + name)
                self.ffmpeg(*PICTURE, *BEEPS, "-af", "aselect='lt(t,2)+gt(t,6)'", *H264, path)
                self.assertEqual(self.exported([(0, 3, 1)], path=path), ([], 0, True))

    def test_files_and_clips_without_sound(self):
        """No sound stream at all (also as a clip of sound: a file put in place of another), a silent one, a clip after the file's end."""
        silent, still = os.path.join(self.dir, "none.mkv"), os.path.join(self.dir, "zeros.mkv")
        self.ffmpeg(*PICTURE, *H264[:-4], silent)
        self.ffmpeg(*PICTURE, "-f", "lavfi", "-i", "anullsrc=d=8", *H264, still)
        for path, clips, kind in ((silent, [(0, 0, 1)], "video"), (silent, [(0, 0, 1)], "audio"), (still, [(0, 0, 1)], "video"), (still, [(0, LONG + 2, 1)], "video")):
            with self.subTest(path, clips=clips, kind=kind):
                self.assertEqual(self.exported(clips, kind=kind, path=path), ([], 0, True))

    def test_what_nobody_hears_is_not_said(self):
        """Sound that cannot be read, of a clip whose volume is 0 or that is not in the exported frames."""
        path = self.broken()
        self.assertEqual(self.exported([(0, 0, 1)], kind="audio", path=path)[0], ["讀不到聲音：broken.wav"])
        with contextlib.redirect_stderr(io.StringIO()):
            for clips, more in (([(0, 0, 1)], {"volume": 0.0}), ([(2, 0, 1)], {})):
                proj = project_of(path, clips, "audio")
                proj["tracks"][0]["clips"][0].update(more)
                r = renderexport.export(proj, os.path.join(self.dir, "o.wav"), (160, 90), 25.0, 0, 24, {}, cache_dir=tempfile.mkdtemp(dir=self.dir), spec={"format": "wav"})
                self.assertEqual(r["errors"], [])

    def test_stem_files_say_it(self):
        """The stem files made after an export through MLT have a mixer of their own."""
        path, said = self.broken(), []
        with contextlib.redirect_stderr(io.StringIO()):
            renderexport.stems(project_of(path, [(0, 0, 1)], "audio"), os.path.join(self.dir, "s.mp4"), 25.0, 0, 24, "wav", tempfile.mkdtemp(dir=self.dir), errors=said)
        self.assertEqual(said, ["讀不到聲音：broken.wav"])

    def test_an_export_says_it(self):
        path, out = self.broken(), os.path.join(self.dir, "o.wav")
        with contextlib.redirect_stderr(io.StringIO()):
            r = renderexport.export(project_of(path, [(0, 0, 1)], "audio"), out, (160, 90), 25.0, 0, 24, {}, cache_dir=tempfile.mkdtemp(dir=self.dir),
                                    spec={"format": "wav"})
        self.assertEqual(r["errors"], ["讀不到聲音：broken.wav"])


BaseTestCase = SoundFiles         # (for test_sound_channels.py; not run by itself: it has no tests)
del SoundFiles
if __name__ == "__main__":
    unittest.main()
