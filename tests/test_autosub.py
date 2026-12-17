"""自動字幕: SRT reading, timeline times, the words as text clips, and the whole way with a stand-in whisper-cli."""
import os
import stat
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kiasecut import autosub, edit  # noqa: E402
from test_edit import S, proj  # noqa: E402

SRT = "1\n00:00:00,500 --> 00:00:02,000\n你好\n\n2\n00:00:02,000 --> 00:00:04,250\nhello\nworld\n\n"


class AutoSub(unittest.TestCase):
    def test_srt_round_trip(self):
        items = autosub.parse_srt(SRT)
        self.assertEqual(items, [(500_000, 2_000_000, "你好"), (2_000_000, 4_250_000, "hello world")])
        self.assertEqual(autosub.parse_srt(autosub.to_srt(items)), items)
        self.assertEqual(autosub.parse_srt(autosub.to_vtt(items)), items)

    def test_group_lines(self):
        t = lambda a, b, w: (int(a * S), int(b * S), w)
        toks = [t(0, .3, "就"), t(.3, .6, "會"), t(.6, .9, "缺"), t(.9, 1.0, "，"), t(1.0, 1.3, "但"), t(1.3, 1.6, "是"),
                t(1.6, 1.7, "？"), t(3.0, 3.3, "好"), t(3.3, 3.5, " hello"), t(3.5, 3.7, " world")]
        self.assertEqual(autosub.group_lines(toks), [(0, 900_000, "就會缺"), (1_000_000, 1_600_000, "但是？"),
                                                     (3_000_000, 3_700_000, "好 hello world")])        # (a pause cut the last one off)
        long = [t(i * .1, i * .1 + .1, "字") for i in range(30)]
        self.assertEqual([len(w) for _, _, w in autosub.group_lines(long)], [20, 10])

    def test_mix_wav_puts_each_clip_where_it_stands(self):
        import wave
        import numpy as np
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "s.wav")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=6", "-ar", "16000", src], check=True)
            media = {"path": src, "duration_us": 6 * S}
            clips = [{"start_us": 10 * S, "duration_us": 2 * S, "source_start_us": 0, "media": media},
                     {"start_us": 14 * S, "duration_us": S, "source_start_us": 1 * S, "media": media, "speed": 2.0}]   # (2 s of source in 1 s)
            dst = os.path.join(tmp, "m.wav")
            t0 = autosub.mix_wav(clips, 0, dst)
            with wave.open(dst) as w:
                pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
            self.assertEqual(t0, 10 * S)
            self.assertEqual(len(pcm), 5 * 16000)                              # 10 s to 15 s
            loud = lambda a, b: np.abs(pcm[int(a * 16000):int(b * 16000)]).mean() > 1000
            self.assertTrue(loud(0, 2) and loud(4, 5))
            self.assertFalse(loud(2.2, 3.8))                                    # the gap is silent

    def test_add_subtitles(self):
        p = proj()
        clips = edit.add_subtitles(p, [(0, S, "one"), (S, 2 * S, "two")])
        self.assertEqual([c["text"]["content"] for c in clips], ["one", "two"])
        tracks = {t["id"] for t in p["tracks"] if any(c in t["clips"] for c in clips)}
        self.assertEqual(len(tracks), 1)
        self.assertLess(clips[0]["transform"]["y"], 0)            # (y is up: the bottom of the picture)
        with self.assertRaises(edit.EditError):
            edit.add_subtitles(p, [])

    @unittest.skipUnless(os.name == "nt", "Windows: whisper-cli reads its command line in the system's code page")
    def test_on_windows_the_arguments_go_through_a_file_the_prompt_as_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = os.path.join(tmp, "sound.args")
            wav = os.path.join(tmp, "sound.wav")
            prompt = autosub.TRADITIONAL + "缺斤少兩"
            cmd = autosub.windows_command(["whisper-cli", "-m", "C:\\m\\small.bin", "-f", wav, "-l", "zh", "--prompt", prompt], args)
            self.assertEqual(cmd, ["whisper-cli", "@" + autosub.windows_path(args)])
            with open(args, "rb") as f:
                lines = f.read().split(b"\n")
            self.assertEqual(lines[:2], [b"-m", b"C:\\m\\small.bin"])
            self.assertEqual(lines[lines.index(b"--prompt") + 1], prompt.encode("utf-8"))      # (not the code page's bytes)
            self.assertEqual(lines[lines.index(b"-f") + 1], autosub.windows_path(wav).encode("mbcs"))

    @unittest.skipUnless(os.name == "nt", "Windows: whisper-cli opens files by the system's code page")
    def test_on_windows_a_folder_the_code_page_cannot_write_gets_its_short_name(self):
        self.assertEqual(autosub.windows_path("C:\\plain\\sound.wav"), "C:\\plain\\sound.wav")
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "한국어 ñ ж")
            os.makedirs(folder)
            got = autosub.windows_path(os.path.join(folder, "sound.wav"))
            if got.startswith(folder):
                self.skipTest("this drive keeps no short (8.3) names")
            self.assertTrue(got.isascii() and got.endswith("sound.wav"))
            self.assertTrue(os.path.samefile(os.path.dirname(got), folder))

    @unittest.skipIf(os.name == "nt", "the stand-in whisper-cli is a shell script")
    def test_whole_way_with_stand_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "whisper-cli")
            with open(fake, "w") as f:
                f.write('#!/bin/sh\necho "$@" > "$0.args"\nwhile [ $# -gt 0 ]; do [ "$1" = "-of" ] && of="$2"; shift; done\n'
                        f'printf %b {SRT!r} > "$of.srt"\n'.replace("\\n", "\\n"))
            os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
            wav = os.path.join(tmp, "a.wav")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", wav], check=True)
            os.environ["KIASECUT_WHISPER"] = fake
            try:
                items = autosub.recognise(wav, "x.bin", "zh", prompt="缺斤少兩", vad=True)
            finally:
                del os.environ["KIASECUT_WHISPER"]
            self.assertTrue(items[0][2].startswith("你好"))
            with open(fake + ".args", encoding="utf-8") as f:
                args = f.read()
                self.assertIn("--prompt " + autosub.TRADITIONAL + "缺斤少兩", args)
                self.assertIn("--vad -vm", args)
                self.assertIn("-ml 1", args)


if __name__ == "__main__":
    unittest.main()
