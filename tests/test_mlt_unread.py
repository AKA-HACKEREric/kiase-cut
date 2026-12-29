"""Files MLT cannot read, in its export. In the place of one it draws white, for as long as the clip lasts, and says nothing: a finished
file with a white picture in it.

A picture its Qt has no reader for (TIFF and WebP where qt5-image-formats-plugins is not installed, as on Ubuntu) went to its reader of
videos, which has a file of one frame decoded only when that frame is asked for before the others. Several threads ask at once: now
and then every frame was white. So MLT is given only the kinds its Qt always reads, and the engine looks at who reads each file."""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import test_upright as files  # noqa: E402
from kiasecut import build, mltlib, project, sysmem, unread, upright  # noqa: E402
from kiasecut.client import EngineClient  # noqa: E402
from test_mlt_fit import mlt_works  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def built(self, view):
        """(the MLT project's path, the files it has MLT read as pictures)"""
        xml = build.build(view, os.path.join(self.tmp, "cache"), os.path.join(self.tmp, "x.mlt"))
        with open(xml, encoding="utf-8") as fh:
            return xml, re.findall(r'<property name="mlt_service">qimage</property><property name="resource">([^<]*)<', fh.read())


class Given(Case):
    """What MLT is given for a picture."""

    def test_a_kind_its_qt_may_not_read_is_a_png(self):
        for ext in (".tif", ".webp", ".bmp", ".gif"):
            with self.subTest(ext):
                path = f"{self.tmp}/p{ext}"
                Image.fromarray(files.the_picture()).save(path)
                _, (given,) = self.built(files.view_of(path, "image"))
                with Image.open(given) as im:
                    self.assertEqual(im.format, "PNG")
                    self.assertEqual(files.look(np.asarray(im.convert("RGB"))), files.LOOK)

    def test_a_png_or_a_jpeg_is_itself(self):
        for ext in (".png", ".jpg"):
            path = files.photo(self.tmp, 1, ext)
            self.assertEqual(self.built(files.view_of(path, "image"))[1], [path])

    def test_by_what_is_in_it_not_by_its_name(self):
        path = f"{self.tmp}/named.png"
        Image.fromarray(files.the_picture()).save(path, format="TIFF")
        _, (given,) = self.built(files.view_of(path, "image"))
        with Image.open(given) as im:
            self.assertEqual(im.format, "PNG")

    def test_a_see_through_one_stays_so(self):
        a = np.zeros((40, 40, 4), np.uint8)
        a[:, :20] = (200, 100, 50, 128)
        Image.fromarray(a).save(f"{self.tmp}/a.tif")
        _, (given,) = self.built(files.view_of(f"{self.tmp}/a.tif", "image"))
        with Image.open(given) as im:
            self.assertEqual((im.mode, im.getpixel((5, 5))[3], im.getpixel((30, 5))[3]), ("RGBA", 128, 0))

    def test_made_anew_when_the_file_is_another(self):
        path = f"{self.tmp}/p.tif"
        Image.new("RGB", (40, 40), (255, 0, 0)).save(path)
        view = files.view_of(path, "image")
        _, (first,) = self.built(view)
        Image.new("RGB", (40, 40), (0, 0, 255)).save(path)
        os.utime(path, (1, 1))
        _, (second,) = self.built(view)
        self.assertNotEqual(first, second)
        with Image.open(second) as im:
            self.assertEqual(im.convert("RGB").getpixel((5, 5)), (0, 0, 255))


