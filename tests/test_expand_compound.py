"""展開到時間線 (edit.expand_compound): a compound clip's content comes out onto the level it was on and looks and sounds as it did -
its own canvas, place, size, speed and trimmed edges worked into the clips -, copies while something else uses the compound."""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, audiomix, edit, pathfollow, project, render  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 320, 180


def moving(v0, v1, dur=4 * S):
    return {"keys": [[0, v0, 0, 0, 0, 0], [dur, v1, 0, 0, 0, 0]]}


def shot(p, t_us):
    p = project.link(json.loads(project.dumps(p)))
    pathfollow.resolve(p)                                            # (父子綁定, as the preview and an export do)
    r = render.Renderer()
    img = r.render(p, round(t_us / S * 30), W, H).convertToFormat(QImage.Format_RGBA8888)
    assert not r.errors, r.errors
    return np.frombuffer(img.constBits(), np.uint8).reshape(H, W, 4).astype(np.float64)


class ExpandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.paths = {}
        for name, w, h in (("red", 160, 90), ("green", 90, 90), ("blue", 60, 120)):
            im = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            im.fill(QColor(name))
            p = QPainter(im)
            p.fillRect(0, 0, w // 3, h // 4, QColor("white"))        # (a corner: turned or flipped, it shows)
            p.end()
            cls.paths[name] = (os.path.join(cls.dir, name + ".png"), w, h)
            im.save(cls.paths[name][0])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def pic(self, cid, name, start=0, dur=4 * S, **tf):
        c = clip(cid, start, dur)
        path, w, h = self.paths[name]
        c["media"] = {"path": path, "width": w, "height": h}
        c["transform"].update(tf)
        return c

    def scene(self, *tracks, size=(1920, 1080), below=None, above=None, **clip_kw):
        """A project whose track v1 has a compound clip over tracks (lists of clips), 1 s - 5 s, between two others."""
        p = project.new(1920, 1080, 30)
        kid = edit.add_compound(p, size=size)
        comp = p["compounds"][kid]
        comp["duration_us"] = 4 * S
        comp["tracks"] = [{"id": f"t{i}", "kind": "audio" if cs and cs[0]["type"] == "audio" else "video", "name": f"in {i}", "clips": cs}
                          for i, cs in enumerate(tracks)]
        c = {"id": "K", "type": "compound", "name": "k", "start_us": S, "duration_us": 4 * S, "source_start_us": 0, "compound_id": kid,
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
        tf = clip_kw.pop("transform", {})
        c.update(clip_kw)
        c["transform"].update(tf)
        p["tracks"][:] = [{"id": "t0", "kind": "video", "name": "a", "clips": below or [self.pic("under", "red", 0, 6 * S, scale=0.9)]},
                          {"id": "t1", "kind": "video", "name": "b", "clips": [c]},
                          {"id": "t2", "kind": "video", "name": "c", "clips": above if above is not None else [self.pic("over", "blue", 2 * S, S, scale=0.2)]}]
        project.link(p)
        project.refresh_duration(p)
        return p, kid

    def same_picture(self, p, times=(1.1, 2.4, 3.5, 4.8), tol=0.6):
        """Expand K; the pictures are what they were. Returns (clips, left behind)."""
        before = [shot(p, t * S) for t in times]
        out = edit.expand_compound(p, p, "K")
        self.assertEqual(project.dumps(p), project.dumps(project.link(p)))
        for t, a in zip(times, before):
            d = np.abs(shot(p, t * S) - a)
            self.assertLess(d.mean(), tol, f"at {t} s")
            self.assertLess((d.max(axis=2) > 60).mean(), 0.012, f"at {t} s")          # (edges only)
        ids = [c["id"] for c in project.walk_clips(p["tracks"])]
        self.assertEqual(len(ids), len(set(ids)))
        for tr in p["tracks"]:                                       # (no two clips of a track at once)
            for a, b in zip(tr["clips"], tr["clips"][1:]):
                self.assertLessEqual(edit.end(a), b["start_us"])
        return out[:2]

    def test_the_clips_come_out_in_its_place(self):
        p, kid = self.scene([self.pic("a", "green", 0, 2 * S, scale=0.8), self.pic("b", "blue", 2 * S, 2 * S)],
                            [self.pic("c", "red", S, 2 * S, x=0.3, y=0.2, scale=0.4, rotation=30)])
        out, left = self.same_picture(p)
        self.assertEqual(sorted(c["id"] for c in out), ["a", "b", "c"])   # the very clips
        self.assertEqual(left, [])
        self.assertNotIn(kid, p["compounds"])
        self.assertEqual({c["id"]: c["start_us"] for c in out}, {"a": S, "b": 3 * S, "c": 2 * S})
        rows = [[c["id"] for c in t["clips"]] for t in p["tracks"]]
        self.assertEqual(rows, [["under"], ["a", "b"], ["c"], ["over"]])  # (over is there while it shows: a new track under it)

    def test_a_free_track_above_is_used(self):
        p, _ = self.scene([self.pic("a", "green")], [self.pic("c", "red", scale=0.4)], above=[self.pic("over", "blue", 5 * S, S)])
        self.same_picture(p)
        self.assertEqual([[c["id"] for c in t["clips"]] for t in p["tracks"]], [["under"], ["a"], ["c", "over"]])

    def test_place_size_opacity_and_another_canvas(self):
        for size in ((1920, 1080), (1000, 1000), (640, 360), (1080, 1920)):
            for tf in ({"scale": 0.5, "x": 0.4, "y": -0.3}, {"scale": 1.3, "x": 0.1, "pivot_x": 0.5, "pivot_y": -0.2, "anchor_x": 0.2},
                       {"scale": 0.6, "scale_y": 0.9, "x": -0.2}):
                with self.subTest(size=size, tf=tf):
                    inner = self.pic("c", "green", 0, 4 * S, x=0.1, y=0.1, scale=0.35, pivot_x=0.2)
                    inner["transform"]["x"] = moving(-0.3, 0.3)
                    p, _ = self.scene([self.pic("a", "blue", scale=0.7, x=-0.1)], [inner], size=size, transform=tf)
                    self.same_picture(p)
        p, _ = self.scene([self.pic("a", "green")], transform={"opacity": 0.4})
        self.same_picture(p)

    def test_a_text_and_a_shape_of_another_canvas(self):
        p, kid = self.scene([], size=(800, 800), transform={"scale": 0.7, "x": 0.2})
        comp = p["compounds"][kid]
        edit.add_text(comp, 0, "Ab", 4 * S)
        shape = self.pic("shape", "green", x=-0.3, y=0.4, pivot_x=0.3, pivot_y=0.2, rotation=25)
        shape["asset"] = assets.make(assets.get("shape.rect"), "#00ff00", "#000000", 300, 200)
        comp["tracks"].append({"id": "s", "kind": "video", "name": "s", "clips": [shape]})
        out, _ = self.same_picture(project.link(p))
        self.assertEqual(len(out), 2)

    def test_only_the_part_it_shows_at_its_speed(self):
        a = self.pic("a", "green", 0, 2 * S, scale=0.5)
        a["transform"]["x"] = moving(-0.5, 0.5, 2 * S)
        cs = [a, self.pic("b", "blue", 2 * S, 2 * S), self.pic("late", "red", 5 * S, S)]
        p, _ = self.scene(cs, source_start_us=S)
        out, _ = self.same_picture(p)
        self.assertEqual([(c["id"], c["start_us"], c["duration_us"]) for c in out], [("a", S, S), ("b", 2 * S, 2 * S)])
        a = self.pic("a", "green", 0, 4 * S, scale=0.5)
        a["transform"]["x"] = moving(-0.5, 0.5)
        p, _ = self.scene([a], [self.pic("b", "blue", 3 * S, 3 * S, scale=0.3)], speed=2.0, duration_us=2 * S, source_start_us=S)
        out, _ = self.same_picture(p, times=(1.1, 1.7, 2.3, 2.9))
        self.assertEqual({c["id"]: (c["start_us"], c["duration_us"]) for c in out}, {"a": (S, round(1.5 * S)), "b": (2 * S, S)})

    def test_what_plays_in_it_plays_as_fast(self):
        snd = {"id": "s", "type": "audio", "name": "s", "start_us": S, "duration_us": 2 * S, "source_start_us": S // 2, "speed": 1.5,
               "media": {"path": "s.mp3", "duration_us": 60 * S}, "volume": 0.5, "fade_in_us": S}
        p, _ = self.scene([self.pic("a", "green")], [snd], speed=2.0, duration_us=2 * S, source_start_us=0)
        was = audiomix.sources(copy.deepcopy(p["tracks"]))
        edit.expand_compound(p, p, "K")
        now = audiomix.sources(p["tracks"])
        s = edit.find(p, "s")[1]
        self.assertEqual((s["start_us"], s["duration_us"], s["speed"], s["fade_in_us"]), (round(1.5 * S), S, 3.0, S // 2))
        self.assertEqual(edit.find(p, "s")[0]["kind"], "audio")
        for a, b in zip(was, now):
            self.assertEqual((a.start_us, a.gain), (b.start_us, b.gain))
            self.assertEqual(a.rate * project.speed(a.clip), b.rate * project.speed(b.clip))

    def test_copies_while_it_is_used_elsewhere(self):
        p, kid = self.scene([self.pic("a", "green", scale=0.5)], [self.pic("b", "blue", scale=0.2)], transform={"scale": 0.5})
        a, b = p["compounds"][kid]["tracks"][0]["clips"][0], p["compounds"][kid]["tracks"][1]["clips"][0]
        b["parent"] = a["id"]
        b["mask"] = {"kind": "track", "track_id": "t0", "matte": "alpha", "invert": False, "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0,
                     "rotation": 0.0, "feather": 0.0, "enabled": False}
        twin = edit.duplicate_clips(p, p, ["K"])[0]
        stored = copy.deepcopy(project._tracks_out(p["compounds"][kid]["tracks"]))
        out, _ = self.same_picture(p)
        self.assertFalse({"a", "b"} & {c["id"] for c in out})
        self.assertEqual(project._tracks_out(p["compounds"][kid]["tracks"]), stored)     # (the twin's: as it was)
        self.assertIs(twin["compound"], p["compounds"][kid])
        kids = {c["type"]: c for c in out}
        self.assertTrue(kids)
        child = next(c for c in out if c.get("parent"))
        self.assertIn(child["parent"], {c["id"] for c in out})               # (bound to the copy)
        self.assertEqual(child["mask"]["track_id"], edit.find(p, child["parent"])[0]["id"])      # (and the mask names the track it is on now)

    def test_bound_clips_keep_their_place(self):
        a, b = self.pic("a", "green", scale=0.5, x=0.2, rotation=20), self.pic("b", "blue", scale=0.5, x=0.4, y=0.3)
        b["parent"] = "a"
        a["transform"]["rotation"] = moving(0.0, 90.0)
        p, _ = self.scene([a], [b], size=(1000, 800), transform={"scale": 0.6, "x": -0.3})
        self.same_picture(p)
        self.assertEqual(edit.find(p, "b")[1]["parent"], "a")

    def test_groups_and_compounds_inside(self):
        p, kid = self.scene([self.pic("a", "green", scale=0.5), ], [self.pic("b", "blue", scale=0.3, x=0.4)], [self.pic("d", "red", scale=0.2, y=0.5)],
                            size=(900, 900), transform={"scale": 0.8, "y": 0.1})
        comp = p["compounds"][kid]
        g = edit.make_group(p, comp, ["a", "b"])
        edit.make_compound(p, comp, ["d"])
        g["transform"].update(x=0.1, scale=0.9)
        out, _ = self.same_picture(p)
        self.assertEqual(sorted(c["type"] for c in out), ["compound", "group"])

    def test_a_shared_group_inside_is_not_changed_elsewhere(self):
        p, kid = self.scene([self.pic("a", "green", scale=0.5)], size=(900, 900))
        comp = p["compounds"][kid]
        g = edit.make_group(p, comp, ["a"])
        other = edit.add_compound(p, size=(900, 900))
        twin = dict(copy.deepcopy(project.unlinked(g)), id="twin")
        p["compounds"][other]["tracks"][0]["clips"] = [twin]
        project.link(p)
        stored = copy.deepcopy(project._tracks_out(twin["tracks"]))
        self.same_picture(p)
        self.assertEqual(project._tracks_out(twin["tracks"]), stored)

    def test_a_static_one_gives_its_layers(self):
        a = self.pic("a", "green", 0, S // 30, scale=0.6)
        a["transform"]["x"] = moving(0.2, 0.9, S)
        p, kid = self.scene([a], [self.pic("b", "blue", 0, S // 30, scale=0.3)])
        p["compounds"][kid]["static"] = True
        out, _ = self.same_picture(project.link(p))
        self.assertEqual({(c["start_us"], c["duration_us"]) for c in out}, {(S, 4 * S)})
        self.assertEqual(sorted(c["transform"]["x"] for c in out), [0.0, 0.2])

    def test_a_component_gives_what_this_clip_shows(self):
        p, kid = self.scene([self.pic("a", "green", scale=0.6)], [self.pic("b", "blue", scale=0.3)])
        comp = p["compounds"][kid]
        comp.update(component=True, params=[{"id": "q", "name": "看得到", "kind": "visible", "binds": [["b", "visible"]]}])
        edit.find(p, "K")[1]["params"] = {"q": False}
        project.link(p)
        out, _ = self.same_picture(p)
        self.assertEqual(len(out), 1)                                        # (b is off in this clip)
        self.assertIn(kid, p["compounds"])                                   # (a component is to be used again)
        self.assertEqual([len(t["clips"]) for t in p["compounds"][kid]["tracks"]], [1, 1])

    def test_tracks_keep_what_they_are(self):
        p, kid = self.scene([self.pic("a", "green")], [self.pic("b", "blue")], above=[])
        comp = p["compounds"][kid]
        comp["tracks"][0]["hidden"] = True
        comp["tracks"][1]["gain"] = 0.5
        p["tracks"][1]["gain"] = 0.5
        self.same_picture(p)
        self.assertTrue(edit.find(p, "a")[0]["hidden"])
        self.assertFalse(edit.find(p, "b")[0].get("hidden"))
        self.assertEqual(edit.find(p, "b")[0]["gain"], 0.25)

    def test_what_is_left_behind_is_said_and_what_cannot_be_is_refused(self):
        p, _ = self.scene([self.pic("a", "green")], blend="multiply", mask={"kind": "rect", "enabled": True})
        self.assertEqual(len(edit.expand_compound(p, p, "K")[1]), 2)
        for kw in ({"transform": {"rotation": 10.0}}, {"transform": {"flip_h": True}}, {"transform": {"x": moving(0.0, 1.0)}},
                   {"speed_curve": {"points": [[0, 1], [1, 2]]}, "speed": 1.5}, {"freeze": {"on": True, "src_us": 0}}, {"source_start_us": 9 * S}):
            with self.subTest(kw):
                p, _ = self.scene([self.pic("a", "green")], **kw)
                before = json.loads(project.dumps(p))
                h = edit.History(p)
                with self.assertRaises(edit.EditError):
                    h.do("x", lambda root: edit.expand_compound(root, root, "K"))
                self.assertEqual(json.loads(project.dumps(h.proj)), before)

    def test_inside_a_group_and_undone(self):
        p, kid = self.scene([self.pic("a", "green")], [self.pic("b", "blue", scale=0.4)])
        g = edit.make_group(p, p, ["K", "over"])
        g["transform"]["scale"] = 0.5
        before = json.loads(project.dumps(p))
        h = edit.History(p)
        h.do("展開到時間線", lambda root: edit.expand_compounds(root, root, ["K"]))
        inside = {c["id"] for t in edit.find(h.proj, g["id"])[1]["tracks"] for c in t["clips"]}
        self.assertEqual(inside, {"a", "b", "over"})
        h.undo()
        self.assertEqual(json.loads(project.dumps(h.proj)), before)


if __name__ == "__main__":
    unittest.main()
