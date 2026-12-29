"""Interlaced files (television, DVD, camcorders: two fields of different moments in each picture) are read without the comb that leaves on
everything that moves: the same picture for the same frame, whether it is played to, jumped to, opened ahead, read from a preview proxy or
exported, as many pictures as before at the same times - and files that are not interlaced are read exactly as they were.
What is right is worked out by reading a whole file once, front to back. (Skipped without ffmpeg or OpenGL.)"""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from kiasecut import framecount, gpu, proxies, scrub, startsahead, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg, find_ffprobe  # noqa: E402
from tests import test_export_yuv as yuv, test_same_frame as same  # noqa: E402

S, W, H = yuv.S, yuv.W, yuv.H
H264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-bf", "2", "-flags", "+ildct+ilme"]
MPEG2 = ["-c:v", "mpeg2video", "-q:v", "2", "-g", "12", "-bf", "2", "-flags", "+ildct+ilme"]
# name -> (file, which field comes first, how it is written)
KINDS = {"MP4": ("t.mp4", "tff", [*H264, "-x264-params", "tff=1:keyint=15"]), "MP4, bottom field first": ("b.mp4", "bff", [*H264, "-x264-params", "bff=1:keyint=15"]),
         "MP4, open GOP": ("o.mp4", "tff", [*H264, "-x264-params", "tff=1:keyint=15:open-gop=1"]), "MKV": ("t.mkv", "tff", [*H264, "-x264-params", "tff=1:keyint=15"]),
         "TS": ("t.ts", "tff", [*H264, "-x264-params", "tff=1:keyint=15"]), "VOB": ("t.vob", "tff", MPEG2), "MPEG-2 TS": ("m.ts", "tff", MPEG2),
         "ProRes": ("p.mov", "tff", ["-c:v", "prores_ks", "-flags", "+ildct", "-pix_fmt", "yuv422p10le"])}


def comb(y):
    """The share of the picture's points that are far from both the one above and the one below, on the same side: a comb."""
    y = y.astype(np.int16)
    a, b = y[1:-1] - y[:-2], y[1:-1] - y[2:]
    return float(((np.abs(a) > 25) & (np.abs(b) > 25) & (np.sign(a) == np.sign(b))).mean())


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class Interlaced(yuv.ExportCase):
    files, known = {}, {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.files, cls.known = {}, {}
        for name, (file, order, coded) in KINDS.items():
            cls.files[name] = path = os.path.join(cls.dir, file).replace("\\", "/")
            weave = "interleave_top" if order == "tff" else "interleave_bottom"
            subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate=50:duration=3", "-vf",
                            f"scroll=h=0.02,scale=out_color_matrix=bt709:out_range=tv,tinterlace={weave},setfield={order},format=yuv420p,{yuv.MARKED}", *coded, path],
                           check=True, timeout=120)

    def setUp(self):
        for known in (scrub._begins, scrub._times, scrub._varies, videoreader._ends, videoreader._info):
            self.assertTrue(same.wait_for(lambda: not scrub.busy()))
            known.clear()

    def readers(self, folder=None):
        r = videoreader.Readers(folder, preview=True)
        r.yuv = True
        self.addCleanup(r.close)
        return r

    def want(self, name):
        """The bytes (NV12, or for the ProRes RGBA) of every frame, from the whole file read once."""
        if name not in self.known:
            path = self.files[name]
            inf = videoreader.info(path)
            to = "format=nv12" if videoreader.yuv_format(inf) else f"scale={videoreader.TO_RGB}:in_color_matrix=auto,format=rgba"
            raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-an", "-vf", f"yadif=0:-1:0:threads=1,{to}", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                                 capture_output=True, check=True, timeout=120).stdout
            size = W * H * (3 if videoreader.yuv_format(inf) else 8) // 2
            self.known[name] = [raw[i:i + size] for i in range(0, len(raw), size)]
            self.assertEqual(len(self.known[name]), 75)
        return self.known[name]

    @staticmethod
    def bytes_of(img):
        return bytes(img.data) if isinstance(img, videoreader.YuvImage) else bytes(img.constBits()) if img is not None else None

    def wrong(self, name, got):
        """[(frame, what it is instead)] of the frames {k: picture} that are not the right one to the last value."""
        want = self.want(name)
        return [(k, want.index(b) if b in want else "none of them") for k, img in got.items() if (b := self.bytes_of(img)) != want[k]]

    @staticmethod
    def at(k):
        return round((k + 0.5) * S / 25)


