import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiasecut import edit, library, project  # noqa: E402

S = 1_000_000


def proj():
    p = project.new()
    p["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": []},
                   {"id": "t1", "kind": "audio", "name": "a", "clips": []}]
    L = library.lib(p)
    L["items"] += [
        {"id": "mimg", "name": "a.png", "path": "a.png", "kind": "image", "width": 3840, "height": 2160, "folder": None},
        {"id": "mvid", "name": "b.mp4", "path": "b.mp4", "kind": "video", "width": 1920, "height": 1080,
         "duration_us": 8 * S, "folder": None},
        {"id": "maud", "name": "c.mp3", "path": "c.mp3", "kind": "audio", "duration_us": 30 * S, "folder": None},
    ]
    return p


class LibraryTests(unittest.TestCase):
    def test_folders(self):
        p = proj()
        a = library.add_folder(p, "素材")
        b = library.add_folder(p, "子資料夾", a["id"])
        library.move(p, "mimg", b["id"])
        self.assertEqual(library.item(p, "mimg")["folder"], b["id"])
        with self.assertRaises(edit.EditError):
            library.move(p, a["id"], b["id"])             # into its own child
        library.delete(p, b["id"])                          # contents move up
        self.assertEqual(library.item(p, "mimg")["folder"], a["id"])
        library.rename(p, a["id"], "圖片")
        self.assertEqual(library.folder(p, a["id"])["name"], "圖片")

    def test_place_on_matching_track_and_new_tracks(self):
        p = proj()
        c = library.place(p, p, "mvid", "t0", 2 * S)
        self.assertIn(c, p["tracks"][0]["clips"])
        self.assertEqual((c["start_us"], c["duration_us"]), (2 * S, 8 * S))
        c2 = library.place(p, p, "mimg", "t0", 3 * S)      # overlaps: nearest gap is after
        self.assertEqual(c2["start_us"], 10 * S)
        a = library.place(p, p, "maud", "t0", 0)             # audio onto a picture track
        self.assertTrue(any(a in t["clips"] for t in p["tracks"] if t["kind"] == "audio"))
        n = len(p["tracks"])
        library.place(p, p, "mimg", None, 0)                 # no track: a new picture track
        self.assertEqual(len(p["tracks"]), n + 1)
        self.assertNotEqual([t["kind"] for t in p["tracks"]][-1], "video")   # audio stays last


