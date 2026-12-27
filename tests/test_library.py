import os
import subprocess
import sys
import tempfile
import threading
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
                           ("the Library moved", "library.shutil.copytree({old!r}, {media!r}, copy_function=library.copy_over, dirs_exist_ok=True)")):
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
                left = os.listdir(media)
                self.assertEqual((len(left), left[0].startswith(".kc-"), left[0].endswith(".part")), (1, True, True), left)

    def test_a_copy_that_fails(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a"), "w") as f:
                f.write("a")
            for copy in (library.copy_whole, library.copy_over):
                with mock.patch.object(library.shutil, "copy2", self.full), self.assertRaises(OSError):
                    copy(os.path.join(d, "a"), os.path.join(d, "b"))
                self.assertEqual(os.listdir(d), ["a"])
            library.copy_whole(os.path.join(d, "a"), os.path.join(d, "b"))
            self.assertEqual(sorted(os.listdir(d)), ["a", "b"])

    @staticmethod
    def full(src, dst):
        """shutil.copy2 on a disk that is full half way."""
        with open(dst, "w") as f:
            f.write("half")
        raise OSError(28, "No space left on device")

    def folders(self, **files):
        """(a folder with one/ .. of a file each, an empty Media): {its folder: what is in its big.mp4}."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = tmp.name.replace("\\", "/")
        os.makedirs(d + "/p/Media")
        for where, words in files.items():
            os.makedirs(f"{d}/{where}")
            self.put(f"{d}/{where}/big.mp4", words)
        return d, d + "/p/Media"

    def put(self, path, words):
        with open(path, "w") as f:
            f.write(words)

    def inside(self, folder):
        out = {}
        for n in os.listdir(folder):
            with open(os.path.join(folder, n)) as f:
                out[n] = f.read()
        return out

    def ways(self, d, media, where="one"):
        """The three ways a file gets into a folder: [(name, the copying)]."""
        src = f"{d}/{where}/big.mp4"
        return [("import_copy", lambda: library.import_copy(d + "/p", [src], media)), ("collect", lambda: library.collect({src: media + "/big.mp4"})),
                ("the Library moved", lambda: library.shutil.copytree(f"{d}/{where}", media, copy_function=library.copy_over, dirs_exist_ok=True))]

    def test_a_part_file_of_the_user(self):
        """big.mp4.part is somebody's (a download that is not through): it stays as it is, whether the copy of big.mp4 works or not."""
        for i in range(3):
            for works in (True, False):
                d, media = self.folders(one="ours")
                name, copy = self.ways(d, media)[i]
                self.put(media + "/big.mp4.part", "the user's")
                with self.subTest(name, works=works):
                    if works:
                        copy()
                        self.assertEqual(self.inside(media), {"big.mp4": "ours", "big.mp4.part": "the user's"})
                    else:
                        with mock.patch.object(library.shutil, "copy2", self.full), self.assertRaises(OSError):
                            copy()
                        self.assertEqual(self.inside(media), {"big.mp4.part": "the user's"})

    def test_two_of_one_name_at_once(self):
        """The second file is added while the first one is being copied: both are there, whole, each under the name it was said to have."""
        real = library.shutil.copy2
        for i in range(2):
            d, media = self.folders(one="A" * 1000, two="B" * 300)
            name, first = self.ways(d, media)[i]
            second = self.ways(d, media, "two")[i][1]
            half, go, got = threading.Event(), threading.Event(), {}

            def slow(src, dst):
                if "/one/" in src.replace("\\", "/"):
                    with open(src) as a, open(dst, "w") as b:
                        b.write(a.read(500))
                        b.flush()
                        half.set()
                        go.wait(30)
                        b.write(a.read())
                    return dst
                return real(src, dst)

            with self.subTest(name), mock.patch.object(library.shutil, "copy2", slow):
                t = threading.Thread(target=lambda: got.update(first()), daemon=True)
                t.start()
                self.addCleanup(go.set)
                self.assertTrue(half.wait(30))
                got.update(second())
                go.set()
                t.join(30)
                self.assertEqual(sorted(self.inside(media).values()), ["A" * 1000, "B" * 300])
                self.assertEqual({src.split("/")[-2]: self.inside(media)[os.path.basename(dst)][:1] for src, dst in got.items()}, {"one": "A", "two": "B"})

    def test_a_file_that_comes_meanwhile(self):
        """The user puts a file of that name there while ours is being copied: theirs stays, ours gets a number, and is what is used."""
        real = library.shutil.copy2
        for i in range(2):
            d, media = self.folders(one="ours")
            name, copy = self.ways(d, media)[i]

            def meanwhile(src, dst):
                self.put(media + "/big.mp4", "the user's")
                return real(src, dst)

            with self.subTest(name), mock.patch.object(library.shutil, "copy2", meanwhile):
                got = copy()
                self.assertEqual(self.inside(media), {"big.mp4": "the user's", "big (2).mp4": "ours"})
                self.assertEqual([library.norm(p) for p in got.values()], [library.norm(media + "/big (2).mp4")])

    def test_a_file_that_came_since_the_plan(self):
        """整理素材 made its plan, then the user put another file under that name: it is not taken for the copy."""
        d, media = self.folders(one="ours")
        self.put(media + "/big.mp4", "the user's")
        got = self.ways(d, media)[1][1]()
        self.assertEqual(self.inside(media), {"big.mp4": "the user's", "big (2).mp4": "ours"})
        self.assertEqual(list(got.values()), [media + "/big (2).mp4"])

    def test_a_library_moved_to_one_that_is_there(self):
        """Its files keep their names (the clips follow them by name)."""
        d, media = self.folders(one="ours")
        self.put(media + "/big.mp4", "older")
        self.ways(d, media)[2][1]()
        self.assertEqual(self.inside(media), {"big.mp4": "ours"})

    def test_a_long_name(self):
        """As long as a file's name may be: there is room for nothing more in it."""
        d, media = self.folders(one="ours")
        long = ("長" * 83 if os.name != "nt" else "x" * 251) + ".mp4"        # (counted in bytes; Windows: in letters)
        os.makedirs(d + "/o")
        try:
            self.put(f"{d}/o/{long}", "ours")
        except OSError:
            self.skipTest("Windows is not set to take paths this long")
        library.import_copy(d + "/p", [f"{d}/o/{long}"], media)
        self.assertEqual(self.inside(media), {long: "ours"})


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
