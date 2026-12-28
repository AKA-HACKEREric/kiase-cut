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

from kiasecut import assets, audiomix, components, dsp, impulse, nodegraph, project, render, renderexport, transitions, unread, upright, vector  # noqa: E402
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

    def test_a_filter_clip_that_holds_what_is_under_it(self):
        """凍結 / 降低幀數 on an adjustment clip: the tracks below as they were before the first frame exported."""
        a, b = self.picture("a"), self.picture("b")
        for effect, files in (({"filter": project.FREEZE_FILTER, "params": {}}, {a}), ({"filter": project.TIME_FILTER, "params": {"fps": 2.5}}, {a, b})):
            with self.subTest(effect["filter"]):
                over = {"id": "f", "type": "filter", "name": "f", "start_us": 0, "duration_us": S, "effects": [dict(effect, id="e")], "transform": {}}
                p = project_of(track("t", clip("a", a, length=S // 2), clip("b", b, start=S // 2, length=S // 2)), track("f", over))
                read = self.asked(p, 7, 9)
                self.assertEqual(set(read), {a, b})                      # (b: under it, before it draws over that)
                self.assertEqual({u.path for u in unread.uses(p, FPS, 7, 9)}, {a, b})
                self.assertEqual({u.path for u in unread.uses(p, FPS, 7, 9) if u.first == 7 and u.path == a}, {a})

    def test_what_a_clip_draws_of_other_moments(self):
        """殘影, 軌跡, 動態模糊 and 時間降噪 draw a clip again as it was before (or will be): on frames 5 to 9 its first half as well."""
        a, b = self.picture("a"), self.picture("b")
        inner = track("in", clip("a", a, length=S // 2), clip("b", b, start=S // 2, length=S // 2))
        # (faint: what 時間降噪 drew for the frame before is not read again)
        for name, params, faint in (("builtin:echo", {"copies": 1, "delay": 3.0}, ()), ("builtin:echo", {"copies": 1, "delay": 3.0, "show_clip": False}, ()),
                                    ("builtin:echo", {"copies": 1, "delay": -3.0}, ()), ("builtin:trail", {"length": 0.35, "samples": 7}, (8, 9)),
                                    (project.TEMPORAL_DENOISE_FILTER, {"frames": 2}, range(10)), (project.MOTION_BLUR_FILTER, {"shutter": 720.0, "samples": 8}, (5, 6))):
            for first, last in ((0, 9), (5, 9), (0, 3)):
                with self.subTest(name, params=params, first=first):
                    p = project_of(track("t", compound("k", inner, effects=[{"id": "e", "filter": name, "params": params}])))
                    p["fps"] = FPS
                    read, said = self.asked(p, first, last), collections.defaultdict(set)
                    for u in unread.uses(p, FPS, first, last):
                        said[u.path].update(range(u.first, u.end))
                    self.assertEqual(set(said), set(read))
                    self.assertEqual({k: v - said[k] for k, v in read.items() if v - said[k]}, {}, "read and not listed")
                    self.assertEqual({k: said[k] - v - set(faint) for k, v in read.items() if said[k] - v - set(faint)}, {}, "listed and not read")

    def test_solo_and_where_a_compound_begins(self):
        said = lambda p: [(u.path, u.first, u.end, u.picture) for u in unread.uses(p, FPS, 0, 9)]
        p = project_of(track("a", clip("a", "a.wav", "audio"), kind="audio"), track("b", clip("b", "b.wav", "audio"), kind="audio", solo=True))
        self.assertEqual(said(p), [("b.wav", 0, 10, False)])
        a, b = self.picture("a"), self.picture("b")
        inner = track("in", clip("a", a, length=S // 2), clip("b", b, start=S // 2, length=S))
        self.check(project_of(track("t", compound("k", inner, source_start_us=3 * S // 10))), a, b)
        self.assertEqual(said(project_of(track("t", compound("k", inner, source_start_us=3 * S // 10)))), [(a, 0, 2, True), (b, 2, 10, True)])

    def test_a_video_seen_and_heard_in_a_compound_is_named_once(self):
        for effects in ([], [{"id": "e", "filter": "builtin:echo", "params": {"copies": 1, "delay": 3.0}}]):
            p = project_of(track("t", compound("k", track("in", clip("v", "v.mp4", "video")), effects=effects)))
            self.assertEqual([(u.path, u.first, u.end, u.picture) for u in unread.uses(p, FPS, 0, 9)], [("v.mp4", 0, 10, True)])

    def test_see_through_at_every_keyframe(self):
        c = clip("a", "a.png")
        c["transform"]["opacity"] = keys((0, 0.0), (0.5, 0.0))
        self.assertEqual(unread.uses(project_of(track("t", c)), FPS, 0, 9), [])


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
        self.assertEqual(before[0], ["讀不到畫面：bad.png（0.00 – 1.00 秒）"])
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
                self.assertEqual(self.export(project_of(track("t", c)))[0], [f"讀不到畫面：{'junk.mp4' if name == 'video' else 'bad.png'}（0.00 – 1.00 秒）"])
        self.assertEqual(self.export(project_of(track("t", clip("a", good))))[0], [])
        self.assertEqual(self.export(project_of(track("t", shape("s", fill_type="image", fill_image=good))))[0], [])

    def test_a_paint_of_outlines(self):
        """(a path effect paints a shape itself: vector.paint_of)"""
        bad, good = self.picture("bad", whole=False), self.picture("good")
        for path in (bad, good):
            vector.paint_of(assets.at(shape("s", fill_type="image", fill_image=path)["asset"], 0), "fill", W, H)
        self.assertEqual({bad, good} & upright.unread, {bad})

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
        self.assertEqual(run(), ["讀不到畫面：v.mp4（0.00 – 1.00 秒）"])
        spoilt = types.SimpleNamespace(unheard={path: "why"})            # (its sound, had the mixer said so too)
        self.assertEqual(renderexport._unheard(spoilt, p, FPS, 0, 9), ["讀不到聲音：v.mp4"])
        self.assertEqual(renderexport._unheard(spoilt, p, FPS, 0, 9, ["讀不到畫面：v.mp4（0.00 – 1.00 秒）"]), [])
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

    def film(self, name, *more):
        path = f"{self.tmp}/{name}"
        subprocess.run([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={W}x{H}:r=25:d=2", "-f", "lavfi", "-i", "sine=d=2", *more, path],
                       check=True, timeout=60)
        return path

    def test_a_video_that_says_it_has_pictures_and_has_none(self):
        """Its header is whole, the rest was never copied. MLT's reader gives a grey chequered picture for it, and the export said nothing."""
        path = self.film("v.mp4", "-movflags", "+faststart")
        with open(path, "rb") as fh:
            data = fh.read()
        at = data.index(b"mdat") + 4
        with open(path, "wb") as fh:
            fh.write(data[:at] + bytes(len(data) - at))
        p = project_of(track("t", clip("v", path, "video", start=S // 2, length=S // 2)), track("空", dict(clip("a", self.picture("a"), length=S // 2))))
        self.assertEqual(unread.unreadable(unread.uses(p, FPS, 0, 9)), [])      # (only decoding tells)
        errors, seen = self.export(p)
        self.assertEqual((errors, seen[5:]), (["讀不到畫面：v.mp4（0.50 – 1.00 秒）"], [(0, 0, 0, 0)] * 5))

    def test_videos_that_ffmpeg_warns_of_are_not_told_of(self):
        """One that begins in the middle, one with a hole, one cut off, one whose clip is longer than it is."""
        whole = self.film("a.ts")
        with open(whole, "rb") as fh:
            data = fh.read()
        n = len(data) // 188
        for name, part in (("mid.ts", data[188 * (n // 3):]), ("hole.ts", data[:188 * (n // 3)] + data[188 * (n // 2):]), ("cut.ts", data[:188 * (n // 2)])):
            with open(f"{self.tmp}/{name}", "wb") as fh:
                fh.write(part)
        late = self.film("late.mkv", "-output_ts_offset", "0.6")
        for path in (whole, *(f"{self.tmp}/{x}.ts" for x in ("mid", "hole", "cut")), late, self.film("b.mpg"), self.film("one.mp4", "-frames:v", "1")):
            with self.subTest(os.path.basename(path)):
                self.assertEqual(self.export(project_of(track("t", clip("v", path, "video", length=3 * S))), 0, 29)[0], [])

    def lut(self, whole=True):
        path = f"{self.tmp}/{'good' if whole else 'bad'}.cube"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("LUT_3D_SIZE 2\n" + "1 0 0\n" * 8 if whole else "garbage")
        return path

    def test_a_lut(self):
        """A clip's, a node's, and one that is not there: relinking files does not know them."""
        good = self.picture("good")
        def shown(path, node):
            if node:
                e = nodegraph.new_effect("g")
                n = nodegraph.add_node(e["graph"], {"type": nodegraph.FILTER, "ref": "builtin:lut"}, base="l")
                ends = {x["type"]: i for i, x in e["graph"]["nodes"].items()}
                e["graph"]["links"] = [{"from": ends[nodegraph.INPUT], "to": n, "socket": "src"}, {"from": n, "to": ends[nodegraph.OUTPUT], "socket": "src"}]
                e["params"][nodegraph.param_key(n, "file")] = path
            else:
                e = {"id": "l", "filter": "builtin:lut", "params": {"file": path}}
            return project_of(track("t", dict(clip("a", good), effects=[e])))
        for node in (False, True):
            with self.subTest(node=node):
                found, (errors, seen) = self.ask(shown(self.lut(), node))
                self.assertEqual((found, errors, seen[0]), ([], [], (255, 0, 0, 255)))
                for bad in (self.lut(False), f"{self.tmp}/gone.cube"):
                    self.assertEqual(self.export(shown(bad, node))[0], [f"讀不到畫面：{os.path.basename(bad)}（0.00 – 1.00 秒）"])
                    found, (errors, seen) = self.ask(shown(bad, node))
                    self.assertEqual((unread.lines(found, str), errors, seen[0]), ([bad, "    軌道「t」 0 – 10（LUT）"], [], (0, 0, 230, 255)))

    def test_an_effect_file_and_a_model(self):
        good, own, model = self.picture("good"), f"{self.tmp}/own.glsl", f"{self.tmp}/m.kmodel"
        with open(own, "wb") as fh:
            fh.write(b"\xff\xfe not a filter")
        with open(model, "wb") as fh:
            fh.write(b"garbage")
        solid = dict(clip("s", "drawn.svg"), solid={"on": True, "prim": "model", "model": model})
        solid["asset"] = assets.normalize({"family": "empty", "w": W, "h": H})
        in_space = dict(project_of(track("t", solid)), camera={"on": True})
        for p, path, role in ((project_of(track("t", dict(clip("a", good), effects=[{"id": "e", "filter": own, "params": {}}]))), own, "filter"),
                              (in_space, model, "model")):
            with self.subTest(role):
                found, (errors, _seen) = self.ask(p)
                self.assertEqual(([(u.path, u.role) for u in found], errors), ([(path, role)], []))

    def test_an_impulse_response(self):
        """The file of a 捲積混響, on a clip, a track and the master. Nothing said that the reverb was not there."""
        ir = f"{self.tmp}/ir.wav"
        with open(ir, "wb") as fh:
            fh.write(b"x" * 100)
        good = self.film("v.mp4")
        reverb = [{"id": "r", "effect": "convolver", "params": {"ir": impulse.FILE_CHOICE}, "ir_file": ir}]
        for where in ("clip", "track", "master"):
            with self.subTest(where):
                p = project_of(track("t", clip("v", good, "video")))
                holder = {"clip": p["tracks"][0]["clips"][0], "track": p["tracks"][0], "master": project.mix_of(p).setdefault("master", {})}[where]
                holder["sound_effects"] = reverb
                found = unread.unreadable(unread.uses(p, FPS, 0, 9))
                self.assertEqual([(u.path, u.role, u.first, u.end) for u in found], [(ir, "impulse", 0, 10)])
                run = lambda: renderexport.export(p, f"{self.tmp}/o.wav", (W, H), FPS, 0, 9, {}, cache_dir=f"{self.tmp}/cache", spec={"format": "wav"})["errors"]
                if not dsp.error():
                    self.assertEqual(run(), ["讀不到聲音：ir.wav"])
                    unread.do_without(p, [ir])
                    self.assertEqual(run(), [])
                reverb[0]["params"]["ir"] = 0                            # (a built-in one: the file is not asked for)
                self.assertEqual(unread.uses(p, FPS, 0, 9)[1:], [])
                reverb[0]["params"]["ir"] = impulse.FILE_CHOICE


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
        with mock.patch.object(unread, "_decoded", side_effect=AssertionError("read again")):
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

    def test_a_jpeg_too_big_where_it_is_drawn_big(self):
        """A JPEG is read at about the size it is drawn at, so a big one is well shown small: listed only where the renderer has none of it."""
        from PySide6.QtGui import QImageReader
        path = f"{self.tmp}/big.jpg"
        Image.new("RGB", (1000, 1400), (0, 0, 230)).save(path)           # (5.3 MB)
        limit = QImageReader.allocationLimit()
        self.addCleanup(QImageReader.setAllocationLimit, limit)
        big = lambda k, **more: dict(clip("a", path), media={"path": path, "width": 1000, "height": 1400},
                                     transform=dict(clip("a", path)["transform"], scale=k), **more)
        src = dict(BOX, kind="image", image=path, img_w=1000, img_h=1400)
        good = self.picture("good")
        cases = {"small": (big(1.0), 0), "bigger": (big(2.0), 0), "big": (big(8.0), 1), "growing": (big(keys((0, 1.0), (1, 8.0))), 1),
                 "in a compound": (compound("k", track("in", big(2.0)), transform=dict(big(1.0)["transform"], scale=4.0)), 1),
                 "placed": (big(1.0, place={"x": 0.0, "y": 0.0, "w": 8.0, "h": 8.0}), 1),
                 "fill": (shape("s", fill_type="image", fill_image=path), 1), "mask": (dict(clip("m", good), mask=src), 0),
                 "a big mask": (dict(clip("m", good), mask=dict(src, w=12.0, h=12.0)), 1)}
        QImageReader.setAllocationLimit(4)
        for name, (c, bad) in cases.items():
            with self.subTest(name):
                p = project_of(track("t", c))
                assets._PICTURES.clear()
                errors = renderexport.export(json.loads(json.dumps(p)), f"{self.tmp}/seq.png", (W, H), FPS, 9, 9, {}, cache_dir=self.tmp, spec={"format": "png_seq"})["errors"]
                self.assertEqual([e.split("（")[0] for e in errors], ["讀不到畫面：big.jpg"] * bad)
                self.assertEqual([(u.path, u.big) for u in unread.unreadable(unread.uses(p, FPS, 9, 9))], [(path, (1000, 1400))] * bad)
        p = project_of(track("t", big(2.0)))
        self.assertEqual(len(unread.unreadable(unread.uses(p, FPS, 0, 0, size=(4 * W, 4 * H)))), 1)       # (an export four times as big)


if __name__ == "__main__":
    unittest.main()
