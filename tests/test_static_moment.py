"""靜態複合片段: made from the moment at the playhead it looks as that moment did, goes on doing so after the first edit inside, and
its kept picture (render.still / glrender.gl_still) is drawn again when something it only names changes: a mask's compound, a
global parameter, a file that is back."""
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

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, glrender, lfo, pathfollow, project, render, stillspans  # noqa: E402
from kiasecut.session import OPEN_PREFIX, Session  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 320, 180
try:
    glrender.GLRenderer().close()
    HAVE_GL = True
except Exception:
    HAVE_GL = False


def film(_path, us, _w, _h):
    """A video whose grey is its time: 25 a second."""
    im = QImage(64, 36, QImage.Format_ARGB32_Premultiplied)
    v = min(255, round(us / S * 25))
    im.fill(QColor(v, v, v))
    return im


def renderers():
    return [render.Renderer(film)] + ([glrender.GLRenderer(film)] if HAVE_GL else [])


def video(cid, start=0, dur=4 * S, **kw):
    return clip(cid, start, dur, type="video", media={"path": "v.mp4", "width": 64, "height": 36, "duration_us": 60 * S}, **kw)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.paths = {}
        for name in ("red", "green", "blue", "white"):
            im = QImage(160, 90, QImage.Format_ARGB32_Premultiplied)
            im.fill(QColor(name))
            cls.paths[name] = os.path.join(cls.dir, name + ".png").replace("\\", "/")
            im.save(cls.paths[name])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def pic(self, cid, name, start=0, dur=4 * S, **tf):
        c = clip(cid, start, dur, media={"path": self.paths[name], "width": 160, "height": 90})
        c["transform"].update(tf)
        return c

    def level(self, *tracks):
        p = project.new(1920, 1080, 30)
        p["tracks"][:] = [{"id": f"t{i}", "kind": "video", "name": f"v{i}", "clips": cs} for i, cs in enumerate(tracks)]
        project.link(p)
        project.refresh_duration(p)
        return p

    def shot(self, p, t_us, r=None, missing=()):
        q = project.link(json.loads(project.dumps(p)))
        project.refresh_duration(q)
        pathfollow.resolve(q)
        q["missing"] = list(missing)
        r = r or render.Renderer(film)
        img = r.render(q, round(t_us / S * 30), W, H).convertToFormat(QImage.Format_RGBA8888)
        self.assertEqual(r.errors, [])
        return np.frombuffer(img.constBits(), np.uint8).reshape(H, W, 4)[..., :3].astype(int).copy()

    def grey(self, p, t_us, r=None, **kw):
        return int(self.shot(p, t_us, r, **kw)[H // 2, W // 2, 0])

    def same(self, a, b, what):
        """Alike but for the edges of things (a kept picture is drawn a little larger and made smaller)."""
        off = np.abs(a - b).max(axis=2) > 8
        inner = np.lib.stride_tricks.sliding_window_view(off, (3, 3)).all(axis=(2, 3))
        self.assertFalse(inner.any(), f"{what}: {off.mean():.1%} of the picture")


class MomentTests(Base):
    def check(self, what, p, t, ids=None):
        before = self.shot(p, t)
        ids = ids or [c["id"] for tr in p["tracks"] for c in tr["clips"]]
        c = edit.make_compound(p, p, ids, t, static=True)
        made = self.shot(p, c["start_us"])
        self.same(before, made, what)
        self.assertTrue(edit.is_still_frame(c["compound"]["tracks"], round(S / 30)), what)
        was = project.dumps(p)
        edit.flatten_static(c["compound"], 30)                              # (what every edit inside ends with)
        self.assertEqual(project.dumps(p), was, what)
        return c

    def test_a_video_at_any_speed(self):
        curve = {"points": [[0, 1.0], [1, 4.0]]}
        back = {"points": [[0, 2.0], [1, -2.0]], "reverse": True}
        for what, kw in (("1x", {}), ("2x", {"speed": 2.0}), ("half", {"speed": 0.5}), ("trimmed", {"speed": 2.0, "source_start_us": S}),
                         ("curve", {"speed": 2.0, "speed_curve": curve}), ("backwards", {"speed": 0.5, "speed_curve": back}),
                         ("frozen", {"freeze": {"on": True, "src_us": 3 * S}}), ("frozen at its start", {"freeze": {"on": True}, "source_start_us": S})):
            for t in (0, S, 3 * S):
                self.check(f"{what} at {t}", self.level([video("a", **kw)]), t)

    def test_what_does_not_show_then_is_not_in_it(self):
        p = self.level([self.pic("a", "red"), self.pic("d", "blue", 4 * S, S)], [self.pic("b", "green", 3 * S, 2 * S, scale=.5)],
                       [self.pic("e", "white", 0, S // 2)])
        gone = []
        c = edit.make_compound(p, p, ["a", "b", "d", "e"], S, static=True, gone=gone)
        self.assertEqual([k["id"] for t in c["compound"]["tracks"] for k in t["clips"]], ["a"])
        self.assertEqual(sorted(gone), ["b", "d", "e"])

    def test_nothing_shows_at_the_playhead(self):
        p = self.level([self.pic("a", "red", 0, S), self.pic("b", "green", 3 * S, S)])
        with self.assertRaises(edit.EditError):
            edit.make_compound(p, p, ["a", "b"], 2 * S, static=True)

    def scene(self):
        p = self.level([self.pic("a", "red")], [self.pic("b", "green", 0, S, scale=.5), self.pic("b2", "blue", S, 3 * S, scale=.5)],
                       [video("v", speed=2.0)])
        p["tracks"][2]["clips"][0]["transform"].update(scale=.2, x=-.6)
        return p

    def test_a_group_that_began_earlier(self):
        p = self.scene()
        g = edit.make_group(p, p, ["b", "b2", "v"])
        self.check("group", p, int(1.5 * S), ["a", g["id"]])
        p = self.scene()
        g = edit.make_group(p, p, ["b", "b2", "v"])
        edit.trim_start(p, g["id"], S // 2)
        inner = edit.make_group(p, g, [g["tracks"][0]["clips"][0]["id"], g["tracks"][0]["clips"][1]["id"]])
        self.assertTrue(project.is_group(inner))
        self.check("group in a trimmed group", p, int(1.5 * S), ["a", g["id"]])

    def test_a_compound_inside_goes_on_as_it_was(self):
        p = self.scene()
        k = edit.make_compound(p, p, ["b", "b2", "v"])
        edit.set_speed(p, k["id"], 2.0)
        self.check("compound", p, int(1.5 * S), ["a", k["id"]])
        self.assertEqual(p["compounds"][k["compound_id"]]["duration_us"], 4 * S)

    def test_a_group_used_elsewhere_too_is_left_alone(self):
        p = self.scene()
        g = edit.make_group(p, p, ["b", "b2", "v"])
        twin = edit.paste_clips(p, p, edit.copy_clips(p, [g["id"]]), 6 * S)[0]
        self.assertEqual(twin["compound_id"], g["compound_id"])
        before = [self.shot(p, t) for t in (6 * S + S // 2, 8 * S)]
        self.check("group", p, int(1.5 * S), ["a", g["id"]])
        for t, x in zip((6 * S + S // 2, 8 * S), before):
            self.same(x, self.shot(p, t), "the other group")

    def test_a_group_twice_in_it_and_once_outside(self):
        for apart in (0, S):                                                # (both at the same moment of it, or not)
            p = self.scene()
            g = edit.make_group(p, p, ["b", "b2", "v"])
            two = edit.paste_clips(p, p, edit.copy_clips(p, [g["id"]]), apart)[0]
            two["transform"].update(x=.5, scale=.4)
            edit.paste_clips(p, p, edit.copy_clips(p, [g["id"]]), 6 * S)
            before = [self.shot(p, t) for t in (6 * S + S // 2, 8 * S)]
            self.check(f"twice, {apart} apart", p, int(1.5 * S), ["a", g["id"], two["id"]])
            for t, x in zip((6 * S + S // 2, 8 * S), before):
                self.same(x, self.shot(p, t), "the one outside")

    def test_expressions_read_the_moment(self):
        for text in ("100 * progress", "time * 20", "duration * 10", "50 + wiggle(2, 30)", "value"):
            a = self.pic("a", "white")
            a["expr"] = {"transform.opacity": text}
            c = self.check(text, self.level([a]), 2 * S)
        self.assertNotIn("expr_clock", c["compound"]["tracks"][0]["clips"][0])              # ("value" reads no time)
        a["expr"] = {"transform.opacity": "time * 20"}
        p = self.level([dict(a, id="z")])
        c = edit.make_compound(p, p, ["z"], 2 * S, static=True)
        layer = c["compound"]["tracks"][0]["clips"][0]
        self.assertIn("expr_clock", layer)
        edit.set_prop_expr(c["compound"], "z", "transform.opacity", "time * 10")            # (a new one: the layer's own time)
        self.assertNotIn("expr_clock", layer)

    def test_a_kept_lfo_swings_where_it_did(self):
        ts = (int(1.5 * S), 2 * S, 3 * S, 4 * S)
        for grouped in (False, True):
            a = self.pic("b", "white", S, 5 * S)
            a["expr"] = {"transform.opacity": lfo.make(unit="sec", rate=4.0, amp=50.0, offset=50.0)}
            p = self.level([self.pic("a", "blue", 0, 6 * S)], [a])
            before = [self.grey(p, t) for t in ts]
            ids = ["a", edit.make_group(p, p, ["b"])["id"]] if grouped else ["a", "b"]
            c = edit.make_compound(p, p, ids, int(1.5 * S), static=True)
            self.assertTrue(c["static_live"])
            for x, t in zip(before, ts):
                self.assertAlmostEqual(self.grey(p, t), x, delta=3, msg=(grouped, t))

    def test_bound_to_one_that_goes(self):
        par = self.pic("par", "blue", 0, S, scale=.3)
        par["transform"]["x"] = {"keys": [[0, -.8, 0, 0, 0, 0], [S, .8, 0, 0, 0, 0]]}
        p = self.level([par], [self.pic("ch", "red", 0, 4 * S, scale=.2)])
        edit.set_parent(p, "ch", "par", 0)
        c = self.check("parent over", p, 2 * S)
        self.assertNotIn("parent", c["compound"]["tracks"][1]["clips"][0])

    def test_turned_into_a_static_one(self):
        a = self.pic("a", "white")
        a["expr"] = {"transform.opacity": "duration * 10"}
        p = self.level([a], [video("v")])
        p["tracks"][1]["clips"][0]["transform"]["scale"] = .3
        c = edit.make_compound(p, p, ["a", "v"])
        edit.set_speed(p, c["id"], 2.0)
        before = self.shot(p, 0)
        edit.to_static(p, c["compound_id"])
        self.same(before, self.shot(p, 0), "turned")
        self.assertTrue(edit.is_still_frame(c["compound"]["tracks"], round(S / 30)))
        self.assertNotIn("speed", c)

    def test_one_made_before_keeps_its_look_at_the_first_edit(self):
        p = self.scene()
        g = edit.make_group(p, p, ["b", "b2", "v"])
        edit.trim_start(p, g["id"], int(1.5 * S))
        g["start_us"] = 0
        p["tracks"][0]["clips"] = [self.pic("a", "red", 0, S), self.pic("late", "green", 2 * S, S)]
        c = edit.make_compound(p, p, ["a", "late", g["id"]])
        kid = c["compound_id"]
        p["compounds"][kid]["static"] = True                                # (as they were kept: not one frame yet)
        before = self.shot(p, 0)
        s = Session()
        s.open(p)
        s.path_ids = [OPEN_PREFIX + kid]
        s.apply("x", lambda level: None)
        root = s.proj
        self.same(before, self.shot(root, 0), "first edit")
        hidden = [t for t in root["compounds"][kid]["tracks"] if t.get("hidden")]
        self.assertEqual([k["id"] for t in hidden for k in t["clips"]], ["late"])


class KeptPictureTests(Base):
    def test_a_masks_compound_changes(self):
        for r in renderers():
            p = self.level([self.pic("a", "white")])
            mk = edit.add_compound(p)
            m = p["compounds"][mk]
            m["tracks"][0]["clips"] = [self.pic("m", "red", 0, 5 * S, scale=.3)]
            edit.set_mask(p, "a", "compound")
            edit.set_mask_compound(p, "a", mk, m)
            project.link(p)
            edit.make_compound(p, p, ["a"], 0, static=True)
            self.assertLess((self.shot(p, 0, r) > 128).mean(), 0.2)
            m["tracks"][0]["clips"][0]["transform"]["scale"] = 1.0
            self.assertGreater((self.shot(p, 0, r) > 128).mean(), 0.9, type(r).__name__)

    def test_a_global_parameter_changes(self):
        for r in renderers():
            a = self.pic("a", "white")
            a["expr"] = {"transform.opacity": "amt"}
            p = self.level([a])
            made = edit.add_rack_param(p, "amt", 50.0)
            edit.add_rack_param(p, "other", 1.0)
            edit.make_compound(p, p, ["a"], 0, static=True)
            self.assertAlmostEqual(self.grey(p, 0, r), 127, delta=2)
            kept = r.gl_stills if hasattr(r, "gl_stills") else r.stills
            n = len(kept)
            edit.set_rack_value(p, "r2", 5.0)
            self.grey(p, 0, r)
            self.assertEqual(len(kept), n)                                  # (one it does not read)
            edit.set_rack_value(p, made["id"], 100.0)
            self.assertGreater(self.grey(p, 0, r), 250, type(r).__name__)
            edit.set_rack_value(p, made["id"], 50.0)
            edit.toggle_rack_key(p, made["id"], 0)
            edit.set_rack_value(p, made["id"], 100.0, 2 * S)
            got = [self.grey(p, t, r) for t in (0, S, 2 * S)]
            for x, want in zip(got, (127, 191, 255)):
                self.assertAlmostEqual(x, want, delta=2)
            self.assertEqual(stillspans.frame_spans(p, 60), [])

    def test_a_file_that_is_back(self):
        for r in renderers():
            p = self.level([self.pic("a", "white")])
            edit.make_compound(p, p, ["a"], 0, static=True)
            self.assertLess(self.grey(p, 0, r, missing=[self.paths["white"]]), 200)
            self.assertEqual(self.grey(p, 0, r), 255, type(r).__name__)


if __name__ == "__main__":
    unittest.main()
