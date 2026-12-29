"""Rendering from the command line (cli.py): ranges between marks, where the output goes, and
what a failed render leaves. Real renders of a short project; those are skipped without ffmpeg.
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from kiasecut import cli, edit, gpu, project, rack, soundmeter  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
S = 1_000_000


class CliTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.gpu = gpu.enabled
        gpu.enabled = False                       # the CPU renderer: the same on every computer
        p = project.new(160, 90, 10)
        edit.add_text(p, 0, "開機", 3 * S)
        for t, name in ((0, "開頭"), (S, "循環"), (2 * S, "結尾")):
            edit.add_marker(p, t, name)
        project.refresh_duration(p)
        self.path = os.path.join(self.dir, "boot.kiasecut.json")
        project.save(p, self.path)

    def tearDown(self):
        gpu.enabled = self.gpu
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_cli(self, *args):
        text = io.StringIO()
        with contextlib.redirect_stderr(text), contextlib.redirect_stdout(text):
            code = cli.main(list(args))
        return code, text.getvalue()

    def render(self, out, *args):
        return self.run_cli("render", self.path, "-o", os.path.join(self.dir, out), *args)

    def frames(self, folder):
        return sorted(os.listdir(os.path.join(self.dir, folder)))

    def test_ranges_between_marks_meet(self):
        view, marks = cli.level(cli.load(self.path))
        self.assertEqual(cli.frame_range(view, marks, 10, end="循環"), (0, 9))
        self.assertEqual(cli.frame_range(view, marks, 10, "循環", "結尾"), (10, 19))
        self.assertEqual(cli.frame_range(view, marks, 10, "結尾"), (20, 29))

    def test_marks_lists_them(self):
        code, text = self.run_cli("marks", self.path)
        self.assertEqual(code, 0)
        self.assertIn("循環", text)

    def test_wrong_mark_order_and_compound(self):
        for args, says in ((["--from", "沒有"], "沒有標記叫"), (["--from", "結尾", "--to", "循環"], "沒有任何畫格"),
                           (["--compound", "沒有"], "沒有複合片段叫")):
            code, text = self.render("out.mp4", *args)
            self.assertEqual(code, 1, text)
            self.assertIn(says, text)
        self.assertEqual(os.listdir(self.dir), ["boot.kiasecut.json"])

    def test_set_global_parameters(self):
        view = {"rack": [{"id": "r1", "name": "label", "kind": "text", "value": "a"},
                         {"id": "r2", "name": "n", "value": 1.0, "expr": "input * 2"},
                         {"id": "r3", "name": "on", "kind": "bool", "value": False},
                         {"id": "r4", "name": "c", "kind": "color", "value": [0, 0, 0, 1]},
                         {"id": "r5", "name": "v", "kind": "vec2", "value": [0, 0]}]}
        cli.set_params(view, [("label", " x=y "), ("n", "3.5"), ("on", "開"), ("c", "#ff000080"), ("v", "1, 2")])
        got = [p["value"] for p in view["rack"]]
        self.assertEqual(got[:3] + got[4:], [" x=y ", 3.5, True, [1.0, 2.0]])
        self.assertEqual(got[3][:3], [1.0, 0.0, 0.0])
        self.assertNotIn("expr", view["rack"][1])
        view["rack"][1]["sound"] = soundmeter.make("tl1", "master")          # (nor does the sound it follows stay)
        cli.set_params(view, [("n", "0.8")])
        self.assertEqual(rack.values(view, 0)["n"], 0.8)
        for bad in (("none", "1"), ("n", "abc"), ("on", "maybe"), ("c", "red"), ("v", "1")):
            with self.assertRaises(cli.CliError, msg=bad):
                cli.set_params(view, [bad])

    def test_set_needs_a_parameter_that_exists(self):
        code, text = self.render("out.mp4", "--set", "label=x")
        self.assertEqual(code, 1, text)
        self.assertIn("沒有全局參數叫", text)
        self.assertEqual(os.listdir(self.dir), ["boot.kiasecut.json"])

    def test_out_must_fit_the_format(self):
        code, text = self.render("out.mov")
        self.assertEqual(code, 1)
        self.assertIn(".mp4", text)

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_sequence_replaces_its_own_frames_only(self):
        with open(self.path, "rb") as fh:
            before = fh.read()
        code, text = self.render("v.2/loop", "-f", "png_seq", "--from", "循環", "--to", "結尾")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.frames("v.2/loop"), [f"loop_{n:05d}.png" for n in range(10)])
        open(os.path.join(self.dir, "v.2/loop/keep.txt"), "w").close()
        code, text = self.render("v.2/loop", "-f", "png_seq", "--from", "循環", "--to", "結尾", "--fps", "5")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.frames("v.2/loop"), ["keep.txt"] + [f"loop_{n:05d}.png" for n in range(5)])
        self.assertEqual(self.frames("v.2"), ["loop"])                  # (nothing left beside it)
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def with_pictures(self, *tracks):
        """The project with [(track's name, picture file, start, more of the track)] under its text."""
        p = project.load(self.path)
        p["tracks"][:0] = [{"id": f"x{i}", "kind": "video", "name": name, "clips": [
            {"id": f"x{i}c", "type": "image", "name": "x", "start_us": start, "duration_us": S, "source_start_us": 0,
             "media": {"path": path, "width": 160, "height": 90}, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}],
            **more} for i, (name, path, start, more) in enumerate(tracks)]
        project.refresh_duration(p)
        project.save(p, self.path)

    def picture(self, name, whole=True):
        path = os.path.join(self.dir, name).replace("\\", "/")
        Image.new("RGB", (160, 90), (0, 0, 230)).save(path)
        if not whole:
            with open(path, "r+b") as fh:
                fh.truncate(60)
        return path

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_a_broken_file_fails_and_is_named(self):
        bad = self.picture("bad.png", whole=False)
        self.with_pictures(("底", self.picture("good.png"), 0, {}), ("壞", bad, S, {}))
        os.makedirs(os.path.join(self.dir, "seq"))
        with open(os.path.join(self.dir, "seq", "seq_00000.png"), "wb") as fh:
            fh.write(b"before")
        code, text = self.render("seq", "-f", "png_seq")
        self.assertEqual(code, 1, text)
        self.assertIn(f"{bad}\n      軌道「壞」 1.000s – 2.000s", text)
        self.assertIn("--allow-errors", text)
        self.assertEqual(self.frames("seq"), ["seq_00000.png"])
        code, text = self.render("seq", "-f", "png_seq", "--allow-errors")
        self.assertEqual(code, 0, text)
        self.assertIn(bad, text)
        corner = [Image.open(os.path.join(self.dir, "seq", n)).convert("RGBA").getpixel((2, 2)) for n in self.frames("seq")]
        self.assertEqual(len(corner), 30)
        self.assertEqual(corner[5][:3], (0, 0, 230))
        for px in corner[10:20]:                              # (nothing: not the magenta of a picture that cannot be drawn)
            self.assertTrue(px[3] == 0 or px[:3] == (0, 0, 0), px)

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_a_broken_file_that_is_not_drawn_does_not_matter(self):
        bad = self.picture("bad.png", whole=False)
        self.with_pictures(("藏", bad, 0, {"hidden": True}), ("參考", bad, 0, {"reference": True}), ("之後", bad, 2 * S, {}))
        code, text = self.render("seq", "-f", "png_seq", "--to", "循環")
        self.assertEqual(code, 0, text)
        self.assertNotIn("bad.png", text)

    def component(self, *shown):
        """A component whose picture cannot be read, on the timeline once for each of shown: its own value of the picture (None: it has none)."""
        bad = self.picture("bad.png", whole=False)
        p = project.load(self.path)
        p["tracks"][:0] = [{"id": "x", "kind": "video", "name": "圖", "clips": [
            {"id": "xc", "type": "image", "name": "x", "start_us": 0, "duration_us": S, "source_start_us": 0,
             "media": {"path": bad, "width": 160, "height": 90}, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}]}]
        inst = edit.make_compound(p, p, ["xc"], 0, component=True)
        pid = edit.add_param(p, inst["compound_id"], "image", "圖", [("xc", "source")])["id"]
        track = next(t for t in p["tracks"] if any(c["id"] == inst["id"] for c in t["clips"]))
        track["clips"] = [dict(inst, id=f"i{i}", start_us=i * S, params={} if own is None else {pid: own}) for i, own in enumerate(shown)]
        project.refresh_duration(p)
        project.save(p, self.path)
        return bad

    def corners(self, name):
        return [Image.open(os.path.join(self.dir, name, n)).convert("RGBA").getpixel((2, 2)) for n in self.frames(name)]

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_a_component_s_broken_picture_that_a_clip_replaces_does_not_matter(self):
        self.component(self.picture("good.png"))
        for more in ((), ("--allow-errors",)):
            with self.subTest(more):
                code, text = self.render("seq", "-f", "png_seq", *more)
                self.assertEqual(code, 0, text)
                self.assertNotIn("bad.png", text)
                self.assertEqual({px[:3] for px in self.corners("seq")[:10]}, {(0, 0, 230)})

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_only_the_clips_that_show_a_component_s_broken_picture_are_empty(self):
        """0 - 1 s a picture of its own, 1 - 2 s the component's, 2 - 3 s its own in the second half."""
        good = self.picture("good.png")
        bad = self.component(good, None, {"keys": [[0, "", 0, 0, 0, 0], [S // 2, good, 0, 0, 0, 0]]})
        code, text = self.render("seq", "-f", "png_seq")
        self.assertEqual(code, 1, text)
        self.assertNotIn(" 0.000s", text)
        self.assertIn(" 1.000s – 2.000s", text)
        self.assertIn(" 2.000s – 2.500s", text)
        code, text = self.render("seq", "-f", "png_seq", "--allow-errors")
        self.assertEqual(code, 0, text)
        self.assertIn(bad, text)
        got = self.corners("seq")
        self.assertEqual({px[:3] for px in got[:10] + got[25:]}, {(0, 0, 230)})
        self.assertTrue(all(px[3] == 0 or px[:3] == (0, 0, 0) for px in got[10:25]), got[10:25])

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_a_broken_picture_of_a_mask(self):
        """Its clip is empty, and that is said once."""
        bad = self.picture("bad.png", whole=False)
        self.with_pictures(("底", self.picture("good.png"), 0, {}))
        p = project.load(self.path)
        p["tracks"][0]["clips"][0]["mask"] = {"kind": "image", "image": bad, "img_w": 160, "img_h": 90, "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}
        project.save(p, self.path)
        code, text = self.render("seq", "-f", "png_seq")
        self.assertEqual(code, 1, text)
        self.assertIn(f"會是空的：\n  {bad}\n      軌道「底」 0.000s – 1.000s（遮罩）", text)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "seq")))
        code, text = self.render("seq", "-f", "png_seq", "--allow-errors")
        self.assertEqual((code, text.count("bad.png")), (0, 1), text)
        self.assertEqual({px[3] for px in self.corners("seq")[:10]}, {0})
        os.remove(bad)                                       # (not there at all: found before the whole of it is drawn, too)
        code, text = self.render("other", "-f", "png_seq")
        self.assertEqual(code, 1, text)
        self.assertIn(f"找不到：\n  {bad}", text)

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_a_picture_given_to_a_component_that_is_gone(self):
        """Said before anything is drawn; without it the clip is empty, not a picture that says so nor the component's own."""
        gone = os.path.join(self.dir, "gone.png").replace("\\", "/")
        self.component(gone)
        self.picture("bad.png")                              # (the component's own is whole here)
        code, text = self.render("seq", "-f", "png_seq")
        self.assertEqual(code, 1, text)
        self.assertIn(f"找不到：\n  {gone}", text)
        self.assertNotIn("%", text, "it was drawn first")
        code, text = self.render("seq", "-f", "png_seq", "--allow-errors")
        self.assertEqual((code, text.count("gone.png")), (0, 1), text)
        self.assertEqual({px[3] for px in self.corners("seq")[:10]}, {0})

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_a_video_with_nothing_in_it_but_its_header(self):
        """Found out while it is drawn: what was there stays."""
        path = os.path.join(self.dir, "v.mp4").replace("\\", "/")
        subprocess.run([find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=160x90:r=10:d=1", "-movflags", "+faststart", path], check=True, timeout=60)
        with open(path, "rb") as fh:
            data = fh.read()
        at = data.index(b"mdat") + 4
        with open(path, "wb") as fh:
            fh.write(data[:at] + bytes(len(data) - at))
        self.with_pictures(("片", path, 0, {}))
        p = project.load(self.path)
        p["tracks"][0]["clips"][0]["type"] = "video"
        project.save(p, self.path)
        code, text = self.render("seq", "-f", "png_seq")
        self.assertEqual((code, os.path.exists(os.path.join(self.dir, "seq"))), (1, False), text)
        self.assertIn("讀不到畫面：v.mp4（0.00 – 1.00 秒）", text)
        code, text = self.render("seq", "-f", "png_seq", "--allow-errors")
        self.assertEqual(code, 0, text)
        self.assertIn("讀不到畫面：v.mp4", text)

    @unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
    def test_missing_media_keeps_the_old_output(self):
        p = project.load(self.path)
        p["tracks"][0]["clips"].append({"id": "gone", "type": "image", "name": "gone", "start_us": 3 * S,
                                        "duration_us": S, "source_start_us": 0,
                                        "media": {"path": os.path.join(self.dir, "gone.png"), "width": 8, "height": 8},
                                        "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0,
                                                      "opacity": 1.0}})
        project.refresh_duration(p)
        project.save(p, self.path)
        out = os.path.join(self.dir, "out.mp4")
        with open(out, "w") as fh:
            fh.write("old")
        code, text = self.render("out.mp4")
        self.assertEqual(code, 1)
        self.assertIn("gone.png", text)
        with open(out) as fh:
            self.assertEqual(fh.read(), "old")


if __name__ == "__main__":
    unittest.main()