class DroppedFiles(unittest.TestCase):
    def test_media_files_walks_folders_and_skips_other_files(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.png", "b.MP4", "notes.txt", os.path.join("sub", "c.mp3")):
                path = os.path.join(d, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
            got = sorted(os.path.relpath(f, d) for f in library.media_files(
                [os.path.join(d, "a.png"), os.path.join(d, "notes.txt"), d]))
            self.assertEqual(got, ["a.png", "a.png", os.path.join("b.MP4"), os.path.join("sub", "c.mp3")])

    def test_add_files_reuse_does_not_duplicate(self):
        p = proj()
        png = os.path.abspath("/x/new.png").replace("\\", "/")              # (C:/x/new.png on Windows: as add_files keeps it)
        probes = {png: {"kind": "image", "width": 1, "height": 1}}
        first = library.add_files(p, [png], None, probes, reuse=True)
        again = library.add_files(p, [png], None, probes, reuse=True)
        self.assertEqual(first[0]["id"], again[0]["id"])
        self.assertEqual(sum(1 for i in library.lib(p)["items"] if i["path"] == png), 1)



class ClipsGetATransform(unittest.TestCase):
    def test_pictures_and_videos_placed_can_be_moved(self):
        from kiasecut import library as lb
        for kind in ("image", "video"):
            c = lb.clip_from({"id": "m1", "kind": kind, "name": "x", "path": "/x", "width": 10, "height": 10, "duration_us": 1_000_000}, 0)
            self.assertIn("transform", c, kind)
            c2 = lb.clip_from({"id": "m1", "kind": kind, "name": "x", "path": "/x", "width": 10, "height": 10, "duration_us": 1_000_000,
                               "raw": {"source": "/x.dng", "settings": {}}}, 0)
            self.assertIn("transform", c2, kind)

    def test_one_saved_without_gets_it_back(self):
        from kiasecut import project as pr
        p = pr.new()
        c = {"id": "c1", "type": "image", "name": "x", "start_us": 0, "duration_us": 1, "source_start_us": 0, "media": {"path": "/x"}}
        p["tracks"].append({"id": "t1", "kind": "video", "name": "v", "clips": [c]})
        pr.normalize(p)
        self.assertEqual(pr.all_clips(p).__next__()["transform"]["scale"], 1.0)


class WholeCopies(unittest.TestCase):
    def test_a_copy_that_is_broken_off(self):
        """The program ends in the middle of a big file (不等了): half of it does not stand in Media under the file's name."""
        code = """
import os, sys
sys.path.insert(0, {root!r})
import tests
from kiasecut import library
def half(src, dst):
    with open(src, "rb") as a, open(dst, "wb") as b:
        b.write(a.read(500))
    os._exit(7)
library.shutil.copy2 = half
{what}
"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name, what in (("import_copy", "library.import_copy({proj!r}, [{src!r}], {media!r})"), ("collect", "library.collect({{{src!r}: {dst!r}}})"),
                           ("the Library moved", "library.shutil.copytree({old!r}, {media!r}, copy_function=library.copy_whole, dirs_exist_ok=True)")):
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                d = d.replace("\\", "/")
                old, media = d + "/old", d + "/one/Media"
                os.makedirs(old)
                os.makedirs(media)
                with open(old + "/big.mp4", "wb") as f:
                    f.write(b"x" * 1000)
                what = what.format(proj=d + "/one", src=old + "/big.mp4", media=media, dst=media + "/big.mp4", old=old)
                r = subprocess.run([sys.executable, "-c", code.format(root=root, what=what)], capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 7, r.stderr[-800:])
                self.assertEqual(os.listdir(media), ["big.mp4.part"])

    def test_a_copy_that_fails(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a"), "w") as f:
                f.write("a")
            with mock.patch.object(library.os, "replace", side_effect=OSError("full")), self.assertRaises(OSError):
                library.copy_whole(os.path.join(d, "a"), os.path.join(d, "b"))
            self.assertEqual(os.listdir(d), ["a"])
            library.copy_whole(os.path.join(d, "a"), os.path.join(d, "b"))
            self.assertEqual(sorted(os.listdir(d)), ["a", "b"])


if __name__ == "__main__":
    unittest.main()


class GifTests(unittest.TestCase):
    def make(self, d, name, frames, **kw):
        from PIL import Image, ImageDraw
        ims = []
        for i in range(frames):
            im = Image.new("RGBA", (64, 48), (0, 0, 0, 0))
            ImageDraw.Draw(im).ellipse((4 + i * 8, 4, 40 + i * 8, 40), fill=(255 * (i % 2), 255, 0, 255))
            ims.append(im)
        path = os.path.join(d, name)
        ims[0].save(path, save_all=frames > 1, append_images=ims[1:], **kw)
        return path

    def test_animated_gif_is_a_video(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            a = library.probe(self.make(d, "a.gif", 3, duration=[100, 300, 500], loop=0, disposal=2))
            self.assertEqual(a["kind"], "video")
            self.assertEqual((a["width"], a["height"]), (64, 48))
            self.assertAlmostEqual(a["duration_us"], 900_000, delta=60_000)
            once = library.probe(self.make(d, "o.gif", 3, duration=100, loop=1))
            self.assertEqual(once["kind"], "video")
            self.assertAlmostEqual(once["duration_us"], 300_000, delta=60_000)

    def test_single_frame_gif_is_a_picture(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            r = library.probe(self.make(d, "s.gif", 1))
            self.assertEqual(r, {"kind": "image", "width": 64, "height": 48, "turn": 0})
