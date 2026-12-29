"""Files that are not marked interlaced as a whole, with pictures that are, by themselves: a recording (.ts, .mpg) that goes from a progressive
programme to an interlaced one, the same copied into an MP4, an MKV whose header says progressive. Those pictures are read without their comb (test_interlaced.py),
the others as the file has them, to the bit, wherever they come from: played, jumped to, dragged, opened ahead, from a preview proxy, exported.
不去交錯 keeps the comb. Files without such pictures are read as they were, and give up nothing for it once that is known.
What is right is worked out by reading a whole file once, front to back. (Skipped without ffmpeg or OpenGL.)"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

import numpy as np  # noqa: E402

from kiasecut import build, client, fieldflags, framecount, gpu, proxies, scrub, upright, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg, find_ffprobe  # noqa: E402
from kiasecut.ui import waitend  # noqa: E402
from tests import test_export_yuv as yuv, test_interlaced as woven, test_same_frame as same  # noqa: E402

S, W, H = yuv.S, yuv.W, yuv.H
comb = woven.comb
kept = lambda path: upright.named(path, fields=True)
X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-bf", "2"]
FIELDS = ["-flags", "+ildct+ilme"]
MPEG2 = ["-c:v", "mpeg2video", "-q:v", "2", "-g", "12", "-bf", "2"]
SOURCE = ["-f", "lavfi", "-i", f"testsrc2=size={W}x{H}:rate=50:duration=2"]
LOOK = f"scroll=h=0.02,scale=out_color_matrix=bt709:out_range=tv,%s,format=yuv420p,{yuv.MARKED}"
WHOLE, WOVEN = LOOK % "fps=25", LOOK % "tinterlace=interleave_top,setfield=tff"
FIRST = 50                               # so many pictures are whole; as many interlaced ones follow
MIXED = ("TS", "TS, the header allows fields", "MPG", "MP4", "MKV that says progressive")
PLAIN = ("plain TS", "plain MPG", "plain MP4", "plain MP4 whose header allows fields", "plain MKV")


def ffmpeg(*args):
    subprocess.run([find_ffmpeg(), "-v", "fatal", "-y", *args], check=True, timeout=100)


def pictures(path, vf="null"):
    """The bytes (NV12) of all of the file's pictures, read once."""
    raw = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-an", "-vf", f"{vf},format=nv12", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                         capture_output=True, check=True, timeout=100).stdout
    size = W * H * 3 // 2
    return [raw[i:i + size] for i in range(0, len(raw), size)]


