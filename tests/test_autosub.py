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

    def test_timeline_times(self):
        clip = {"start_us": 10 * S, "duration_us": 2 * S, "speed": 2.0}
        out = autosub.timeline_times([(0, 2 * S, "a"), (2 * S, 3 * S, "b"), (5 * S, 6 * S, "c")], clip)
        self.assertEqual(out, [(10 * S, 11 * S, "a"), (11 * S, 11_500_000, "b")])

    def test_add_subtitles(self):
        p = proj()
        clips = edit.add_subtitles(p, [(0, S, "one"), (S, 2 * S, "two")])
        self.assertEqual([c["text"]["content"] for c in clips], ["one", "two"])
        tracks = {t["id"] for t in p["tracks"] if any(c in t["clips"] for c in clips)}
        self.assertEqual(len(tracks), 1)
        self.assertLess(clips[0]["transform"]["y"], 0)            # (y is up: the bottom of the picture)
        with self.assertRaises(edit.EditError):
            edit.add_subtitles(p, [])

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
            self.assertEqual(items[0][2], "你好")
            with open(fake + ".args", encoding="utf-8") as f:
                args = f.read()
                self.assertIn("--prompt 缺斤少兩", args)
                self.assertIn("--vad -vm", args)


if __name__ == "__main__":
    unittest.main()
