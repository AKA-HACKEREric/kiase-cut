"""Files that KiaseCut's renderer needs for an export and cannot read (unread.py): which are looked at - held against what the renderer asks for,
frame by frame -, what an export without them looks like, and that one that finds out later says so."""
import collections
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
from PIL import Image  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402

from kiasecut import assets, audiomix, components, nodegraph, project, render, renderexport, transitions, unread, upright  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402
from test_mlt_unread import clip, compound, project_of, track  # noqa: E402
from test_upright import S, UP  # noqa: E402

APP = QGuiApplication.instance() or QGuiApplication([])
FPS, (W, H) = 10, UP
BOX = {"cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0}
CROSS = {"id": "cross", "duration_us": S, "align": "center"}


def keys(*at):
    return {"keys": [[int(t * S), v, 0, 0, 0, 0] for t, v in at]}


def picture(path):
    return dict(BOX, kind="image", image=path, img_w=W, img_h=H)


def film(path):
    return dict(BOX, kind="video", video=path, vid_w=W, vid_h=H, vid_dur=S)


def graph(src, linked=True):
    """A node effect whose result is the source src (linked: else the source is left lying about)."""
    e = nodegraph.new_effect("g")
    n = nodegraph.add_node(e["graph"], {"type": nodegraph.SOURCE, "kind": src["kind"]}, base="s")
    out = next(i for i, x in e["graph"]["nodes"].items() if x["type"] == nodegraph.OUTPUT)
    if linked:
        e["graph"]["links"] = [{"from": n, "to": out, "socket": "src"}]
    e["sources"] = {n: src}
    return e


def shape(cid, **paint):
    c = clip(cid, "drawn.svg")
    c["asset"] = assets.normalize({"family": "rect", "w": W, "h": H, **paint})
    return c


def joined(a, b, **comps):
    """a and b on one track with a one-second transition between them."""
    n = iter(range(99))
    p = project_of(track("t", a, dict(b, transition=dict(CROSS))))
    p["compounds"]["cross"] = transitions.builtin("fade", lambda: f"tx{next(n)}")
    p["compounds"].update(comps)
    transitions.settle(p)
    return p


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def picture(self, name, whole=True, ext=".png"):
        path = f"{self.tmp}/{name}{ext}"
        Image.new("RGB", (W, H), (0, 0, 230)).save(path)
        if not whole:
            with open(path, "r+b") as fh:
                fh.truncate(45)
        return path

    def export(self, p, first=0, last=9, **more):
        r = renderexport.export(p, f"{self.tmp}/seq.png", (W, H), FPS, first, last, {}, cache_dir=f"{self.tmp}/cache",
                                spec={"format": "png_seq", "alpha": True}, **more)
        middle = []
        for name in sorted(os.listdir(r["done"])):
            with Image.open(os.path.join(r["done"], name)) as im:
                middle.append(im.convert("RGBA").getpixel((W // 2, H // 2)))
        return r["errors"], middle


class AsDrawn(Folder):
    """uses() names a file on just the frames on which the renderer asks for it."""

    def asked(self, p, first, last):
        """{file: frames} that the renderer (the one without a graphics card) reads."""
        got, now = collections.defaultdict(set), [0]

        def video(path, _us, w, h):
            got[upright.path_of(path)].add(now[0])
            im = QImage(max(1, w), max(1, h), QImage.Format_ARGB32_Premultiplied)
            im.fill(QColor("green"))
            return im
        real, paint = render.Renderer.image, assets._picture
        view = json.loads(json.dumps(p))
        with mock.patch.object(render.Renderer, "image", lambda r, path, w, h: got[upright.path_of(path)].add(now[0]) or real(r, path, w, h)), \
                mock.patch.object(assets, "_picture", lambda path: got[upright.path_of(path)].add(now[0]) or paint(path)):
            r = render.Renderer(video)
            for now[0] in range(first, last + 1):
                r.render(view, now[0], W, H, alpha=True)
            self.assertEqual(r.errors, [])
            r.close()
        return dict(got)

    def check(self, p, *files, first=0, last=9, faint=()):
        """files: the very ones that are read. faint: frames on which one may be listed and not read (as good as see-through there)."""
        p["fps"] = FPS
        read = self.asked(p, first, last)
        said = collections.defaultdict(set)
        for u in unread.uses(json.loads(json.dumps(p)), FPS, first, last):
            if u.picture:
                said[u.path].update(range(u.first, u.end))
        self.assertEqual(set(read), set(files))
        self.assertEqual({k: sorted(v.difference(faint) | read.get(k, set())) for k, v in said.items()}, {k: sorted(v) for k, v in read.items()})
        self.assertEqual({k: v - said[k] for k, v in read.items() if v - said[k]}, {}, "read and not listed")

    def test_masks(self):
        a, m, v = self.picture("a"), self.picture("m"), f"{self.tmp}/v.mp4"
        self.check(project_of(track("t", dict(clip("a", a), mask=picture(m)))), a, m)
        self.check(project_of(track("t", dict(clip("a", a), mask=film(v)))), a, v)
        self.check(project_of(track("t", dict(clip("a", a), mask=dict(picture(m), enabled=False)))), a)
        self.check(project_of(track("t", dict(clip("a", a), mask=dict(picture(m), kind="rect", video=v)))), a)          # (kept from before)

    def test_a_track_as_a_mask(self):
        a, m, n = self.picture("a"), self.picture("m"), self.picture("n")
        cut = dict(clip("a", a), mask=dict(BOX, kind="track", track_id="m"))
        self.check(project_of(track("t", cut), track("m", clip("m", m, start=S // 2), clip("n", n, start=5 * S), reference=True)), a, m)
        self.check(project_of(track("t", cut), track("m", clip("m", m), hidden=True)), a)
        only = dict(clip("m", m), matte_only=True)
        self.check(project_of(track("t", cut), track("m", only)), a, m)
        self.check(project_of(track("t", clip("a", a)), track("m", only)), a)

    def test_a_compound_as_a_mask(self):
        a, m, n, o = (self.picture(x) for x in "amno")
        for off in (0, 3 * S // 10, -3 * S // 10):
            with self.subTest(off):
                p = project_of(track("t", dict(clip("a", a), mask=dict(BOX, kind="compound", compound_id="cut", t_off=off))))
                half = S // 2
                p["compounds"]["cut"] = {"name": "cut", "width": W, "height": H, "duration_us": S, "tracks": [
                    track("in", clip("m", m, length=half), clip("n", n, start=half, length=half)), track("off", clip("o", o), hidden=True)]}
                self.check(p, a, m, n)

    def test_effects(self):
        a, m, v = self.picture("a"), self.picture("m"), f"{self.tmp}/v.mp4"
        r = render.Renderer(None)
        self.addCleanup(r.close)
        if r.engine() is None:
            self.skipTest("nothing here runs effects")
        self.check(project_of(track("t", dict(clip("a", a), effects=[graph(picture(m))]))), a, m)
        self.check(project_of(track("t", dict(clip("a", a), effects=[graph(film(v))]))), a, v)
        self.check(project_of(track("t", dict(clip("a", a), effects=[graph(picture(m), linked=False)]))), a)
        self.check(project_of(track("t", dict(clip("a", a), effects=[dict(graph(picture(m)), disabled=True)]))), a)
        self.check(project_of(track("t", dict(clip("a", a), effects=[dict(graph(picture(m)), mix=0.0)]))), a)

    def test_paints(self):
        f, s = self.picture("f"), self.picture("s")
        both = {"fill_image": f, "stroke_image": s, "stroke": 8}
        for paint, files in (({"fill_type": "image", "stroke_on": True, "stroke_type": "image"}, [f, s]), ({"fill_type": "image"}, [f]),
                             ({"fill_type": "image", "fill": False, "stroke_on": True, "stroke_type": "image"}, [s]), ({"stroke_type": "image"}, [])):
            with self.subTest(paint):
                p = project_of(track("t", shape("s", **both, **paint)))
                assets._PICTURES.clear()
                self.assertEqual(sorted(self.asked(p, 0, 0)), sorted(files))
                self.assertEqual(sorted((u.path, u.role) for u in unread.uses(p, FPS, 0, 0)), sorted((x, "fill" if x == f else "stroke") for x in files))

    def test_a_solid_s_surface_and_a_particle_s_picture(self):
        s = self.picture("s")
        solid = dict(shape("s"), solid={"on": True, "depth": 10.0, "surface": s, "surface_info": {"kind": "image", "width": W, "height": H}})
        said = lambda p: [(u.path, u.role) for u in unread.uses(p, FPS, 0, 9)]
        p = project_of(track("t", solid))
        self.assertEqual(said(p), [])                                    # (flat where there is no camera)
        p["camera"] = {"on": True}
        self.assertEqual(said(p), [(s, "surface")])
        self.assertEqual(said(project_of(track("t", compound("k", track("in", solid), camera={"on": True})))), [(s, "surface")])
        dots = clip("p", "drawn.svg")
        for look, files in (("圖片", [(s, "sprite")]), ("星芒", [])):
            dots["asset"] = dict(assets.make(assets.get("particle.system"), "#ffffff", "#000000", W, H), pt_look=look, pt_sprite_image=s)
            self.assertEqual(said(project_of(track("t", dots))), files)

    def test_transitions(self):
        a, b = self.picture("a"), self.picture("b")
        for first, last in ((0, 19), (0, 7), (12, 19), (3, 6), (17, 19)):       # (10 is the cut; both show from 5 to 14)
            with self.subTest(first=first):
                p = joined(clip("a", a), clip("b", b, start=S))
                self.check(p, *([a] if first < 15 else []), *([b] if last >= 5 else []), first=first, last=last, faint=(5, 14))

    def test_a_transition_of_compounds_holds_their_ends(self):
        """(neither has more than it shows: the last frame of the one and the first of the other are held in the overlap)"""
        a, b, c, d = (self.picture(x) for x in "abcd")
        half = S // 2
        two = lambda x, y: track("in", clip("1" + x[-5], x, length=half), clip("2" + x[-5], y, start=half, length=half))
        ka, kb = compound("ka", two(a, b)), compound("kb", two(c, d), start=S)
        ka["compound"]["duration_us"] = kb["compound"]["duration_us"] = S
        self.check(joined(ka, kb), a, b, c, d, last=19, faint=(5, 14))
        self.check(joined(ka, kb), b, c, first=12, last=14, faint=(14,))

    def test_an_export_of_sound_alone_draws_nothing(self):
        p = project_of(track("t", dict(clip("a", "a.png"), mask=picture("m.png"))), track("s", clip("v", "v.mp4", "video")))
        all_of = lambda **spec: [(u.path, u.picture) for u in unread.uses(p, FPS, 0, 9, *renderexport.has(p, spec))]
        self.assertEqual(all_of(format="wav"), [("v.mp4", False)])
        self.assertEqual(all_of(format="wav", stems="wav"), [("v.mp4", False)])
        self.assertEqual(all_of(), [("m.png", True), ("a.png", True), ("v.mp4", True)])
        p["tracks"][1]["hidden"] = True
        self.assertEqual(all_of(audio=False), [("m.png", True), ("a.png", True)])
        self.assertEqual(all_of(format="gif"), [("m.png", True), ("a.png", True)])
        self.assertEqual(all_of(audio=False, stems="wav")[2:], [("v.mp4", False)])

    def test_what_is_seen_through_or_not_at_all(self):
        a, z = self.picture("a"), self.picture("z")
        off = clip("z", z)
        off["transform"]["opacity"] = 0.0
        self.check(project_of(track("t", clip("a", a)), track("u", off)), a)
        self.check(project_of(track("t", clip("a", a)), track("u", compound("k", track("in", clip("z", z)), transform=off["transform"]))), a)
        fading = clip("z", z)
        fading["transform"]["opacity"] = keys((0, 1.0), (0.2, 1.0))
        self.check(project_of(track("t", fading)), z)

    def test_moments(self):
        """A compound that is frozen, by its clip or by an effect, and one shown in steps, from frame 7 on."""
        a, b = self.picture("a"), self.picture("b")
        inner = track("in", clip("a", a, length=S // 2), clip("b", b, start=S // 2, length=S // 2))
        self.check(project_of(track("t", compound("k", inner, freeze={"on": True, "src_us": 7 * S // 10}))), b)
        self.check(project_of(track("t", compound("k", inner, effects=[{"id": "f", "filter": project.FREEZE_FILTER, "params": {}}]))), a)
        steps = [{"id": "f", "filter": project.TIME_FILTER, "params": {"fps": 2.5}}]                    # (at 0, 0.4 and 0.8 s)
        self.check(project_of(track("t", compound("k", inner, effects=steps))), a, b, first=7)


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class Exported(Folder):
    def ask(self, p, first=0, last=9):
        """What the window and the command line do: (the [Use] that cannot be read, the export without them)."""
        found = unread.unreadable(unread.uses(p, FPS, first, last))
        unread.do_without(p, {u.path for u in found})
        return found, self.export(p, first, last)

    def test_a_clip_is_empty(self):
        good, bad = self.picture("good"), self.picture("bad", whole=False)
        junk = f"{self.tmp}/junk.mp4"
        with open(junk, "wb") as fh:
            fh.write(b"x" * 200)
        for path, kind in ((bad, "image"), (junk, "video")):
            with self.subTest(kind):
                found, (errors, seen) = self.ask(project_of(track("t", clip("a", good, length=S // 2), dict(clip("b", path, kind, start=S // 2, length=S // 2), blend="screen"))))
                self.assertEqual([(u.path, u.first, u.end) for u in found], [(path, 5, 10)])
                self.assertEqual((errors, seen), ([], [(0, 0, 230, 255)] * 5 + [(0, 0, 0, 0)] * 5))

    def test_beside_a_transition(self):
        """The other clip goes on fading as it did; only the broken one is not there."""
        good, bad = self.picture("good"), self.picture("bad", whole=False)
        p = joined(clip("a", good), clip("b", bad, start=S))
        found, (errors, seen) = self.ask(p, 0, 7)                        # (the broken one begins after them, and shows from 5 on)
        self.assertEqual([(u.first, u.end) for u in found], [(5, 8)])
        self.assertEqual((errors, seen[:5]), ([], [(0, 0, 230, 255)] * 5))
        alphas = [px[3] for px in seen[5:]]
        self.assertEqual(alphas, sorted(alphas, reverse=True))
        self.assertTrue(all(px[0] == 0 for px in seen), seen)            # (no magenta)
        self.assertLess(alphas[-1], 255)

    def test_the_object_that_cuts_a_group(self):
        """Its bottom track is still the one that cuts, not the next."""
        good, bad = self.picture("good"), self.picture("bad", whole=False)
        g = dict(clip("g", ""), type="group", tracks=[track("cut", clip("c", bad)), track("body", clip("b", good)), track("top", clip("d", good))],
                 matte={"on": True, "show": False, "invert": False, "body": True})
        del g["media"]
        p = project.new(W, H, FPS)
        p["tracks"] = [track("t", g)]
        project.adopt_groups(p, p["tracks"])
        project.link(p)
        project.refresh_duration(p)
        found, (errors, seen) = self.ask(p)
        self.assertEqual((len(found), errors, set(seen)), (1, [], {(0, 0, 0, 0)}))

    def test_a_picture_given_to_a_component(self):
        """One of which not even the size can be read: the component's own picture was shown in its place, without a word."""
        good, junk = self.picture("good"), f"{self.tmp}/junk.png"
        with open(junk, "wb") as fh:
            fh.write(b"x" * 200)
        for value, empty in ((junk, range(10)), (keys((0, ""), (0.5, junk)), range(5, 10))):
            with self.subTest(value):
                c = compound("k", track("in", clip("a", good)), params={"pic": value})
                c["compound"].update(component=True, params=[{"id": "pic", "name": "pic", "kind": "image", "binds": [["a", "source"]]}])
                self.assertIs(components.of_clip(c), c["compound"])
                found, (errors, seen) = self.ask(project_of(track("t", c)))
                self.assertEqual([(u.path, u.first, u.end) for u in found], [(junk, empty[0], 10)])
                self.assertEqual((errors, [i for i, px in enumerate(seen) if px == (0, 0, 0, 0)]), ([], list(empty)))

    def test_a_mask_s_picture_is_told_once(self):
        """Not empty: as the renderer has it (what it should be is not decided)."""
        good, bad = self.picture("good"), self.picture("bad", whole=False)
        p = project_of(track("t", dict(clip("a", good), mask=picture(bad))))
        before = self.export(json.loads(json.dumps(p)))
        self.assertEqual(before[0], ["讀不到畫面：bad.png"])
        found, (errors, seen) = self.ask(p)
        self.assertEqual([(u.path, u.role) for u in found], [(bad, "mask")])
        self.assertEqual((errors, seen), ([], before[1]))

    def test_one_that_was_not_asked_about_is_told(self):
        good, bad = self.picture("good"), self.picture("bad", whole=False)
        junk = f"{self.tmp}/junk.mp4"
        with open(junk, "wb") as fh:
            fh.write(b"x" * 200)
        for name, c in (("image", clip("a", bad)), ("fill", shape("s", fill_type="image", fill_image=bad)), ("video", clip("a", junk, "video"))):
            with self.subTest(name):
                self.assertEqual(self.export(project_of(track("t", c)))[0], [f"讀不到畫面：{'junk.mp4' if name == 'video' else 'bad.png'}"])
        self.assertEqual(self.export(project_of(track("t", clip("a", good))))[0], [])
        self.assertEqual(self.export(project_of(track("t", shape("s", fill_type="image", fill_image=good))))[0], [])

    def test_a_video_s_file_is_told_once(self):
        """Its picture and its sound are one file; and one that was asked about is not told of again."""
        path = f"{self.tmp}/v.mp4"
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=red:s={W}x{H}:r=10:d=1", "-f", "lavfi", "-i", "sine=d=1", "-shortest", path],
                       check=True, timeout=60)
        with open(path, "wb") as fh:
            fh.write(b"x" * 200)
        p = project_of(track("t", clip("v", path, "video")))
        spec = {"format": "mp4_h264"}
        run = lambda: renderexport.export(p, f"{self.tmp}/o.mp4", (W, H), FPS, 0, 9, {"crf": 20, "preset": "ultrafast"}, cache_dir=f"{self.tmp}/cache", spec=spec)["errors"]
        self.assertEqual(run(), ["讀不到畫面：v.mp4"])
        spoilt = types.SimpleNamespace(unheard={path: "why"})            # (its sound, had the mixer said so too)
        self.assertEqual(renderexport._unheard(spoilt, p, FPS, 0, 9), ["讀不到聲音：v.mp4"])
        self.assertEqual(renderexport._unheard(spoilt, p, FPS, 0, 9, ["讀不到畫面：v.mp4"]), [])
        unread.do_without(p, [path])
        self.assertEqual(run(), [])
        self.assertEqual(audiomix.sources(p["tracks"]), [])              # (nor does anything try to read its sound)

    def test_a_sound(self):
        """(a broken sound was told when the export was done: now it is asked about, and not told a second time)"""
        path, good = f"{self.tmp}/s.wav", self.picture("good")
        with open(path, "wb") as fh:
            fh.write(b"x" * 200)
        p = project_of(track("t", clip("a", good)), track("聲", clip("s", path, "audio"), kind="audio"))
        run = lambda: renderexport.export(p, f"{self.tmp}/o.mp4", (W, H), FPS, 0, 9, {"crf": 20, "preset": "ultrafast"}, cache_dir=f"{self.tmp}/cache",
                                          spec={"format": "mp4_h264"})["errors"]
        self.assertEqual(run(), ["讀不到聲音：s.wav"])
        found = unread.unreadable(unread.uses(p, FPS, 0, 9))
        self.assertEqual(unread.lines(found, str), [path, "    軌道「聲」 0 – 10（聲音）"])
        unread.do_without(p, [path])
        self.assertEqual(run(), [])


class Looking(Folder):
    def test_each_file_once(self):
        a, b = self.picture("a"), self.picture("b", whole=False)
        p = project_of(track("t", clip("a", a), clip("a2", a, start=S), clip("b", b, start=2 * S)), track("u", dict(clip("c", a), mask=picture(b))))
        looked, real = [], unread._readable
        with mock.patch.object(unread, "_readable", lambda *x: looked.append(x) or real(*x)):
            found = unread.unreadable(unread.uses(p, FPS, 0, 29))
        self.assertEqual(sorted(looked), [(a, "image"), (b, "image")])
        self.assertEqual({u.path for u in found}, {b})

    def test_one_decoded_before_is_not_decoded_again(self):
        """(a big project was decoded a second time for every export)"""
        a = self.picture("a")
        used = unread.uses(project_of(track("t", clip("a", a))), FPS, 0, 9)
        render.Mips(a).at(W, H)                                          # (the preview)
        with mock.patch.object(upright, "reader", side_effect=AssertionError("read again")):
            self.assertEqual(unread.unreadable(used), [])
        self.picture("a", whole=False)
        self.assertEqual(len(unread.unreadable(used)), 1)

    def test_stopped(self):
        used = unread.uses(project_of(track("t", *(clip(str(i), self.picture(str(i)), start=i * S) for i in range(4)))), FPS, 0, 39)

        def tick(i, _n):
            if i == 1:
                raise RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            unread.unreadable(used, tick)

    def test_a_picture_too_big_for_the_renderer(self):
        """It is whole, and the renderer has no picture of it (Qt's limit, here made small): it is said to be too big."""
        from PySide6.QtGui import QImageReader
        path = f"{self.tmp}/big.png"
        Image.new("RGB", (700, 500), (0, 0, 230)).save(path)             # (1.3 MB)
        limit = QImageReader.allocationLimit()
        self.addCleanup(QImageReader.setAllocationLimit, limit)
        used = unread.uses(project_of(track("甲", clip("a", path))), FPS, 0, 9)
        QImageReader.setAllocationLimit(1)
        self.assertEqual(unread.lines(unread.unreadable(used), str), [path + "（圖片太大：700×500）", "    軌道「甲」 0 – 10"])
        QImageReader.setAllocationLimit(limit)
        self.assertEqual(unread.unreadable(used), [])


if __name__ == "__main__":
    unittest.main()