def flags(path):
    said = subprocess.run([find_ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=interlaced_frame", "-of", "csv=p=0", path],
                          capture_output=True, text=True, check=True, timeout=60).stdout
    return [line.startswith("1") for line in said.split()]


@unittest.skipUnless(find_ffmpeg() and yuv.HAVE_GL, "needs ffmpeg and OpenGL 3.3")
class Files(yuv.ExportCase):
    files, known = {}, {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not Files.files:
            Files.write()

    @classmethod
    def write(cls):
        folder = tempfile.mkdtemp().replace("\\", "/")
        unittest.addModuleCleanup(shutil.rmtree, folder, ignore_errors=True)
        at = lambda name: f"{folder}/{name}"

        def joined(name, *parts):
            """The parts one after the other, the times going on."""
            with open(at("list"), "w") as f:
                f.writelines(f"file '{part}'\n" for part in parts)
            ffmpeg("-f", "concat", "-i", at("list"), "-c", "copy", at(name))
            return at(name)

        ffmpeg(*SOURCE, "-vf", WHOLE, *X264, "-g", "15", at("whole.ts"))
        ffmpeg(*SOURCE, "-vf", WHOLE, *X264, "-x264-params", "fake-interlaced=1:keyint=15", at("allowed.ts"))
        ffmpeg(*SOURCE, "-vf", WOVEN, *X264, *FIELDS, "-x264-params", "tff=1:keyint=15", at("woven.ts"))
        ffmpeg(*SOURCE, "-vf", WHOLE, *MPEG2, at("whole.mpg"))
        ffmpeg(*SOURCE, "-vf", WOVEN, *MPEG2, *FIELDS, at("woven.mpg"))
        cls.files.update({"TS": joined("t.ts", "whole.ts", "woven.ts"), "TS, the header allows fields": joined("a.ts", "allowed.ts", "woven.ts"),
                          "MPG": joined("t.mpg", "whole.mpg", "woven.mpg"), "plain TS": at("whole.ts"), "plain MPG": at("whole.mpg")})
        for name, file, of, more in (("MP4", "t.mp4", "a.ts", []), ("MKV that says progressive", "p.mkv", "woven.ts", ["-field_order", "progressive"]),
                                     ("plain MP4", "whole.mp4", "whole.ts", []), ("plain MP4 whose header allows fields", "allowed.mp4", "allowed.ts", []),
                                     ("plain MKV", "whole.mkv", "whole.ts", [])):
            ffmpeg("-i", at(of), "-c", "copy", *more, at(file))
            cls.files[name] = at(file)

    def setUp(self):
        self.addCleanup(self.forget)
        self.forget()

    def forget(self):
        """As in a program just started."""
        self.assertTrue(same.wait_for(lambda: not scrub.busy() and not fieldflags.busy()))
        for known in (scrub._begins, scrub._times, scrub._varies, fieldflags._known, videoreader._ends, videoreader._info, videoreader._fields):
            known.clear()

    def settle(self, path, folder=None):
        self.assertTrue(same.wait_for(lambda: videoreader.settled(path, folder)))
        return videoreader.info(path)

    def readers(self, folder=None):
        r = videoreader.Readers(folder, preview=True)
        r.yuv = True
        self.addCleanup(r.close)
        return r

    @staticmethod
    def shown(name, those):
        """What each frame shows. (ffmpeg's MPEG-2 decoder drops the last picture before pictures of another kind begin: the one before is held.)"""
        return those[:FIRST - 1] + [those[FIRST - 2]] + those[FIRST - 1:] if name == "MPG" else those

    def itself(self, name):
        """The file's pictures as they are."""
        if (name, "itself") not in self.known:
            self.known[name, "itself"] = self.shown(name, pictures(self.files[name]))
        return self.known[name, "itself"]

    def want(self, name):
        """... those flagged interlaced without their comb."""
        if name not in self.known:
            flagged, own = self.shown(name, flags(self.files[name])), self.itself(name)
            made = self.shown(name, pictures(self.files[name], "yadif=0:-1:0:threads=1"))
            self.assertEqual(len(flagged), len(own))
            self.known[name] = [m if f else o for f, m, o in zip(flagged, made, own)]
        return self.known[name]

    def differ(self, want, got):
        """[(frame, which it is instead)] of the frames {k: picture} that are not that of want to the last value."""
        return [(k, want.index(b) if b in want else "none of them") for k, img in got.items() if (b := img and bytes(img.data)) != want[k]]

    @staticmethod
    def at(k):
        return round((k + 0.5) * S / 25)

    @staticmethod
    def light(nv12):
        return np.frombuffer(nv12, np.uint8)[:W * H].reshape(H, W)


class ReadTests(Files):
    def test_the_files_are_what_they_are_to_be(self):
        for name in MIXED:
            with self.subTest(name):
                own, right, flagged = self.itself(name), self.want(name), self.shown(name, flags(self.files[name]))
                n = 0 if "MKV" in name else FIRST
                self.assertEqual(flagged, [False] * n + [True] * FIRST)
                self.assertGreater(min(comb(self.light(p)) for p in own[n:]), 0.015)
                self.assertLess(max(comb(self.light(p)) for p in right[n:]), 0.004)
                self.assertFalse(videoreader.info(self.files[name])["interlaced"])
        for name in PLAIN:
            self.assertEqual((name, set(flags(self.files[name]))), (name, {False}))

    def test_what_is_known(self):
        """At once, with one question (of an MKV that is not marked, two): whether there may be such pictures. In the background: whether there are."""
        real, asked = subprocess.run, []
        for name, path in self.files.items():
            with self.subTest(name):
                asked.clear()
                with mock.patch.object(videoreader.subprocess, "run", lambda *a, **k: asked.append(a) or real(*a, **k)):
                    inf = videoreader.info(path)
                self.assertEqual(len(asked), 2 if "MKV" in name else 1)
                self.assertEqual(inf["mixed"], name not in ("plain MP4", "plain MKV"))
                self.assertNotIn("flagged", inf)
                self.assertEqual(self.settle(path).get("flagged"), name in MIXED if inf["mixed"] else None)

    def test_a_header_that_cannot_be_asked_for(self):
        """The file is read all the same, as one whose header says nothing; that is said."""
        path = self.files["plain MKV"]
        with mock.patch.object(videoreader, "_header_of", side_effect=subprocess.TimeoutExpired("ffprobe", 30)), mock.patch("sys.stderr") as said:
            inf = videoreader.info(path)
        self.assertEqual((inf["w"], inf["mixed"]), (W, False))
        self.assertIn(path, "".join(str(c) for c in said.write.call_args_list))

    def test_a_file_that_goes_away_while_it_is_asked_about(self):
        path = self.files["plain TS"]
        inf, real = videoreader.info(path), videoreader.info
        asked = []
        with mock.patch.object(videoreader, "info", lambda p: asked.append(p) or (inf if len(asked) == 1 else None)):
            self.assertIsNone(videoreader.settled(path))
        self.assertIs(videoreader.info, real)

    def test_the_first_jump_after_it_is_known(self):
        """... is the card's already."""
        path, seen = self.files["plain TS"], []
        r = self.readers()
        videoreader.info(path)
        videoreader.settled(path)
        self.assertTrue(same.wait_for(lambda: not scrub.busy() and not fieldflags.busy()))
        with mock.patch.object(r, "_start", lambda path, us, w, h, inf, yuv: seen.append(inf)):
            r.get(path, S, W, H)
        self.assertEqual(seen[0].get("flagged"), False)

    def test_from_the_front(self):
        for name in self.files:
            with self.subTest(name):
                r, want = self.readers(), self.want(name)
                self.assertEqual(self.differ(want, {k: r.get(self.files[name], self.at(k), W, H) for k in range(len(want))}), [])

    def test_from_every_place(self):
        """... before it is known whether the file has such pictures, and then. The MLT engine is not asked for one that has."""
        for name in self.files:
            for known in (False, True):
                with self.subTest(name, known=known), mock.patch.object(videoreader, "ENGINE", name in MIXED):
                    self.forget()
                    path, want, wrong = self.files[name], self.want(name), []
                    if known:
                        self.settle(path)
                    n = len(want)
                    for k in sorted({1, 14, 15, 24, 30, *range(n // 2 - 3, n // 2 + 18), n - 2}):
                        r = self.readers()
                        wrong += [(k, *w) for w in self.differ(want, {j: r.get(path, self.at(j), W, H) for j in (k, k + 1)})]
                        r.close()
                    self.assertEqual(wrong, [])

    def test_dragging(self):
        """The key frame that stands in: a whole one as it is, an interlaced one from its own two fields alone."""
        for name in self.files:
            path, want = self.files[name], self.want(name)
            inf = videoreader.info(path)
            scrub.times(path, None, inf["unlisted"])
            self.assertTrue(same.wait_for(lambda: not scrub.busy()))
            for k in (20, len(want) - 8):
                key = round((scrub.before(path, self.at(k)) - inf["late"]) * 25 / S)
                for alone in (False, True):
                    with self.subTest(name, k=k, alone=alone):
                        r = self.readers()
                        r.kept.set_limit(64 << 20)
                        with mock.patch.object(r, "_key", return_value=None) if alone else mock.patch.object(r, "keys", None):
                            img, exact = r.scrub(path, self.at(k), W, H)
                        self.assertFalse(exact)
                        if want[key] == self.itself(name)[key]:
                            self.assertEqual(self.differ(want, {key: img}), [])
                        else:
                            here, there = (self.light(b).astype(np.int16) for b in (bytes(img.data), want[key]))
                            self.assertLess(np.abs(here - there).mean(), 4)
                            self.assertLess(comb(here), 0.004)

    def test_opened_ahead(self):
        for name in ("TS", "MPG"):
            with self.subTest(name):
                r, path = self.readers(), self.files[name]
                r.next_frame()
                r.expect([(path, self.at(60), W, H)])
                self.assertTrue(same.wait_for(lambda: all(j.done.is_set() for j in r.opening.values())))
                r.next_frame()
                with mock.patch.object(r, "_start", side_effect=AssertionError("another stream")):
                    self.assertEqual(self.differ(self.want(name), {k: r.get(path, self.at(k), W, H) for k in (60, 61, 62)}), [])

    def test_comb_kept(self):
        """不去交錯: the file's own pictures, played, jumped to and dragged."""
        for name in MIXED:
            for known in (False, True):
                with self.subTest(name, known=known), mock.patch.object(videoreader, "ENGINE", True):
                    self.forget()
                    path, own = self.files[name], self.itself(name)
                    if known:
                        self.settle(path)
                    self.assertTrue(videoreader.info(kept(path))["fields"])
                    r = self.readers()
                    self.assertEqual(self.differ(own, {k: r.get(kept(path), self.at(k), W, H) for k in range(len(own))}), [])
                    for k in (len(own) - 45, len(own) - 20, len(own) - 5):
                        r = self.readers()
                        self.assertEqual(self.differ(own, {j: r.get(kept(path), self.at(j), W, H) for j in (k, k + 1)}), [])
            scrub.times(path, None, videoreader.info(path)["unlisted"])
            self.assertTrue(same.wait_for(lambda: not scrub.busy()))
            key = round((scrub.before(path, self.at(len(own) - 8)) - videoreader.info(path)["late"]) * 25 / S)
            r = self.readers()
            r.kept.set_limit(64 << 20)
            self.assertEqual(self.differ(own, {key: r.scrub(kept(path), self.at(len(own) - 8), W, H)[0]}), [], name)

    def test_the_card_and_the_engine(self):
        """They read a file that has no interlaced pictures as soon as that is known, one that cannot have any at once, and never one that has some."""
        for name, path in self.files.items():
            with self.subTest(name), mock.patch.object(gpu, "decode_on_gpu", return_value="cuda"), mock.patch.object(gpu, "cuda", return_value=True):
                self.forget()
                card = lambda: (bool(self.readers()._card(path, videoreader.info(path), W // 2)), proxies.recipes(videoreader.info(path))[0][0] is not None)
                h264 = "MPG" not in name                          # (the proxies' card takes no MPEG-2)
                self.assertEqual(card(), (True, True) if name in ("plain MP4", "plain MKV") else (False, False))
                self.settle(path)
                self.assertEqual(card(), (True, h264) if name in PLAIN else (False, False))
                self.assertEqual(self.readers()._even(path), name in PLAIN)

    def test_what_each_picture_is_made_with(self):
        """A key frame read by itself, for dragging: with its own fields alone, those near it in the file not being beside it. Others, a part of a
        proxy too: with the one before."""
        path = self.files["TS"]
        inf = self.settle(path)
        cmd = videoreader.Stream.command(path, 2 * S, W, H, 25.0)
        self.assertRegex(cmd[cmd.index("-vf") + 1], "estdif=[^,]*deint=interlaced")
        self.assertNotIn("yadif", " ".join(cmd))
        self.assertEqual(proxies.Job(path, "x.mp4", inf, H, (W, H)).early, S / 25)
        self.assertEqual(proxies.Job(self.files["plain TS"], "x.mp4", self.settle(self.files["plain TS"]), H, (W, H)).early, 0)

    def test_as_other_files_are_once_known(self):
        """A file without interlaced pictures is read from the same place as ever."""
        for name in ("plain TS", "plain MP4 whose header allows fields"):
            path, began = self.files[name], []
            ask = lambda: videoreader.Stream.command(path, 2 * S - 1, W, H, 25.0, first=30)
            for known in (False, True):
                if known:
                    self.settle(path)
                cmd = ask()
                self.assertIn("deint=interlaced", cmd[cmd.index("-vf") + 1])
                began.append(float(cmd[cmd.index("-ss") + 1]) if "-ss" in cmd else 0)
            plain = dict(videoreader.info(path), mixed=False)
            with mock.patch.object(videoreader, "info", lambda p: plain):
                cmd = ask()
            self.assertNotRegex(" ".join(cmd), "yadif|estdif")
            self.assertLess(began[0], began[1])
            self.assertEqual(began[1], float(cmd[cmd.index("-ss") + 1]))


class ProxyTests(Files):
    folder = same.ProxyTests.folder

    def setUp(self):
        super().setUp()
        same.ProxyTests.setUp(self)

    def made(self, path, folder):
        self.settle(upright.path_of(path), folder)
        proxies.request(folder, path, videoreader.info(path))
        self.assertTrue(same.wait_for(lambda: not proxies.busy()))

    def test_no_comb_and_the_same_in_parts_and_whole(self):
        for name in MIXED:
            path = self.files[name]
            for who, want in ((path, self.want(name)), (kept(path), self.itself(name))):
                for whole in (False, True):
                    with self.subTest(name, whole=whole, kept=who != path):
                        proxies._wanted.clear()
                        folder, far = self.folder(f"{name} {whole}"), []
                        with mock.patch.object(proxies, "_join", proxies._join if whole else lambda job: False):
                            self.made(who, folder)
                        r = self.readers(folder)
                        for k in range(len(want)):
                            self.assertTrue(r.through_proxy(who, W, H, self.at(k))[1], k)
                            got = bytes(r.get(who, self.at(k), W, H).data)
                            near = range(max(0, k - 1), min(len(want), k + 2))
                            off = [np.abs(np.frombuffer(got, np.uint8).astype(np.int16) - np.frombuffer(want[j], np.uint8)).mean() for j in near]
                            if off[near.index(k)] > min(off) or min(off) > 8 or (who == path and comb(self.light(got)) > 0.004):
                                far.append((k, off))
                        self.assertEqual(far, [])

    def test_only_those_that_change_are_made_again(self):
        """The name of a proxy is as it was, but where that had a comb in it."""
        for name, path in self.files.items():
            with self.subTest(name), mock.patch.object(proxies, "_work", lambda: None):
                inf = self.settle(path)
                out = proxies._ask(self.dir, path, inf)[1].out
                proxies._running[0] = False
                proxies._queue.clear()
                self.assertEqual(out == proxies.proxy_path(self.dir, path, 0, inf["uneven"], inf["unlisted"]), name in PLAIN)

    def test_a_plain_one_has_the_same_pictures(self):
        for name in ("plain TS", "plain MPG"):
            path, outs = self.files[name], []
            inf = self.settle(path)
            for said in (inf, dict(inf, mixed=False)):
                outs.append(os.path.join(self.dir, f"{len(outs)}.mp4"))
                job = proxies.Job(path, outs[-1], said, H, (W, H))
                subprocess.run(proxies.command(path, outs[-1], inf["fps"], H, inf["matrix"], 0.8, 20, unlisted=job.unlisted, early=job.early, comb=framecount.uncomb(said)),
                               check=True, timeout=60)
            self.assertEqual(*(pictures(out) for out in outs))


class ExportTests(Files):
    def cuts(self, path, at):
        clips = []
        for i, (k, on) in enumerate(at):
            c = dict(self.clip(i, path, 0, 1), start_us=round(i * 4 * S / 25), duration_us=round(4 * S / 25), source_start_us=round(k * S / 25))
            c["media"].update({"keep_fields": True} if on else {})
            clips.append(c)
        proj = self.project(clips)
        proj["fps"] = 25.0
        return proj

    def test_cuts(self):
        """Cuts in either part, at the change, and with 不去交錯."""
        for name in MIXED:
            n = len(self.want(name))
            at = [(30, False), (n - 50, False), (n - 49, False), (n - 20, True), (n - 20, False), (7, False), (n - 10, False), (n - 50, True)]
            with self.subTest(name), mock.patch.object(yuv, "FPS", 25):
                got = yuv.planes(self.export(self.cuts(self.files[name], at), 4 * len(at))[0])
                self.assertEqual(len(got), 4 * len(at))
                for i, (y, _c) in enumerate(got):
                    k, on = at[i // 4][0] + i % 4, at[i // 4][1]
                    sides = [np.abs(self.light(w[k]).astype(np.int16) - y).mean() for w in (self.want(name), self.itself(name))]
                    self.assertLess(sides[on], 3, (i, k, on))
                    if self.want(name)[k] != self.itself(name)[k]:
                        self.assertLess(sides[on], sides[not on], (i, k, on))
                        self.assertEqual(comb(y) < 0.004, not on, (i, k, on))


class RuleTests(unittest.TestCase):
    def test_which_files(self):
        said = lambda container="matroska,webm", **s: framecount.mixed({"codec_name": "h264", "pix_fmt": "yuv420p", "field_order": "progressive", **s}, container)
        self.assertEqual([said(), said("mpegts"), said("mpeg", codec_name="mpeg2video"), said(codec_name="mpeg2video"), said("mpegts", field_order="tt")],
                         [False, True, True, True, False])
        self.assertEqual([said("mpegts", codec_name=c) for c in ("hevc", "mpeg1video", "av1")], [False] * 3)
        self.assertEqual([said("mpegts", pix_fmt=p) for p in ("yuv422p10le", "yuvj420p", "gray10le", "yuva420p", None)], [True, True, False, False, False])

    def test_the_other_pictures_stay_as_they_are(self):
        """... to the bit, in the pixel formats the rule lets through."""
        if not find_ffmpeg():
            self.skipTest("needs ffmpeg")
        for pix in ("yuv420p", "yuv422p", "yuv444p", "yuv420p10le", "yuv422p10le"):
            for size in ("320x180", "640x90"):
                source = ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration=0.4,format={pix}"]
                sums = {subprocess.run([find_ffmpeg(), "-v", "error", *source, "-vf", vf + "null", "-f", "rawvideo", "-pix_fmt", pix, "-"], capture_output=True, check=True,
                                       timeout=60).stdout for vf in ("", framecount.uncomb({"mixed": True}), framecount.uncomb({"mixed": True}, True))}
                self.assertEqual((pix, len(sums)), (pix, 1))

    def test_the_header(self):
        """Read as x264 writes it, for every profile and kind of picture, cropped or with scaling lists; a broken one says nothing."""
        if not find_ffmpeg():
            self.skipTest("needs ffmpeg")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for pix, size, more in (("yuv420p", "320x180", ""), ("yuv420p", "322x184", ":cqm=jvt"), ("yuv422p10le", "320x192", ""), ("yuv444p", "320x180", ":cqm=jvt"),
                                ("yuv420p", "320x180", ":no-8x8dct=1:cabac=0")):
            for fields in (False, True):
                for ext in ("mp4", "mkv", "avi"):
                    path = os.path.join(folder, "a." + ext)
                    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration=0.2,format={pix}", "-c:v", "libx264", "-x264-params", f"fake-interlaced={int(fields)}{more}", path)
                    self.assertEqual((pix, size, more, ext, videoreader._probe(path)["mixed"]), (pix, size, more, ext, fields))
        for broken in ("", "\n00000000: 0164 001e                                ....\n", "\n00000000: 0000 0167 6400                           ...gd.\n", "nonsense"):
            self.assertFalse(framecount.in_fields(broken))


class LookTests(Files):
    def test_kept_between_runs(self):
        for name in ("TS", "plain TS"):
            path, folder = self.files[name], tempfile.mkdtemp(dir=self.dir)
            self.settle(path, folder)
            self.forget()
            with mock.patch.object(fieldflags, "look", side_effect=AssertionError("looked through again")):
                self.assertEqual(self.settle(path, folder)["flagged"], name == "TS")

    def copy(self, of="plain TS"):
        path = os.path.join(tempfile.mkdtemp(dir=self.dir), "copy.ts")
        shutil.copy(self.files[of], path)
        os.utime(path, (1e9, 1e9))                       # (nobody writes to it)
        return path

    def grow(self, path):
        with open(path, "ab") as f:
            f.write(bytes(188))

    def test_a_file_that_is_still_being_written(self):
        """It waits once in the queue, whatever it has become, is not looked through before nobody writes to it any more, and then once."""
        path, looks = self.copy(), []
        with mock.patch.object(fieldflags, "QUIET_S", 1e9, create=True), mock.patch.object(fieldflags, "look", lambda p, *a: looks.append(upright.stamp(p)) or False):
            with mock.patch.object(fieldflags.threading, "Thread"):          # (the worker does not come to it yet)
                for _ in range(20):
                    self.grow(path)
                    self.assertIsNone(fieldflags.flagged(path))
            waiting = len(fieldflags._queue)
            fieldflags._running[0] = False
            self.grow(path)
            self.assertIsNone(fieldflags.flagged(path))
            other = self.copy()                                              # (one that is not written to does not wait for it)
            self.assertTrue(same.wait_for(lambda: fieldflags.flagged(other) is False))
            early = [s for s in looks if s != upright.stamp(other)]
            with mock.patch.object(fieldflags, "QUIET_S", 0, create=True):
                self.assertTrue(same.wait_for(lambda: fieldflags.flagged(path) is False and not fieldflags.busy()))
        self.assertEqual((waiting, early), (1, []))
        self.assertEqual([s for s in looks if s != upright.stamp(other)], [upright.stamp(path)])

    def test_a_file_that_changes_while_it_is_looked_through(self):
        """What was found out by then is not kept, and it is looked through again: after a longer rest."""
        path, looks = self.copy(), []

        def look(p, *a):
            looks.append(upright.stamp(p))
            if len(looks) < 3:
                self.grow(p)
            return len(looks) < 3
        with mock.patch.object(fieldflags, "QUIET_S", 0, create=True), mock.patch.object(fieldflags, "look", look):
            fieldflags.flagged(path)
            self.assertTrue(same.wait_for(lambda: not fieldflags.busy()))
        self.assertIs(fieldflags.flagged(path), False)
        self.assertEqual((len(looks), list(fieldflags._known)), (3, [(path, upright.stamp(path))]))
        self.assertEqual([fieldflags.Job(path, None, None, stops).rest() for stops in (0, 1, 2, 99)],
                         [fieldflags.QUIET_S, 2 * fieldflags.QUIET_S, 4 * fieldflags.QUIET_S, fieldflags.QUIET_MOST_S])

    def test_a_file_that_was_away_for_a_moment(self):
        """Nothing is known of it from that: it is looked through when it is there again."""
        path = self.copy()

        def look(p, *a):
            os.rename(p, p + ".away")
        with mock.patch.object(fieldflags, "look", look), mock.patch("sys.stderr") as said:
            fieldflags.flagged(path)
            self.assertTrue(same.wait_for(lambda: not fieldflags.busy()))
        self.assertEqual((fieldflags._known, said.write.call_args_list), ({}, []))
        self.assertIsNone(fieldflags.flagged(path))
        os.rename(path + ".away", path)
        self.assertTrue(same.wait_for(lambda: fieldflags.flagged(path) is False))

    def silent(self):
        """A program in place of ffmpeg that says nothing and does not end."""
        path = os.path.join(tempfile.mkdtemp(dir=self.dir), "ffmpeg")
        with open(path, "w") as f:
            f.write("#!/bin/sh\nexec sleep 100\n")
        os.chmod(path, 0o755)
        return path

    @unittest.skipIf(sys.platform == "win32", "a shell's program")
    def test_the_program_is_ended_when_the_file_changes(self):
        path = self.copy()
        with mock.patch.object(fieldflags, "find_ffmpeg", return_value=self.silent()), mock.patch.object(fieldflags, "QUIET_S", 0):
            fieldflags.flagged(path)
            self.assertTrue(same.wait_for(lambda: fieldflags._child[0] is not None))
            proc = fieldflags._child[0]
            self.addCleanup(proc.kill)
            os.rename(path, path + ".away")
            self.assertTrue(same.wait_for(lambda: proc.poll() is not None and not fieldflags.busy()))
        self.assertEqual(fieldflags._known, {})

    @staticmethod
    def rest(on):
        """Nothing is played or exported (on), or a video is exported."""
        proxies.hold(not on)
        proxies._active[0] = 0.0

    def test_not_in_the_way_of_playing_or_an_export(self):
        """No file is begun meanwhile; what an earlier run found out is known all the same."""
        path, known, folder, looks = self.copy(), self.copy(), tempfile.mkdtemp(dir=self.dir), []
        fieldflags._save(fieldflags._file(folder, known), False)
        self.addCleanup(self.rest, True)
        self.rest(False)
        with mock.patch.object(fieldflags, "look", lambda p, *a: looks.append(p) or False):
            fieldflags.flagged(path, folder)
            self.assertTrue(same.wait_for(lambda: fieldflags.flagged(known, folder) is False))
            self.assertEqual(looks, [])
            self.rest(True)
            self.assertTrue(same.wait_for(lambda: fieldflags.flagged(path, folder) is False))
        self.assertEqual(looks, [path])

    @unittest.skipUnless(sys.platform.startswith("linux"), "how a process is, is read in /proc")
    def test_the_one_at_work_is_stopped_meanwhile(self):
        """... which does not count as saying nothing."""
        def state():
            with open(f"/proc/{proc.pid}/stat") as f:
                return f.read().rpartition(")")[2].split()[0]
        self.addCleanup(self.rest, True)
        self.rest(True)
        with mock.patch.object(fieldflags, "find_ffmpeg", return_value=self.silent()):
            fieldflags.flagged(self.copy())
            self.assertTrue(same.wait_for(lambda: fieldflags._child[0] is not None))
            proc = fieldflags._child[0]
            self.addCleanup(proc.kill)
            self.rest(False)
            self.assertTrue(same.wait_for(lambda: state() == "T"))
            with mock.patch.object(fieldflags, "SILENT_S", 0, create=True), mock.patch("sys.stderr"):
                self.assertFalse(same.wait_for(lambda: proc.poll() is not None, 0.5))
                self.rest(True)
                self.assertTrue(same.wait_for(lambda: proc.poll() is not None and not fieldflags.busy()))

    @unittest.skipIf(sys.platform == "win32", "a shell's program")
    def test_a_file_that_does_not_answer(self):
        """The next one has its turn when nothing was heard of it for a while."""
        path, other, real = self.copy(), self.copy(), fieldflags.look
        silent = self.silent()

        def look(p, *a):
            with mock.patch.object(fieldflags, "find_ffmpeg", (lambda: silent) if p == path else find_ffmpeg), \
                    mock.patch.object(fieldflags, "SILENT_S", 0 if p == path else 100, create=True):
                return real(p, *a)
        with mock.patch.object(fieldflags, "look", look), mock.patch("sys.stderr"):
            fieldflags.flagged(path)
            fieldflags.flagged(other)
            self.assertTrue(same.wait_for(lambda: fieldflags.flagged(other) is False))
        self.assertIs(fieldflags.flagged(path), True)

    @unittest.skipIf(sys.platform == "win32", "a shell's program")
    def test_the_program_ends_meanwhile(self):
        """Nothing is said of the file, and nothing is known of it."""
        self.addCleanup(fieldflags._closed.clear)
        with mock.patch.object(fieldflags, "find_ffmpeg", return_value=self.silent()), mock.patch("sys.stderr") as said:
            fieldflags.flagged(self.copy())
            self.assertTrue(same.wait_for(lambda: fieldflags._child[0] is not None))
            with mock.patch.object(waitend, "_end_ffmpegs", lambda: self.assertTrue(fieldflags._closed.is_set())):
                waitend.leave(0)
            self.assertTrue(same.wait_for(lambda: not fieldflags.busy()))
        self.assertEqual((fieldflags._known, said.write.call_args_list), ({}, []))
        fieldflags._queue.clear()

    def test_not_to_be_found_out(self):
        """It is said, and the file taken for one that has such pictures; the next run tries again."""
        path, folder = self.files["plain TS"], tempfile.mkdtemp(dir=self.dir)
        with mock.patch.object(fieldflags, "find_ffmpeg", return_value="no such program"), mock.patch("sys.stderr") as said:
            self.assertTrue(self.settle(path, folder)["flagged"])
        self.assertIn(path, "".join(str(c) for c in said.write.call_args_list))
        self.forget()
        self.assertFalse(self.settle(path, folder)["flagged"])

    def test_a_kept_answer_that_is_broken(self):
        path, folder = self.files["TS"], tempfile.mkdtemp(dir=self.dir)
        for text in ("", "[]", '{"flagged": 3}'):
            self.forget()
            with open(fieldflags._file(folder, path), "w", encoding="utf-8") as f:
                f.write(text)
            self.assertTrue(self.settle(path, folder)["flagged"])


@unittest.skipUnless(yuv.mlt_works(), "needs MLT")
class MltTests(Files):
    def test_the_engine_does_the_same(self):
        """An export by MLT has no comb either, and has it with 不去交錯 (the pictures are nearly the renderer's)."""
        for name in ("MP4", "MKV that says progressive"):
            with self.subTest(name):
                n = len(self.want(name))
                at = [(n - 40, False), (n - 40, True), (n - 20, False)]
                xml, out = os.path.join(self.dir, "mlt.mlt"), os.path.join(self.dir, "mlt.mp4").replace("\\", "/")
                with mock.patch.object(client.mltlib, "ENABLED", True):
                    build.build(ExportTests.cuts(self, self.files[name], at), os.path.join(self.dir, "cache"), xml)
                    engine = client.EngineClient(64, 36)
                    try:
                        engine.export(xml, out, crf=8, preset="ultrafast", **{"in": 0, "out": 4 * len(at) - 1})
                    finally:
                        engine.close()
                combs = [comb(y) for y, _c in yuv.planes(out)]
                self.assertEqual([c < 0.006 for c in combs], [not on for _k, on in at for _ in range(4)], combs)


if __name__ == "__main__":
    unittest.main()
