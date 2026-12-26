"""Pictures and videos that are stored turned - a phone held upright stores a landscape picture and says "turn it" beside it - are
read the way up they are meant: their size when they are imported, and their pixels in the preview, the exports, the proxies, the
thumbnails. Every check looks at drawn pictures: a red left half, a blue right half and a white bar on top say which way up it is."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, gpu, layoutrun, library, matting, mltlib, project, proxies, render, renderexport, tracking, upright, videoreader, workspace  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
UP = (180, 320)                             # the size of everything here when it is the right way up
LOOK = {"top": "W", "left": "R", "right": "B"}


def name_of(p):
    r, g, b = (int(x) for x in p[:3])
    return "W" if min(r, g, b) > 150 else "R" if r > 130 and b < 110 else "B" if b > 130 and r < 110 else "k" if max(r, g, b) < 60 else "?"


def rgb(img):
    img = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, :img.width(), :3].copy()


def look(a):
    """What is seen at the top, the left and the right (below the bar) of picture a (h x w x 3)."""
    h, w = a.shape[:2]
    at = lambda x, y: name_of(a[int(y * (h - 1)), int(x * (w - 1))])
    return {"top": at(0.5, 0.06), "left": at(0.1, 0.6), "right": at(0.9, 0.6)}


def the_picture():
    a = np.zeros((UP[1], UP[0], 3), np.uint8)
    a[:, :UP[0] // 2] = (230, 0, 0)
    a[:, UP[0] // 2:] = (0, 0, 230)
    a[:UP[1] // 5] = 240
    return a


def photo(folder, orientation, ext=".jpg"):
    """A picture file that is the_picture() once it is turned as its EXIF orientation says."""
    im = Image.fromarray(the_picture())
    undo = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
            6: Image.Transpose.ROTATE_90, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}.get(orientation)
    if undo is not None:
        im = im.transpose(undo)
    path = os.path.join(folder, f"p{orientation}{ext}").replace("\\", "/")
    exif = im.getexif()
    if orientation != 1:
        exif[0x0112] = orientation
    im.save(path, exif=exif, quality=95)
    return path


def video(folder, turn, codec="libx264"):
    """A 3 s video that is the_picture() once it is turned `turn` degrees clockwise, as its display matrix says."""
    path = os.path.join(folder, f"{codec}{turn}.mp4").replace("\\", "/")
    png, flat = os.path.join(folder, f"v{turn}.png"), os.path.join(folder, f"flat-{codec}{turn}.mp4")
    im = Image.fromarray(the_picture())
    if turn:
        im = im.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[turn])
    im.save(png)
    extra = ["-tag:v", "hvc1", "-x265-params", "log-level=error"] if codec == "libx265" else []
    run = lambda *a: subprocess.run([find_ffmpeg(), "-v", "error", "-y", *a], check=True, timeout=60, capture_output=True)
    run("-loop", "1", "-framerate", "10", "-i", png, "-t", "3", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", codec, *extra, "-g", "10",
        "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_range", "tv", flat)
    run("-display_rotation:v:0", str(-turn), "-i", flat, "-c", "copy", path)
    return path


def view_of(path, kind, size=(180, 320), info=None):
    """A project showing the file, placed as an import places it, on a canvas of `size`."""
    info = info or library.probe(path)
    p = project.new(*size, 10)
    it = {"name": "m", "path": path, "folder": None, **info, "kind": kind}
    c = library.place_item(p, it, None, 0)
    c["duration_us"] = 1 * S
    project.refresh_duration(p)
    return project.link(p)


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp().replace("\\", "/")
        cls.photos = {o: photo(cls.tmp, o) for o in range(1, 9)}
        cls.videos = {t: video(cls.tmp, t) for t in (0, 90, 180, 270)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def drawn(self, view, size=(180, 320), t_us=0):
        out = os.path.join(self.tmp, "still.png")
        self.assertEqual(renderexport.still(view, t_us, size, out), [])
        return np.asarray(Image.open(out).convert("RGB"))


class Reading(Files):
    def test_imported_the_right_way_up(self):
        for o, path in self.photos.items():
            info = library.probe(path)
            self.assertEqual((info["width"], info["height"]), UP, f"photo, orientation {o}")
        for t, path in self.videos.items():
            info = library.probe(path)
            self.assertEqual((info["width"], info["height"]), UP, f"video, {t} degrees")
            self.assertEqual((videoreader.info(path)["w"], videoreader.info(path)["h"]), UP)
            self.assertEqual(tracking.probe(path)[:2], UP)

    def test_a_tiff_is_turned_once(self):
        """Pillow turns a TIFF by itself, and gives its size turned: turned once more it came in lying, and was drawn squeezed."""
        for o in range(1, 9):
            path = photo(self.tmp, o, ".tif")
            info = library.probe(path)
            self.assertEqual((info["width"], info["height"]), UP, o)
            self.assertEqual(look(self.drawn(view_of(path, "image"))), LOOK, o)
            for name, way in ((path, LOOK), (upright.named(path, True), None)):
                got = matting.read_frame(name, still=True)
                want = rgb(upright.load(name))
                self.assertEqual(got.shape, want.shape, f"{o}: what the AI cuts out has the shape of what is drawn")
                self.assertLess(np.abs(got.astype(int) - want).mean(), 2, o)
                if way:
                    self.assertEqual(look(got), way, o)

    def test_drawn_the_right_way_up(self):
        for what, files in (("image", self.photos), ("video", self.videos)):
            for key, path in files.items():
                for on in (True, False):
                    with mock.patch.object(gpu, "enabled", on):
                        a = self.drawn(view_of(path, what))
                    self.assertEqual(look(a), LOOK, f"{what} {key}, {'GPU' if on else 'CPU'} renderer")

    def test_photo_drawn_small(self):
        """(a JPEG is decoded at a fraction of its size, on its side: the levels are upright too)"""
        for o, path in self.photos.items():
            m = render.Mips(path)
            self.assertEqual(m.sizes[0], UP)
            im = m.at(40, 70)
            self.assertEqual((im.width(), im.height()), (45, 80))
            self.assertEqual(look(rgb(im)), LOOK, f"orientation {o}")

    def test_every_decoder(self):
        """The CPU's, and the card's where there is one: the same picture (the card's does not turn it by itself)."""
        ways = [None] + (["cuda"] if gpu.cuda() else []) + ([gpu.hwdecode()] if gpu.hwdecode() else [])
        files = dict(self.videos)
        for t in (90, 270):
            files[f"hevc {t}"] = video(self.tmp, t, "libx265")
        for key, path in files.items():
            for hw in ways:
                for yuv in (False, True):
                    r = videoreader.Readers(preview=True)
                    r.yuv = yuv
                    with mock.patch.object(gpu, "decode_on_gpu", lambda *a, **k: hw):
                        img = r.get(path, 1 * S, *UP) or r.get(path, 1 * S, *UP)
                        if img is None:                         # (the engine is asked for a jump: a stream is what is looked at here)
                            r.recent[path] = [1 * S - 100_000]
                            img = r.get(path, 1 * S, *UP)
                    self.assertFalse(r.no_gpu, f"{key}: the card gave it up ({hw})")
                    pic = img.toImage() if hasattr(img, "toImage") else img
                    self.assertEqual((pic.width(), pic.height()), UP)
                    self.assertEqual(look(rgb(pic)), LOOK, f"{key}, {hw or 'CPU'}, {'YUV' if yuv else 'RGBA'}")
                    r.close()

    def test_proxies(self):
        """A proxy is upright whichever way it is made, and is used for the file."""
        path = self.videos[90]
        inf = videoreader.info(path)
        with mock.patch.object(proxies, "MIN_LINES", 0):
            lines, size = proxies._size(inf)
            self.assertLess(size[0], size[1])
            self.assertEqual({way[0] for way in proxies.recipes(inf)}, {None})
            for way in proxies.recipes(inf):
                out = os.path.join(self.tmp, "proxy.mp4")
                r = subprocess.run(proxies.command(path, out, inf["fps"], lines, inf["matrix"], way=way, size=size, codec=inf["codec"]),
                                   capture_output=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                got = subprocess.run([find_ffmpeg(), "-v", "error", "-i", out, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True,
                                     timeout=60).stdout
                pic = QImage.fromData(got)
                self.assertEqual((pic.width(), pic.height()), size, str(way))
                self.assertEqual(look(rgb(pic)), LOOK, str(way))

    def test_exports(self):
        """KiaseCut's own export and MLT's."""
        for path, kind in ((self.videos[90], "video"), (self.videos[270], "video"), (self.photos[6], "image")):
            view = view_of(path, kind)
            out = os.path.join(self.tmp, "own.mp4")
            renderexport.export(view, out, (180, 320), 10, 0, 5, {"crf": 10, "preset": "veryfast"}, cache_dir=self.tmp)
            self.assertEqual(look(self.first(out)), LOOK, "its own")
            if not mltlib.ENABLED:
                continue
            from kiasecut import build
            from kiasecut.client import EngineClient
            cache = os.path.join(self.tmp, "mlt")
            os.makedirs(cache, exist_ok=True)
            xml, out = build.build(view, cache, os.path.join(cache, "x.mlt")), os.path.join(self.tmp, "mlt.mp4")
            eng = EngineClient(180, 320)
            try:
                eng.export(xml, out, None, **{"in": 0, "out": 5})
            finally:
                eng.close()
            self.assertEqual(look(self.first(out)), LOOK, "MLT's")

    def first(self, path):
        got = subprocess.run([find_ffmpeg(), "-v", "error", "-i", path, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True,
                             timeout=60).stdout
        return rgb(QImage.fromData(got))

    def test_thumbnails(self):
        from kiasecut.ui.library import thumb_image
        for o, path in self.photos.items():
            im = thumb_image(path)
            self.assertGreater(im.height(), im.width())
            self.assertEqual(look(rgb(im)), LOOK, f"orientation {o}")


S_KEYS = lambda a, b: {"keys": [[0, a, 0, 0, 0, 0], [1 * S, b, 0, 0, 0, 0]]}
RECT = {"kind": "rectangle", "invert": False, "cx": 0.2, "cy": 0.1, "w": 0.5, "h": 0.6, "rotation": 20.0, "feather": 0.1}


def bare(path, folder):
    """The same photo without a word of how it is turned: what a program that did not look at turns showed."""
    out = os.path.join(folder, "bare-" + os.path.basename(path)).replace("\\", "/")
    with open(path, "rb") as fh:
        data = fh.read()
    at = data.index(b"\xff\xe1")
    with open(out, "wb") as fh:
        fh.write(data[:at] + data[at + 2 + int.from_bytes(data[at + 2:at + 4], "big"):])
    return out


def squeezed(path, folder):
    """The video with its pictures upright but squeezed into the size they are stored in: how such a program showed it."""
    out = os.path.join(folder, "squeezed-" + os.path.basename(path) + ".mkv").replace("\\", "/")
    subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-i", path, "-vf", f"scale={UP[1]}:{UP[0]}:flags=bicubic:in_color_matrix=auto,format=bgra", "-c:v", "ffv1", out], check=True, timeout=60)
    return out


def old_file(p, folder, name="old", version=21):
    """Project p saved as a program that did not look at turns saved it. The path of the file."""
    data = json.loads(project.dumps(p))

    def strip(v):
        if isinstance(v, dict):
            v.pop("turn", None)
            v.pop("as_stored", None)
            for x in v.values():
                strip(x)
        elif isinstance(v, list):
            for x in v:
                strip(x)
    strip(data)
    data.update(version=version, min_reader=11)
    data.setdefault("info", workspace.new_info(name))
    os.makedirs(os.path.join(folder, name), exist_ok=True)
    path = os.path.join(folder, name, name + ".kiasecut.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    return path


W, H = 320, 180


def level_with(path, kind, stored=(UP[1], UP[0])):
    """(project, its clip) as an old program put the file in: the size it is stored in. Under it something to see through to."""
    p = project.new(W, H, 10)
    c = library.place_item(p, {"kind": kind, "name": "phone", "path": path, "width": stored[0], "height": stored[1], "turn": 0, "duration_us": 3 * S}, None, 0)
    c["duration_us"] = 2 * S
    project.refresh_duration(p)
    return project.link(p), c


def other(p, name="other"):
    """A second clip: a shape of the program's own."""
    from kiasecut import assets
    a = assets.normalize({"family": "rect", "w": 60, "h": 40, "color": "#22cc44"})
    c = library.clip_from(assets.item(a, ""), 0)
    c.update(asset=a, id=edit.new_clip_id(), duration_us=2 * S, name=name)
    edit.add_track(p, "video")["clips"].append(c)
    return c


# what makes a clip one that was adjusted: {name: fn(project, clip)}
def _turned(p, c):
    c["transform"].update(rotation=90.0, scale=1.6)


def _keys(p, c):
    c["transform"].update(rotation=S_KEYS(0.0, 80.0), scale=S_KEYS(0.4, 1.3), x=S_KEYS(-0.3, 0.2))


def _stretched(p, c):
    c["transform"].update(scale=0.4, scale_y=1.2, x=0.25)


def _masked(p, c):
    c["mask"] = dict(RECT)


def _masked_keys(p, c):
    c["mask"] = dict(RECT, cx=S_KEYS(-0.3, 0.3), rotation=S_KEYS(0.0, 90.0))


def _effects(p, c):
    edit.add_effect(p, c["id"], "builtin:vignette")
    edit.add_effect(p, c["id"], "builtin:glow")


def _corners(p, c):
    c["transform"].update(radius_tl=60.0, radius_br=30.0)


def _bound(p, c):
    up = other(p)
    up["transform"].update(rotation=30.0, x=0.2)
    c["parent"] = up["id"]


def _binds(p, c):
    other(p)["parent"] = c["id"]
    c["transform"]["rotation"] = 0.0


def _grouped(p, c):
    k = other(p)
    g = edit.make_group(p, p, [c["id"], k["id"]])
    g["transform"].update(rotation=-25.0, scale=0.8)


def _laid_out(p, c):
    k = other(p)
    g = edit.make_group(p, p, [c["id"], k["id"]])
    g["compound"]["auto_layout"] = {"basis": "own", "dir": "row", "gap": 10.0, "at": [100.0, 90.0]}
    layoutrun.settle(p)


def _in_turned_compound(p, c):
    k = edit.make_compound(p, p, [c["id"]])
    k["transform"].update(rotation=90.0, scale=0.7)


ADJUSTED = {"turned by hand": _turned, "keyframes": _keys, "stretched": _stretched, "a mask": _masked, "a mask with keyframes": _masked_keys, "effects": _effects,
            "corners": _corners, "bound to another": _bound, "another bound to it": _binds, "in a group": _grouped, "laid out": _laid_out,
            "in a compound that is turned": _in_turned_compound}


class OldProjects(Files):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sources = [("image", cls.photos[6], bare(cls.photos[6], cls.tmp), 0), ("image", cls.photos[5], bare(cls.photos[5], cls.tmp), 0),
                       ("video", cls.videos[90], squeezed(cls.videos[90], cls.tmp), 1.0)]

    def both(self, kind, path, plain, change):
        """(the old project with the turned file, loaded now; the same project with a file that says nothing)."""
        out = []
        for i, f in enumerate((path, plain)):
            p, c = level_with(f, kind)
            change(p, c)
            project.refresh_duration(p)
            out.append(project.load(old_file(project.link(p), self.tmp, f"old{i}"), keep_original=False))
            if i == 0:
                self.report = project.turned
        return out

    def test_adjusted_clips_look_as_before(self):
        """Pixel for pixel, on both renderers, at two moments. (The video through the program's own readers: what MLT gives of the file
        that stands for how it was is scaled in another place.)"""
        for owner, name in ((mltlib, "ENABLED"), (videoreader, "ENGINE")):
            held = mock.patch.object(owner, name, False)
            held.start()
            self.addCleanup(held.stop)
        for name, change in ADJUSTED.items():
            for kind, path, plain, near in self.sources:
                now, was = self.both(kind, path, plain, change)
                self.assertEqual((len(self.report.up), len(self.report.kept)), (0, 1), f"{name}, {kind}")
                for on in (True, False):
                    for t in (0, 600_000):
                        with mock.patch.object(gpu, "enabled", on):
                            a, b = self.drawn(now, (W, H), t).astype(int), self.drawn(was, (W, H), t).astype(int)
                        self.assertGreater(b.max(), 100, f"{name}: something is to be seen")
                        apart = np.abs(a - b)
                        self.assertLessEqual(apart.mean() if near else apart.max(), near, f"{name}, {os.path.basename(path)}, {'GPU' if on else 'CPU'}, {t}")

    def test_a_kept_video_is_read_as_before(self):
        """Upright pictures, which ffmpeg squeezes into the size they are stored in - then there is nothing left to differ. (The file that
        stands for it above is scaled once more where it is shown small, so its edges are a little softer.)"""
        name = upright.named(self.videos[90], True)
        inf = videoreader.info(name)
        self.assertEqual((inf["w"], inf["h"]), (UP[1], UP[0]))
        cmd = videoreader.Stream.command(name, 0, UP[1], UP[0], 10.0)
        self.assertIn(self.videos[90], cmd)
        self.assertNotIn("-noautorotate", cmd)
        self.assertTrue(cmd[cmd.index("-vf") + 1].startswith(f"scale={UP[1]}:{UP[0]}:flags=bicubic"))

    def test_untouched_clips_are_put_upright(self):
        def nothing(p, c):
            pass

        def times_and_sound(p, c):
            c["transform"]["opacity"] = 0.99
            c.update(start_us=0, source_start_us=0, volume=0.5, name="another name", named=True)

        def in_a_compound(p, c):
            edit.make_compound(p, p, [c["id"]])
        for change in (nothing, times_and_sound, in_a_compound):
            for kind, path, plain, _near in self.sources:
                now, _was = self.both(kind, path, plain, change)
                self.assertEqual((len(self.report.up), len(self.report.kept)), (1, 0), f"{change.__name__}, {kind}")
                a = self.drawn(now, (W, H))
                self.assertEqual(name_of(a[H // 2, 10]), "k", "as high as the canvas, empty at its sides")
                x0, x1 = round(W / 2 - H * UP[0] / UP[1] / 2), round(W / 2 + H * UP[0] / UP[1] / 2)
                self.assertEqual(look(a[:, x0 + 1:x1 - 1]), LOOK, change.__name__)

    def test_photos_that_say_nothing_are_not_touched(self):
        """Most phones turn the picture before they store it, and say 0, 1 or nothing: those were always shown right. Nothing of such a
        project changes: not a number, not a pixel, adjusted or not."""
        for said in (None, 0, 1):
            path = os.path.join(self.tmp, f"said-{said}.jpg").replace("\\", "/")
            exif = Image.Exif()
            if said is not None:
                exif[0x0112] = said
            Image.fromarray(the_picture()).save(path, exif=exif, quality=95)
            for name, change in {"untouched": lambda p, c: None, **ADJUSTED}.items():
                p, c = level_with(path, "image", UP)
                change(p, c)
                back = project.load(old_file(project.link(p), self.tmp, "nothing"), keep_original=False)
                self.assertEqual((project.turned.up, project.turned.kept), ([], []), f"{said}, {name}")
                m = next(x for x in project.all_clips(back) if x["id"] == c["id"])["media"]
                self.assertEqual((m["width"], m["height"], m.get("turn", 0), "as_stored" in m), (*UP, 0, False), f"{said}, {name}")
            p, c = level_with(path, "image", UP)
            back = project.load(old_file(p, self.tmp, "nothing"), keep_original=False)
            a = self.drawn(back, (W, H))
            x0, x1 = round(W / 2 - H * UP[0] / UP[1] / 2), round(W / 2 + H * UP[0] / UP[1] / 2)
            self.assertEqual(look(a[:, x0 + 1:x1 - 1]), LOOK)
            project.save(back, os.path.join(self.tmp, "nothing", "nothing.kiasecut.json"))
            with open(os.path.join(self.tmp, "nothing", "nothing.kiasecut.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["min_reader"], project.MIN_READER, "an older program can still open it")

    def test_one_that_looked_right_is_not_turned_again(self):
        """A photo that lay on its side and that somebody had put right - by turning it, or what it is in - looks right after, too."""
        def by_hand(p, c):
            c["transform"].update(rotation=90.0, scale=0.5)

        def by_keyframes(p, c):
            c["transform"].update(rotation={"keys": [[0, 90.0, 0, 0, 0, 0]]})

        def by_its_compound(p, c):
            edit.make_compound(p, p, [c["id"]])["transform"].update(rotation=90.0)

        def by_its_group(p, c):
            edit.make_group(p, p, [c["id"], other(p)["id"]])["transform"].update(rotation=90.0)
        for stored in ((UP[1], UP[0]), UP):              # (its size as our import wrote it, and as 剪映's draft says it: the right way up)
            for change in (by_hand, by_keyframes, by_its_compound, by_its_group):
                name = f"{change.__name__}, {stored}"
                (now, was), _ids = self.pair(self.photos[6], bare(self.photos[6], self.tmp), change, stored)
                self.assertEqual((len(self.report.up), len(self.report.kept)), (0, 1), name)
                a, b = self.drawn(now, (W, H)).astype(int), self.drawn(was, (W, H)).astype(int)
                self.assertEqual(np.abs(a - b).max(), 0, name)
                if change is by_hand:
                    seen = np.argwhere(a.max(2) > 60)
                    (y0, x0), (y1, x1) = seen.min(0), seen.max(0)
                    self.assertEqual(look(a[y0 + 2:y1 - 1, x0 + 2:x1 - 1]), LOOK, name)

    def pair(self, path, plain, change, stored, kind="image"):
        out, ids = [], []
        for i, f in enumerate((path, plain)):
            p, c = level_with(f, kind, stored)
            change(p, c)
            project.refresh_duration(p)
            out.append(project.load(old_file(project.link(p), self.tmp, f"pair{i}"), keep_original=False))
            ids.append(c["id"])
            if i == 0:
                self.report = project.turned
        return out, ids

    def test_put_in_with_its_upright_size(self):
        """剪映's drafts say the size a file has the right way up. Such a video was always shown right: nothing changes. Such a photo lay
        squeezed: as with any other, only one that nobody adjusted is put upright."""
        for change, n in ((lambda p, c: None, (1, 0)), *((fn, (0, 1)) for fn in ADJUSTED.values())):
            (now, was), _ids = self.pair(self.photos[6], bare(self.photos[6], self.tmp), change, UP)
            self.assertEqual((len(self.report.up), len(self.report.kept)), n)
            a, b = self.drawn(now, (W, H), 300_000).astype(int), self.drawn(was, (W, H), 300_000).astype(int)
            self.assertEqual(np.abs(a - b).max() == 0, n == (0, 1))
            if n == (1, 0):
                x0, x1 = round(W / 2 - H * UP[0] / UP[1] / 2), round(W / 2 + H * UP[0] / UP[1] / 2)
                self.assertEqual(look(a[:, x0 + 1:x1 - 1]), LOOK)
        for change in (lambda p, c: None, _stretched, _masked):
            p, c = level_with(self.videos[90], "video", UP)
            change(p, c)
            back = project.load(old_file(p, self.tmp, "video-up"), keep_original=False)
            self.assertEqual((project.turned.up, project.turned.kept), ([], []))
            m = next(x for x in project.all_clips(back) if x["id"] == c["id"])["media"]
            self.assertEqual((m["width"], m["height"], "as_stored" in m), (*UP, False))

    def test_a_video_that_is_upside_down(self):
        """ffmpeg turned it, and its size is the same either way: it was always shown right. It is no clip that was put upright, nor one
        that was not, and an older program can still open the project."""
        for change in (lambda p, c: None, _stretched, _masked):
            p, c = level_with(self.videos[180], "video", UP)
            change(p, c)
            path = old_file(p, self.tmp, "upside-down")
            back = project.load(path, keep_original=False)
            self.assertEqual((project.turned.up, project.turned.kept, upright.kept(back)), ([], [], []))
            project.save(back, path)
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["min_reader"], project.MIN_READER)

    def test_an_older_program_opens_what_only_kept_its_look(self):
        """... with the file in the material library too, as every import leaves it."""
        for change, need in ((_turned, project.MIN_READER), (lambda p, c: None, project.UPRIGHT_READER)):
            for kind, path in (("image", self.photos[6]), ("video", self.videos[90])):
                p, c = level_with(path, kind)
                change(p, c)
                library.add_from_project(p)
                self.assertEqual(len(p["library"]["items"]), 1)
                file = old_file(project.link(p), self.tmp, "in-library")
                project.save(project.load(file, keep_original=False), file)
                with open(file, encoding="utf-8") as fh:
                    saved = json.load(fh)
                self.assertEqual(saved["min_reader"], need, f"{kind}, {need}")
                it = saved["library"]["items"][0]
                self.assertEqual((it["width"], it["height"], it["turn"]), (*UP, 90), "it is put in upright from now on")

    def test_a_compound_that_is_a_mask_or_a_source(self):
        """What is in it keeps its look, untouched as it is: turned, it would cut or colour something else than before - also when the
        compound is shown as well."""
        def mask(p, kid):
            cut = {"kind": "compound", "compound_id": kid, "matte": "luma", "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0,
                   "feather": 0.0, "invert": False}
            other(p)["mask"] = cut

        def source(p, kid):
            k = other(p)
            e = edit.add_effect(p, k["id"], "builtin:split_tone")
            edit.set_effect_source(p, k["id"], e["id"], "shadows", "compound")
            edit.set_effect_source_media(p, k["id"], e["id"], "shadows", compound=(kid, p["compounds"][kid]))

        def shared(p, kid):
            edit.new_vfx_node(p, "shared", sources={"n1": {"kind": "compound", "compound_id": kid, "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}})

        def nested(p, kid):
            """(as a compound that is in the one that cuts)"""
            c = next(x for t in p["tracks"] for x in t["clips"] if x.get("compound_id") == kid)
            mask(p, edit.make_compound(p, p, [c["id"]])["compound_id"])
        for name, use in (("a mask", mask), ("a source", source), ("a shared node's", shared), ("in a mask", nested)):
            for shown in (True, False) if use is not nested else (True,):
                def change(p, c):
                    k = edit.make_compound(p, p, [c["id"]])
                    kid = k["compound_id"]
                    use(p, kid)
                    if not shown:
                        edit.delete(p, k["id"])
                with self.subTest(name, shown=shown):
                    now, was = self.both("image", self.photos[6], bare(self.photos[6], self.tmp), change)
                    self.assertEqual((len(self.report.up), len(self.report.kept)), (0, 1))
                    a, b = self.drawn(now, (W, H)).astype(int), self.drawn(was, (W, H)).astype(int)
                    self.assertEqual(np.abs(a - b).max(), 0)

    def test_what_cannot_be_told_is_left_alone(self):
        def words(text):
            def fn(p, c):
                other(p)["expr"] = {"transform.x": text}
            return fn
        cases = {"moved": lambda p, c: c["transform"].update(x=0.1), "only smaller": lambda p, c: c["transform"].update(scale=0.5),
                 "flipped": lambda p, c: c["transform"].update(flip_h=True), "a key nobody knows": lambda p, c: c.update(from_the_future={"a": 1}),
                 "a transform nobody knows": lambda p, c: c["transform"].update(from_the_future=2), "a mask switched off": lambda p, c: c.update(mask=dict(RECT, enabled=False)),
                 "named by an expression": words('layer("phone").x'), "counted by an expression": words("layer(1).x"),
                 "a size that is neither": lambda p, c: c["media"].update(width=640, height=200)}
        for name, change in cases.items():
            self.both("image", self.photos[6], self.photos[1], change)
            self.assertEqual((len(self.report.up), len(self.report.kept)), (0, 1), name)

    def test_a_picture_that_is_a_mask_or_a_source(self):
        def mask(p, c):
            k = other(p)
            c["media"].update(path=self.photos[1])
            k["mask"] = {"kind": "image", "image": self.now, "img_w": UP[1], "img_h": UP[0], "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0,
                         "feather": 0.0, "invert": False, "matte": "luma"}
        seen = []
        for path in (self.photos[6], bare(self.photos[6], self.tmp)):
            self.now = path
            now, _was = self.both("image", self.photos[1], self.photos[1], mask)
            seen.append(self.drawn(now, (W, H)).astype(int))
        self.assertEqual(np.abs(seen[0] - seen[1]).max(), 0)

    def test_half_turned_photos(self):
        """One that is upside down has the same size either way: it is the file's age that tells."""
        for touched in (False, True):
            change = _turned if touched else lambda p, c: None
            now, was = self.half(change)
            self.assertEqual((len(self.report.up), len(self.report.kept)), (0, 1) if touched else (1, 0))
            a, b = self.drawn(now, (W, H)).astype(int), self.drawn(was, (W, H)).astype(int)
            self.assertEqual(np.abs(a - b).max() == 0, touched)

    def half(self, change):
        out = []
        for i, f in enumerate((self.photos[3], bare(self.photos[3], self.tmp))):
            p, c = level_with(f, "image", UP)
            change(p, c)
            out.append(project.load(old_file(project.link(p), self.tmp, f"half{i}"), keep_original=False))
            if i == 0:
                self.report = project.turned
        return out

    def test_projects_without_any(self):
        p, _c = level_with(self.photos[1], "image", UP)
        project.load(old_file(p, self.tmp, "none"))
        self.assertEqual((project.turned.up, project.turned.kept, project.turned.no_copy), ([], [], False))

    def test_saved_and_opened_again(self):
        """What was decided stays decided; and nothing is said a second time."""
        for change, n in ((_turned, (0, 1)), (lambda p, c: None, (1, 0))):
            now, _was = self.both("image", self.photos[6], self.photos[1], change)
            self.assertEqual((len(self.report.up), len(self.report.kept)), n)
            path = os.path.join(self.tmp, "again", "again.kiasecut.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            project.save(now, path)
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["min_reader"], project.UPRIGHT_READER if n[0] else project.MIN_READER, "one that is upright is not for an older program")
            back = project.load(path)
            self.assertEqual((project.turned.up, project.turned.kept), ([], []))
            self.assertEqual(np.abs(self.drawn(now, (W, H)).astype(int) - self.drawn(back, (W, H))).max(), 0)

    def test_put_in_by_an_older_program_since(self):
        """An older program can open and save a project that has no turned file, and put one in: its size tells."""
        p, c = level_with(self.photos[6], "image")
        path = old_file(p, self.tmp, "since", version=project.VERSION)
        project.load(path, keep_original=False)
        self.assertEqual(project.turned.up, [c["id"]])

    def test_file_that_is_not_there(self):
        """Nothing is decided until it is; then as if it had been there."""
        gone = os.path.join(self.tmp, "later.jpg").replace("\\", "/")
        for change, n in ((_turned, (0, 1)), (lambda p, c: None, (1, 0))):
            p, c = level_with(gone, "image")
            change(p, c)
            back = project.load(old_file(p, self.tmp, "gone"))
            self.assertEqual((project.turned.up, project.turned.kept), ([], []))
            shutil.copy(self.photos[6], gone)
            got = upright.plan(back)
            self.assertEqual((len(got.up), len(got.kept)), n)
            os.remove(gone)


class Fixing(Files):
    """照原檔方向修正."""

    def kept_clip(self, change, kind="image", stored=(UP[1], UP[0])):
        path = self.photos[6] if kind == "image" else self.videos[90]
        p, c = level_with(path, kind, stored)
        change(p, c)
        back = project.load(old_file(project.link(p), self.tmp, "fix"), keep_original=False)
        (_kid, c), = upright.kept(back)
        return back, c

    def fixed(self, p, c):
        h = edit.History(p)
        before = json.loads(project.dumps(p))
        h.do("照原檔方向修正", lambda root: edit.fix_upright(root, [c["id"]]))
        self.assertEqual(upright.kept(p), [])
        a = self.drawn(p, (W, H))
        h.undo()
        self.assertEqual(json.loads(project.dumps(p))["compounds"], before["compounds"], "undone")
        return a

    def test_a_photo_turned_by_hand(self):
        """(turned as far as it lay: it comes out as big and in the same place, and stands at 0)"""
        p, c = self.kept_clip(lambda p, c: c["transform"].update(rotation=90.0, scale=0.5, x=0.25))
        before = self.drawn(p, (W, H)).astype(int)
        self.assertLess(np.abs(self.fixed(p, c).astype(int) - before).mean(), 1.5)
        edit.fix_upright(p, [c["id"]])
        c = edit.find(p, c["id"])[1]
        self.assertEqual((c["transform"]["rotation"], c["transform"]["x"]), (0.0, 0.25))

    def test_a_photo_put_in_with_its_upright_size(self):
        """(that size is the right one already: it does not change places)"""
        for change, rotation in ((lambda p, c: c["transform"].update(x=0.1), 0.0), (lambda p, c: c["transform"].update(rotation=90.0, x=0.1), 90.0)):
            p, c = self.kept_clip(change, stored=UP)
            self.assertEqual(c["transform"].get("rotation", 0.0), rotation)
            self.assertEqual(upright.library_says(c["media"]), {"turn": 90, "width": UP[0], "height": UP[1]})
            edit.fix_upright(p, [c["id"]])
            c = edit.find(p, c["id"])[1]
            self.assertEqual((c["media"]["width"], c["media"]["height"], c["transform"].get("rotation", 0.0), c["transform"]["scale"]), (*UP, 0.0, 1.0))
            a = self.drawn(p, (W, H))
            seen = np.argwhere(a.max(2) > 60)
            (y0, x0), (y1, x1) = seen.min(0), seen.max(0)
            self.assertAlmostEqual((x1 - x0) / (y1 - y0), UP[0] / UP[1], delta=0.03)
            self.assertEqual(look(a[y0 + 1:y1, x0 + 2:x1 - 1]), LOOK)

    def test_a_video_stretched_back(self):
        k = (UP[0] / UP[1]) ** 2
        p, c = self.kept_clip(lambda p, c: c["transform"].update(scale=k, scale_y=1.0), "video")
        before = self.drawn(p, (W, H)).astype(int)
        self.assertLess(np.abs(self.fixed(p, c).astype(int) - before).mean(), 1.5)
        edit.fix_upright(p, [c["id"]])
        self.assertNotIn("scale_y", edit.find(p, c["id"])[1]["transform"])

    def test_the_rest_stays(self):
        p, c = self.kept_clip(lambda p, c: (_masked(p, c), c["transform"].update(x=0.3, scale=0.8)))
        edit.fix_upright(p, [c["id"]])
        c = edit.find(p, c["id"])[1]
        self.assertEqual((c["transform"]["x"], c["transform"]["scale"], c["mask"]["w"]), (0.3, 0.8, 0.5))
        self.assertEqual((c["media"]["width"], c["media"]["height"]), UP)


class Backups(Files):
    def test_copies(self):
        p, _c = level_with(self.photos[6], "image")
        path = old_file(p, self.tmp, "mine")
        folder = os.path.join(os.path.dirname(path), "Backup")
        with open(path, "rb") as fh:
            first = fh.read()
        project.load(path)
        project.load(path)                                       # (opened, not saved, opened again: the one copy does)
        self.assertEqual(os.listdir(folder), ["mine.v21.kiasecut.json"])
        with open(path, "ab") as fh:                             # an older program went on with it
            fh.write(b" ")
        project.load(path)
        project.load(path)
        names = sorted(os.listdir(folder), key=len)
        self.assertEqual(len(names), 2)
        self.assertRegex(names[1], r"^mine\.v21 \d{4}-\d\d-\d\d \d\d-\d\d-\d\d\.kiasecut\.json$")
        for name, want in zip(names, (first, first + b" ")):
            with open(os.path.join(folder, name), "rb") as fh:
                self.assertEqual(fh.read(), want)
        with mock.patch.object(workspace, "BACKUPS_KEPT", 1):    # ... and the ordinary backups' limit does not count them
            for i in range(3):
                shutil.copy(path, os.path.join(folder, f"mine 2026-01-0{i + 1} 10-00-00.kiasecut.json"))
            workspace.make_backup(path, "test")
        self.assertEqual([n for n in names if not os.path.exists(os.path.join(folder, n))], [])

    def test_no_copy_no_change(self):
        p, _c = level_with(self.photos[6], "image")
        path = old_file(p, self.tmp, "full")
        before = self.drawn(project.link(level_with(bare(self.photos[6], self.tmp), "image")[0]), (W, H))
        with mock.patch("shutil.copy2", side_effect=OSError(28, "No space left on device")):
            now = project.load(path)
        self.assertTrue(project.turned.no_copy)
        self.assertEqual((project.turned.up, project.turned.kept), ([], []))
        self.assertEqual(np.abs(self.drawn(now, (W, H)).astype(int) - before).max(), 0)


if __name__ == "__main__":
    unittest.main()