class ReadTests(Interlaced):
    def test_known_with_one_question(self):
        """What the file is is said by the one ffprobe that is asked when a file is opened."""
        real, asked = subprocess.run, []
        for name, path in {**self.files, "progressive": self.colour}.items():
            asked.clear()
            with mock.patch.object(videoreader.subprocess, "run", lambda *a, **k: asked.append(a) or real(*a, **k)):
                self.assertEqual(videoreader.info(path)["interlaced"], name != "progressive", name)
            self.assertEqual(len(asked), 1)

    def test_no_comb(self):
        for name in KINDS:
            with self.subTest(name):
                img = self.readers().get(self.files[name], self.at(30), W, H)
                raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", self.files[name], "-vf", "select=eq(n\\,30),format=gray", "-frames:v", "1", "-f", "rawvideo", "-"],
                                     capture_output=True, check=True, timeout=60).stdout
                y = np.frombuffer(self.bytes_of(img), np.uint8)
                y = y[:W * H].reshape(H, W) if isinstance(img, videoreader.YuvImage) else y.reshape(H, W, 4)[..., 1]
                before = comb(np.frombuffer(raw, np.uint8).reshape(H, W))
                self.assertGreater(before, 0.02)
                self.assertLess(comb(y), before / 5)

    def test_from_the_front(self):
        """Every frame has its picture: as many as there are, at the same times."""
        for name in KINDS:
            with self.subTest(name):
                r = self.readers()
                self.assertEqual(self.wrong(name, {k: r.get(self.files[name], self.at(k), W, H) for k in range(75)}), [])

    def test_a_jump_to_every_place(self):
        """... which needs the picture before, that of another GOP where the place is a key frame. The MLT engine is not asked."""
        for name in KINDS:
            with self.subTest(name), mock.patch.object(videoreader, "ENGINE", True):
                got = {}
                for k in [*range(28, 50), 1, 2, 73, 74]:
                    r = self.readers()
                    got[k] = r.get(self.files[name], self.at(k), W, H)
                    if k < 74:
                        self.assertEqual(self.wrong(name, {k + 1: r.get(self.files[name], self.at(k + 1), W, H)}), [], f"after {k}")
                    r.close()
                self.assertEqual(self.wrong(name, got), [])

    def test_dragging(self):
        """While the playhead is dragged a key frame stands in, made from its own two fields alone: no comb, and hardly another picture."""
        for name in KINDS:
            path = self.files[name]
            scrub.times(path)
            self.assertTrue(same.wait_for(lambda: not scrub.busy()))
            for alone in (False, True):
                with self.subTest(name, alone=alone):
                    r = self.readers()
                    r.kept.set_limit(64 << 20)
                    with mock.patch.object(r, "_key", return_value=None) if alone else mock.patch.object(r, "keys", None):
                        img, exact = r.scrub(path, self.at(40), W, H)
                    self.assertFalse(exact)
                    key = round((scrub.before(path, self.at(40)) - videoreader.info(path)["late"]) * 25 / S)
                    here, there = (np.frombuffer(b, np.uint8).astype(np.int16) for b in (self.bytes_of(img), self.want(name)[key]))
                    self.assertLess(np.abs(here - there).mean(), 4)
                    if isinstance(img, videoreader.YuvImage):
                        self.assertLess(comb(here[:W * H].reshape(H, W)), 0.004)

    def test_the_card_does_not_decode_them(self):
        with mock.patch.object(gpu, "decode_on_gpu", return_value="cuda"):
            r = self.readers()
            self.assertFalse(r._card(self.files["MP4"], videoreader.info(self.files["MP4"]), W // 2))
            self.assertEqual(r._card(self.colour, videoreader.info(self.colour), W // 2), "cuda")


class ProxyTests(Interlaced):
    folder, made, differing = same.ProxyTests.folder, same.ProxyTests.made, None

    def setUp(self):
        super().setUp()
        same.ProxyTests.setUp(self)

    def test_no_comb_and_the_same_in_parts_and_whole(self):
        for name in ("MP4", "TS", "VOB", "MKV"):
            path = self.files[name]
            self.assertTrue(same.wait_for(lambda: videoreader.settled(path)))
            for whole in (False, True):
                with self.subTest(name, whole=whole):
                    proxies._wanted.clear()
                    with mock.patch.object(proxies, "_join", proxies._join if whole else lambda job: False):
                        self.made(name)
                    r, far = self.readers(self.folder(name)), []
                    for k in range(75):
                        self.assertTrue(r.through_proxy(path, W, H, self.at(k))[1], k)
                        got = np.frombuffer(r.get(path, self.at(k), W, H).data, np.uint8).astype(np.int16)
                        off = [np.abs(got - np.frombuffer(self.want(name)[j], np.uint8)).mean() for j in range(max(0, k - 1), min(75, k + 2))]
                        if off.index(min(off)) != min(k, 1) or off[min(k, 1)] > 6 or comb(got[:W * H].reshape(H, W)) > 0.004:
                            far.append((k, off))
                    self.assertEqual(far, [])

    def test_a_proxy_with_the_comb_in_it_is_not_read(self):
        inf = videoreader.info(self.files["MP4"])
        self.assertNotEqual(proxies.proxy_path("x", self.files["MP4"]), proxies.proxy_path("x", self.files["MP4"], interlaced=True))
        self.assertEqual(proxies.recipes(inf)[-1], (None, "libx264"))
        with mock.patch.object(gpu, "cuda", return_value=True):
            self.assertTrue(all(kind is None for kind, _enc in proxies.recipes(inf)))


class ExportTests(Interlaced):
    def test_cuts(self):
        """Cuts at key frames, beside them and in between, opened ahead or at the cut."""
        at = [30, 7, 45, 16, 61, 15, 0]
        for name in ("MP4", "TS", "VOB"):
            with self.subTest(name):
                path = self.files[name]
                clips = [dict(self.clip(i, path, 0, 1), start_us=round(i * 4 * S / 25), duration_us=round(4 * S / 25), source_start_us=round(k * S / 25)) for i, k in enumerate(at)]
                proj = self.project(clips)
                proj["fps"] = 25.0
                got = []
                for look in (startsahead.StartsAhead.look, lambda *a, **k: None):
                    with mock.patch.object(startsahead.StartsAhead, "look", look), mock.patch.object(yuv, "FPS", 25):
                        got.append(yuv.planes(self.export(proj, 28)[0]))
                self.assertEqual([len(g) for g in got], [28, 28])
                self.assertTrue(all(np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]) for a, b in zip(*got)))
                light = np.array([np.frombuffer(b, np.uint8)[:W * H] for b in self.want(name)]).astype(np.int16)
                for i, (y, _c) in enumerate(got[0]):
                    k = at[i // 4] + i % 4
                    off = np.abs(light[max(0, k - 1):k + 2] - y.reshape(-1)).mean(axis=1)
                    self.assertEqual((i, int(off.argmin()) + max(0, k - 1)), (i, k))
                    self.assertLess(off.min(), 1.5)
                    self.assertLess(comb(y.reshape(H, W)), 0.004)


class RuleTests(unittest.TestCase):
    def test_what_is_interlaced(self):
        said = lambda order, codec="h264", height=1080: framecount.interlaced({"field_order": order, "codec_name": codec, "height": height})
        self.assertEqual([said(o) for o in ("tt", "bb", "tb", "bt")], [True] * 4)
        self.assertEqual([said(o) for o in ("progressive", "unknown", None)], [False] * 3)
        self.assertEqual([said("unknown", "dvvideo", 576), said(None, "dvvideo", 1080), said("unknown", "dvvideo", 720), said("progressive", "dvvideo", 576)], [True, True, False, False])

    def test_others_are_read_as_they_were(self):
        """No filter more, and from the same place."""
        inf = {"w": 640, "h": 360, "turn": 0, "fps": 25.0, "start": 0, "unlisted": False, "interlaced": False, "matrix": "auto", "codec": "h264", "pix": "yuv420p"}
        with mock.patch.object(videoreader, "info", lambda p: inf):
            for first in (None, 0, 50):
                cmd = videoreader.Stream.command("a.mp4", 2 * S - 1, 640, 360, 25.0, first=first)
                self.assertEqual(cmd[cmd.index("-ss") + 1], "1.999999")
                self.assertNotRegex(" ".join(cmd), "yadif|estdif")
            with mock.patch.dict(inf, interlaced=True):
                cmd = videoreader.Stream.command("a.mp4", 2 * S - 1, 640, 360, 25.0, first=50)
                self.assertEqual(cmd[cmd.index("-ss") + 1], "1.679999")
                self.assertTrue(cmd[cmd.index("-vf") + 1].startswith("yadif=mode=send_frame"))
                # (key frames read by themselves have no neighbours to look at)
                cmd = videoreader.Stream.command("a.mp4", 2 * S - 1, 640, 360, 25.0)
                self.assertTrue(cmd[cmd.index("-vf") + 1].startswith("estdif="))
        plain = proxies.command("a.mp4", "o.mp4", 25.0, 540, "auto", start=8.0, frames=100)
        self.assertNotIn("yadif", " ".join(plain))
        self.assertEqual(plain[plain.index("-ss") + 1], "7.999998")
        part = proxies.command("a.mp4", "o.mp4", 25.0, 540, "auto", start=8.0, frames=100, early=320000)
        self.assertEqual(part[part.index("-ss") + 1], "7.679998")

    def test_ffmpeg_says_it(self):
        """The names the rule goes by are ffprobe's."""
        if not find_ffmpeg():
            self.skipTest("needs ffmpeg")
        said = subprocess.run([find_ffprobe(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=d=0.1", "-show_entries", "stream=field_order", "-of", "json"], capture_output=True,
                              text=True, timeout=60).stdout
        self.assertIn(json.loads(said)["streams"][0].get("field_order", "unknown"), ("progressive", "unknown"))


del Interlaced
if __name__ == "__main__":
    unittest.main()