@unittest.skipUnless(build.find_ffmpeg() and mlt_works(), "no ffmpeg or MLT")
class Exports(Case):

    def export(self, xml):
        out = os.path.join(self.tmp, "out.mp4")
        eng = EngineClient(16, 16)
        try:
            eng.export(xml, out, None, **{"in": 0, "out": 3})
        finally:
            eng.close()
        return out

    def frames(self, path):
        raw = subprocess.run([build.find_ffmpeg(), "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True,
                             timeout=60).stdout
        got = np.frombuffer(raw, np.uint8).reshape(-1, files.UP[1], files.UP[0], 3)
        self.assertEqual(len(got), 4)
        return got

    def refused(self, xml, path):
        with self.assertRaisesRegex(unread.Unread, "讀不到這些檔案，沒有匯出：\n.*" + re.escape(os.path.basename(path)) + "$") as said:
            self.export(xml)
        self.assertEqual(said.exception.paths, [path])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out.mp4")))


class Exported(Exports):
    """The engine does not export what MLT did not read."""

    def test_whole_files_are_exported(self):
        sound = f"{self.tmp}/s.wav"
        subprocess.run([build.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=1", sound], check=True, timeout=60)
        for path, kind in ((files.photo(self.tmp, 1, ".tif"), "image"), (files.photo(self.tmp, 1, ".jpg"), "image"), (files.video(self.tmp, 0), "video"),
                           (sound, "audio")):
            with self.subTest(path):
                self.assertGreater(os.path.getsize(self.export(self.built(files.view_of(path, kind))[0])), 0)

    def test_a_picture_it_cannot_read(self):
        """(cut off after its first bytes, which are still those of its kind; something else altogether; not there)"""
        for ext in (".png", ".jpg", ".tif"):
            for left in (40, 0, None):
                with self.subTest(ext=ext, left=left):
                    path = files.photo(self.tmp, 1, ext)
                    view = files.view_of(path, "image")
                    if left is None:
                        os.remove(path)
                    else:
                        with open(path, "r+b") as fh:
                            fh.truncate(left)
                            fh.write(b"" if left else b"x" * 100)
                    self.refused(self.built(view)[0], path)

    def big(self, w, h, deep=False):
        """A blue PNG of w x h pixels (deep: 16 bits a channel), written row by row, and a project showing it."""
        free = sysmem.available()
        if free and free[0] < 3 << 30:
            self.skipTest("not 3 GB of memory free")
        path = f"{self.tmp}/huge.png"
        chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        z, row = zlib.compressobj(1), b"\0" + (b"\0\0\0\0\xe6\xe6" if deep else b"\0\0\xe6") * w
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 16 if deep else 8, 2, 0, 0, 0)))
            for _ in range(h // 500):
                fh.write(chunk(b"IDAT", z.compress(row * 500)))
            fh.write(chunk(b"IDAT", z.flush()) + chunk(b"IEND", b""))
        return path, files.view_of(path, "image", info={"kind": "image", "width": w, "height": h, "turn": 0})

    def seen(self, xml):
        return {files.name_of(f[160, 90]) for f in self.frames(self.export(xml))}

    def test_a_picture_too_big_for_ffmpeg(self):
        """270 million pixels: MLT 7.22's export of it never ended."""
        path, view = self.big(15000, 18000)
        xml, (given,) = self.built(view)
        self.assertNotEqual(given, path)
        w, h = upright.picture_size(given)
        self.assertAlmostEqual(w * h / build.BIG_PX, 1, delta=0.01)
        self.assertAlmostEqual(w / h, 15 / 18, delta=0.001)
        for _ in range(2):                       # (made now, and found in the cache)
            smaller = {}
            build.build(view, os.path.join(self.tmp, "cache"), os.path.join(self.tmp, "x.mlt"), smaller=smaller)
            self.assertEqual(smaller, {path: ((15000, 18000), (w, h))})
        self.assertEqual(self.seen(xml), {"B"})

    def test_a_picture_bigger_than_its_qt_reads_by_itself(self):
        """144 million pixels of 16 bits take more than the 1 GB that MLT with Qt 6 (Windows) allows, unless the engine is started without that
        limit (mltlib.env). With Qt 5, as on the CI, there is none to begin with."""
        path, view = self.big(12000, 12000, deep=True)
        xml, given = self.built(view)
        self.assertEqual(given, [path])
        self.assertEqual(self.seen(xml), {"B"})

    def test_a_video_it_cannot_read(self):
        path = files.video(self.tmp, 0)
        xml, _ = self.built(files.view_of(path, "video"))
        with open(path, "wb") as fh:
            fh.write(b"x" * 100)
        self.refused(xml, path)

    def test_one_inside_a_compound(self):
        path = files.photo(self.tmp, 1, ".png")
        p = files.view_of(path, "image")
        inner = {"width": p["width"], "height": p["height"], "tracks": p["tracks"]}
        clip = {"id": "k", "type": "compound", "name": "k", "start_us": 0, "duration_us": p["duration_us"], "source_start_us": 0, "compound": inner,
                "transform": dict(upright.PLAIN_TRANSFORM, x=0.0, y=0.0, rotation=0.0, opacity=1.0)}
        p = dict(p, tracks=[{"id": "t9", "kind": "video", "name": "k", "clips": [clip]}])
        project.refresh_duration(p)
        xml, _ = self.built(p)
        self.assertGreater(os.path.getsize(self.export(xml)), 0)
        os.remove(os.path.join(self.tmp, "out.mp4"))
        os.remove(path)
        self.refused(xml, path)

    def test_a_picture_read_by_its_reader_of_videos(self):
        """That one gives white now and then: a project that has it read a picture is refused, not left to chance."""
        path = files.photo(self.tmp, 1, ".png")
        xml, _ = self.built(files.view_of(path, "image"))
        with open(xml, encoding="utf-8") as fh:
            text = fh.read()
        # (a picture only ffmpeg reads: what MLT's Qt does with a TIFF where it has no reader for it)
        subject = f"{self.tmp}/p.dpx"
        subprocess.run([build.find_ffmpeg(), "-v", "error", "-y", "-i", path, subject], check=True, timeout=60)
        with open(xml, "w", encoding="utf-8") as fh:
            fh.write(text.replace(path, subject))
        self.refused(xml, subject)



def clip(cid, path, kind="image", start=0, length=1 * files.S):
    return {"id": cid, "type": kind, "name": cid, "start_us": start, "duration_us": length, "source_start_us": 0, "volume": 1.0,
            "media": {"path": path, "width": files.UP[0], "height": files.UP[1]}, "transform": dict(upright.PLAIN_TRANSFORM, x=0.0, y=0.0, rotation=0.0, opacity=1.0)}


def track(name, *clips, kind="video", **more):
    return dict({"id": name, "kind": kind, "name": name, "clips": list(clips)}, **more)


def compound(cid, *tracks, start=0, length=1 * files.S, **more):
    return dict({"id": cid, "type": "compound", "name": cid, "start_us": start, "duration_us": length, "source_start_us": 0,
                 "transform": dict(upright.PLAIN_TRANSFORM, x=0.0, y=0.0, rotation=0.0, opacity=1.0),
                 "compound": {"width": files.UP[0], "height": files.UP[1], "tracks": list(tracks)}}, **more)


def project_of(*tracks):
    p = project.new(*files.UP, 10)
    p["tracks"] = list(tracks)
    project.refresh_duration(p)
    return project.link(p)


class Used(unittest.TestCase):
    """unread.uses: what an export draws or sounds, and where."""

    def uses(self, *tracks, first=0, last=9):
        return [(u.path, u.track, u.first, u.end, u.picture) for u in unread.uses(project_of(*tracks), 10, first, last)]

    def test_what_is_not_drawn_does_not_count(self):
        S = files.S
        self.assertEqual(self.uses(track("shown", clip("a", "a.png")), track("off", clip("b", "b.png"), hidden=True),
                                   track("aside", clip("c", "c.png"), reference=True), track("later", clip("d", "d.png", start=1 * S)),
                                   track("quiet", clip("e", "e.wav", "audio"), kind="audio", muted=True)),
                         [("a.png", "shown", 0, 10, True)])

    def test_a_hidden_videos_sound_is_still_heard(self):
        v = clip("v", "v.mp4", "video")
        self.assertEqual(self.uses(track("off", v, hidden=True)), [("v.mp4", "off", 0, 10, False)])
        self.assertEqual(self.uses(track("off", v, hidden=True, muted=True)), [])
        self.assertEqual(self.uses(track("on", v, muted=True)), [("v.mp4", "on", 0, 10, True)])

    def test_the_frames_exported(self):
        S = files.S
        t = track("t", clip("a", "a.png", length=S), clip("b", "b.png", start=1 * S, length=2 * S), clip("c", "c.png", start=3 * S))
        self.assertEqual(self.uses(t, first=15, last=29), [("b.png", "t", 15, 30, True)])

    def test_inside_compounds(self):
        S = files.S
        inner = track("in", clip("a", "a.png", start=int(0.2 * S), length=int(0.3 * S)), clip("b", "b.png", start=5 * S))
        off = track("in off", clip("x", "x.png"), hidden=True)
        self.assertEqual(self.uses(track("out", compound("k", inner, off, start=1 * S)), last=30), [("a.png", "out ▸ in", 12, 15, True)])
        self.assertEqual(self.uses(track("out", compound("k", inner), hidden=True)), [])
        # (one that plays at another speed: its time is not the timeline's, so all it holds counts for as long as it shows)
        self.assertEqual([u[:4] for u in self.uses(track("out", compound("k", inner, speed=2.0)))], [("a.png", "out ▸ in", 0, 10), ("b.png", "out ▸ in", 0, 10)])

    def component(self, cid, params, *tracks, binds, **more):
        """Compound clip cid as a component whose parameters are binds {id: (kind, layer, prop)}, with values of its own."""
        c = compound(cid, *tracks, params=params, **more)
        c["compound"].update(component=True, params=[{"id": pid, "name": pid, "kind": kind, "binds": [[layer, prop]]} for pid, (kind, layer, prop) in binds.items()])
        return c

    def test_what_a_clip_puts_into_its_component(self):
        """Its own picture, one it does not show, one handed on to a component inside: as drawn, not as the component has it."""
        with tempfile.TemporaryDirectory() as tmp:
            new = f"{tmp}/new.png"
            Image.new("RGB", (32, 18)).save(new)
            layer, binds = track("in", clip("a", "a.png")), {"pic": ("image", "a", "source"), "eye": ("visible", "a", "visible")}
            paths = lambda c, **frames: [u[:1] + u[2:4] for u in self.uses(track("out", c), **frames)]
            at = lambda *keys: {"keys": [[int(t * files.S), v, 0, 0, 0, 0] for t, v in keys]}
            self.assertEqual(paths(self.component("k", {}, layer, binds=binds)), [("a.png", 0, 10)])
            self.assertEqual(paths(self.component("k", {"pic": new}, layer, binds=binds)), [(new, 0, 10)])
            self.assertEqual(paths(self.component("k", {"eye": False}, layer, binds=binds)), [])
            self.assertEqual(paths(self.component("k", {"eye": at((0, True), (0.3, False), (0.6, True))}, layer, binds=binds)), [("a.png", 0, 3), ("a.png", 6, 10)])
            swapped = {"pic": at((0, ""), (0.5, new))}
            self.assertEqual(paths(self.component("k", swapped, layer, binds=binds)), [("a.png", 0, 5), (new, 5, 10)])
            self.assertEqual(paths(self.component("k", swapped, layer, binds=binds), first=6), [(new, 6, 10)])
            # (inside one at another speed the time is not the timeline's: each of its pictures counts)
            self.assertEqual(paths(compound("fast", track("mid", self.component("k", swapped, layer, binds=binds)), speed=2.0)), [("a.png", 0, 10), (new, 0, 10)])
            outer = self.component("o", {"top": new}, track("mid", self.component("k", {}, layer, binds=binds)), binds={"top": ("image", "k", "inst:image:pic")})
            self.assertEqual(paths(outer), [(new, 0, 10)])

    def test_left_out_everywhere(self):
        p = project_of(track("t", clip("a", "a.png"), clip("b", "b.png", start=files.S)), track("u", compound("k", track("in", clip("c", "a.png")))))
        unread.leave_out(p, ["a.png"])
        self.assertEqual([u.path for u in unread.uses(p, 10, 0, 100)], ["b.png"])
        self.assertEqual(p["duration_us"], 2 * files.S)

    def test_what_is_told(self):
        got = unread.lines(unread.uses(project_of(track("甲", clip("a", "a.png")), track("乙", clip("b", "a.png", start=files.S)),
                                                  track("丙", clip("s", "s.wav", "audio"), kind="audio")), 10, 0, 19), str)
        self.assertEqual(got, ["a.png", "    軌道「甲」 0 – 10", "    軌道「乙」 10 – 20", "s.wav", "    軌道「丙」 0 – 10（聲音）"])


class NotDrawn(Exports):
    """A broken file that this export does not draw stops nothing."""

    def setUp(self):
        super().setUp()
        self.good, self.bad = files.photo(self.tmp, 1, ".png"), f"{self.tmp}/bad.png"
        with open(self.good, "rb") as src, open(self.bad, "wb") as fh:
            fh.write(src.read(40))

    def out(self, p, needed):
        os.makedirs(os.path.join(self.tmp, "cache"), exist_ok=True)
        return self.export(build.build(p, os.path.join(self.tmp, "cache"), os.path.join(self.tmp, "x.mlt"), files=needed))

    def test_hidden_aside_or_outside_the_frames(self):
        for name, t in (("hidden", track("b", clip("b", self.bad), hidden=True)), ("aside", track("b", clip("b", self.bad), reference=True)),
                        ("later", track("b", clip("b", self.bad, start=1 * files.S))),
                        ("inside", track("b", compound("k", track("in", clip("b", self.bad), hidden=True))))):
            with self.subTest(name):
                p = project_of(track("a", clip("a", self.good, length=2 * files.S)), t)
                self.assertEqual([files.look(f) for f in self.frames(self.out(p, unread.uses(p, 10, 0, 3)))], [files.LOOK] * 4)

    def test_drawn_ones_are_all_told(self):
        other = f"{self.tmp}/other.png"
        shutil.copy(self.bad, other)
        p = project_of(track("a", clip("a", self.bad)), track("b", compound("k", track("in", clip("b", other)))))
        with self.assertRaises(unread.Unread) as said:
            self.out(p, unread.uses(p, 10, 0, 3))
        self.assertEqual(sorted(said.exception.paths), sorted([self.bad, other]))

    def test_a_broken_svg_is_told_as_well(self):
        path = f"{self.tmp}/bad.svg"
        with open(path, "w") as fh:
            fh.write("<svg")
        p = project_of(track("a", clip("a", path)))
        with self.assertRaises(unread.Unread) as said:
            self.out(p, unread.uses(p, 10, 0, 3))
        self.assertEqual(said.exception.paths, [path])

    def test_without_it_the_place_is_empty(self):
        """Black where nothing is, what is under it where something is: not white, not the picture before."""
        p = project_of(track("a", clip("a", self.good, length=int(0.2 * files.S)), clip("b", self.bad, start=int(0.2 * files.S))))
        unread.leave_out(p, [self.bad])
        got = self.frames(self.out(p, unread.uses(p, 10, 0, 3)))
        self.assertEqual([files.look(f) for f in got[:2]], [files.LOOK] * 2)
        self.assertLess(int(got[2:].max()), 20)
        p = project_of(track("a", clip("a", self.good)), track("b", clip("b", self.bad)))
        unread.leave_out(p, [self.bad])
        self.assertEqual([files.look(f) for f in self.frames(self.out(p, unread.uses(p, 10, 0, 3)))], [files.LOOK] * 4)


class Backgrounds(Exports):
    """What is under the tracks is drawn once, before the threads of an export ask for it: MLT's producer of colours hands out a picture that
    another thread is still filling, and a frame with nothing on it was green now and then (Engine.paint_backgrounds)."""

    LOOK_IN = """
import json, sys
from kiasecut import engine
eng, seen = engine.Engine(), []
start = eng.m.consumer_start


def look():
    seen.append([[eng.m.get(p, k) for k in ("resource", "_format", "_width", "_height")] for p in eng.m.files(eng.producer)
                 if eng.m.get(p, "mlt_service") in ("color", "colour")])


eng.m.consumer_start = lambda cons: (look(), start(cons))[1]
eng.export(sys.argv[1], sys.argv[2], {}, lambda _said: None)
look()
print("SEEN" + json.dumps(seen))
"""

    def test_drawn_before_the_export_starts_and_never_again(self):
        """(a gap, a picture that is see-through and a compound: each asks for what is under it in a way of its own)"""
        S, clear = files.S, f"{self.tmp}/clear.png"
        Image.new("RGBA", files.UP, (200, 100, 50, 128)).save(clear)
        inner = compound("k", track("in", clip("b", clear, length=S // 5)), start=S // 2, length=S // 2)
        p = project_of(track("a", clip("a", clear, length=S // 5), inner), track("b", compound("l", track("in", clip("c", clear)), start=S // 2, length=S // 5)))
        xml = self.built(p)[0]
        run = subprocess.run([sys.executable, "-c", self.LOOK_IN, xml, f"{self.tmp}/out.mp4"], capture_output=True, text=True, timeout=60,
                             env=mltlib.env(), cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        said = [line[4:] for line in run.stdout.splitlines() if line.startswith("SEEN")]
        self.assertEqual(len(said), 1, run.stderr)
        before, after = json.loads(said[0])
        w, h = map(str, files.UP)
        self.assertEqual(sorted(before), [["#00000000", str(mltlib.IMAGE_RGBA), w, h], ["#ff000000", str(mltlib.IMAGE_RGBA), w, h]])
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
