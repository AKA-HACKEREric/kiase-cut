"""Every number of a clip that can have keyframes can follow an expression, a 映射, a global parameter or an LFO too (numberinfo.DRIVEN):
the value is put in with the units the property field shows, and both renderers draw it whatever comes out."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, components, curves, edit, lfo, mapping, numberinfo, pathfollow, project, propexpr, rack, render  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
W, H = 192, 108


def pixels(im):
    im = im.convertToFormat(im.Format.Format_RGBA8888)
    return np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.bytesPerLine())[:, :im.width() * 4].astype(int).copy()


def gl_renderer():
    from kiasecut import glrender
    try:
        return glrender.GLRenderer()
    except Exception:
        return None


def shape(p, cid="c1", key="shape.rect", w=600, h=400, start=0, dur=4 * S):
    a = assets.make(assets.get(key), "#ff4020", "#000000", 1920, 1080)
    a.update(w=w, h=h)
    c = {"id": cid, "type": "image", "name": cid, "start_us": start, "duration_us": dur, "source_start_us": 0,
         "media": {"path": "", "width": w, "height": h}, "asset": a,
         "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
    p["tracks"].append({"id": "t" + cid, "kind": "video", "name": cid, "clips": [c]})
    return c


class NumbersTests(unittest.TestCase):
    def setUp(self):
        self.p = project.new(1920, 1080, 30)
        self.p["tracks"][:] = []
        self.c = shape(self.p)
        self.t = edit.add_text(self.p, 0, "文字 Ab", duration_us=4 * S)
        edit.add_animator(self.p, self.t["id"])
        edit.add_animator(self.p, self.t["id"])
        project.refresh_duration(self.p)

    def stored(self, c, prop):
        g, k = prop.split(".", 1)
        return curves.value((components._holder_of(c, g)).get(k), 0)

    def test_an_expression_sets_each_in_the_fields_units(self):
        for c in (self.c, self.t):
            props = [p for p in components.number_props_of(c) if p.split(".")[0] in ("transform", "text")]
            self.assertGreater(len(props), 20 if c is self.c else 80)
            for prop in props:
                if prop == numberinfo.ALL_SIDES:
                    continue
                _label, _default, factor, lo, hi = components.number_info(c, prop)
                shown = 0.5 * factor
                edit.set_prop_expr(self.p, c["id"], prop, str(shown))
                out = propexpr.at(c, 0)
                want = min(max(0.5, -1e9 if lo is None else lo), 1e9 if hi is None else hi)
                self.assertAlmostEqual(self.stored(out, prop), want, msg=prop)
                self.assertAlmostEqual(components.number_at(out, prop, 0), want * factor, msg=prop)
                edit.set_prop_expr(self.p, c["id"], prop, "")
            self.assertNotIn("expr", c)

    def test_whatever_has_keyframes_takes_them(self):
        """No number of the table is left out for a clip that has it."""
        for c in (self.c, self.t):
            can = set(components.number_props_of(c))
            for group in ("transform", "text"):
                if group == "text" and c is self.c:
                    continue
                for r in numberinfo.PARAMS[group]:
                    if r[0] in ("lay_x", "lay_y"):                         # (相對位置: in an 自動排版, in place of x / y)
                        self.assertNotIn(f"{group}.{r[0]}", can)
                        laid = components.number_props_of(dict(c, layout={"base": [1.0, 1.0]}))
                        self.assertIn(f"{group}.{r[0]}", laid)
                        self.assertNotIn(f"{group}.{r[0][-1]}", laid)
                        continue
                    n = numberinfo.animator(f"{group}.{r[0]}")
                    if n is None or n[0] <= 2:
                        self.assertIn(f"{group}.{r[0]}", can)
                    else:
                        self.assertNotIn(f"{group}.{r[0]}", can)           # (an animator it has not got)

    def test_wild_values_are_drawn_by_both(self):
        """An LFO goes where a field does not let one drag: nothing fails, nothing hangs."""
        gl = gl_renderer()
        cpu = render.Renderer()
        for c in (self.c, self.t):
            for prop in components.number_props_of(c):
                if prop.split(".")[0] not in ("transform", "text") or prop in ("transform.scale", "transform.scale_y", "text.size"):
                    continue
                if (numberinfo.animator(prop) or (1,))[0] > 1:
                    continue
                r = numberinfo.row(*prop.split(".", 1)) or numberinfo.row("text", "bg_pad_l")
                lo, hi = r[2], min(r[3], 500)
                for v in (lo - (hi - lo) * 0.1, hi + (hi - lo) * 0.1):         # (a little past what the field drags over)
                    c["expr"] = {prop: str(v)}
                    if c is self.t and (prop.startswith("text.shadow") or prop.startswith("text.bg")):
                        c["text"].update(shadow_on=True, bg_on=True)
                    if prop.startswith("transform.shadow"):
                        c["transform"]["shadow_on"] = True
                    for ren in (cpu, gl):
                        if ren is not None:
                            ren.errors = []
                            ren.render(dict(self.p), 0, W, H)
                            self.assertEqual(list(ren.errors), [], f"{prop} = {v}")
            c.pop("expr")

    def test_lfo_mapping_and_a_global_parameter(self):
        edit.set_prop_expr(self.p, "c1", "transform.rot_y", lfo.make(amp=30.0, rate=1.0))
        self.assertAlmostEqual(self.stored(propexpr.at(self.c, S // 4), "transform.rot_y"), 30.0, places=3)
        edit.add_rack_param(self.p, "deep", 0.5)
        m = mapping.make(src="deep")
        m.update(mode="linear", out=[0.0, 40.0])
        m["in"] = [0.0, 1.0]
        edit.set_prop_expr(self.p, "c1", "transform.shadow_x", m)
        out = propexpr.at(self.c, 0, rack.values(self.p, 0))
        self.assertAlmostEqual(self.stored(out, "transform.shadow_x"), 20.0)
        edit.rename_rack_param(self.p, self.p["rack"][0]["id"], "far")
        self.assertEqual(self.c["expr"]["transform.shadow_x"]["src"], "far")

    def test_baked_to_keyframes(self):
        edit.set_prop_expr(self.p, "c1", "transform.shadow_opacity", "time * 25")
        edit.bake_prop_expr(self.p, "c1", "transform.shadow_opacity", 30)
        self.assertNotIn("expr", self.c)
        self.assertAlmostEqual(curves.value(self.c["transform"]["shadow_opacity"], 2 * S), 0.5, places=2)

    def test_a_filter_clips_strength(self):
        edit.add_track(self.p, "video")
        f = edit.add_filter_clip(self.p, "builtin:blur", 0)
        f = f if isinstance(f, dict) else edit.find(self.p, f)[1]
        edit.set_prop_expr(self.p, f["id"], "transform.opacity", "time * 50")
        self.assertAlmostEqual(self.stored(propexpr.at(f, S), "transform.opacity"), 0.5)

    def test_the_menu_puts_the_new_ones_in_parts(self):
        from PySide6.QtWidgets import QMenu
        from kiasecut.ui.params import param_menu
        menu = QMenu()
        param_menu(menu, {"params": []}, [self.t], lambda *a: None, lambda *a: None)
        numbers = next(a.menu() for a in menu.actions()[0].menu().actions() if a.menu())
        names = [a.text() for a in numbers.actions()]
        self.assertLess(len(names), 45)
        for part in ("片段陰影", "3D", "文字進階", "動畫器 1", "動畫器 2"):
            self.assertIn(part, names)
        self.assertNotIn("路徑跟隨", names)                           # (where it is on a path is worked out before a component's values)


class FollowTests(unittest.TestCase):
    """路徑進度 by an expression: the clip is where the path is at that progress, at every moment."""

    def setUp(self):
        self.p = project.new(1920, 1080, 30)
        self.p["tracks"][:] = []
        self.line = shape(self.p, "path", "shape.circle", 800, 800)
        self.c = shape(self.p, "c1", w=60, h=60)
        project.refresh_duration(self.p)
        edit.set_path_follow(self.p, "c1", "path")

    def places(self, times):
        view = pathfollow.resolved(self.p)
        c = edit.find(view, "c1")[1]
        out = []
        for t in times:
            tf = propexpr.at(c, t, rack.values(view, t))["transform"]
            out.append((curves.value(tf["x"], t), curves.value(tf["y"], t)))
        return np.array(out)

    def test_as_keyframes_would(self):
        times = [int(i * S / 30) for i in range(0, 115, 7)]
        self.c["transform"]["path_progress"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [4 * S, 1.0, 0, 0, 0, 0]]}
        want = self.places(times)
        self.assertGreater(np.ptp(want[:, 0]), 0.5)
        self.c["transform"]["path_progress"] = 0.0
        edit.set_prop_expr(self.p, "c1", "transform.path_progress", "time * 25")
        self.assertLess(np.abs(self.places(times) - want).max(), 2e-3)
        self.assertIn("expr", self.c)                                           # (the project itself is not touched)

    def test_a_global_parameter_and_an_lfo(self):
        edit.add_rack_param(self.p, "far", 25.0)
        edit.set_prop_expr(self.p, "c1", "transform.path_progress", "far")
        a = self.places([0])
        self.c.pop("expr")
        self.c["transform"]["path_progress"] = 0.25
        self.assertLess(np.abs(self.places([0]) - a).max(), 1e-3)
        edit.set_prop_expr(self.p, "c1", "transform.path_shift", lfo.make(amp=100.0, rate=1.0))
        got = self.places([0, S // 4, S * 3 // 4])
        self.assertGreater(np.abs(got[1] - got[2]).max(), 0.05)
        self.assertLess(np.abs(got[0] - a[0]).max(), 1e-3)


class SceneTests(unittest.TestCase):
    """The numbers of a scene's camera, its 相機 and 燈光 objects and its solids: drawn as the same motion in keyframes is."""

    def setUp(self):
        self.p = project.new(1920, 1080, 30)
        self.p["tracks"][:] = []
        self.g = edit.new_scene(self.p, self.p, 0)
        self.comp = self.g["compound"]
        self.g["duration_us"] = 4 * S
        self.comp["tracks"][:] = []
        self.a = shape(self.comp, "a", w=500, h=500)
        self.b = shape(self.comp, "b", w=300, h=300)
        self.a["transform"].update(x=-0.3, z=0.5)
        self.b["transform"].update(x=0.4, z=-0.4, rot_y=30.0)
        self.comp["duration_us"] = 4 * S
        project.refresh_duration(self.p)
        self.gl = gl_renderer()

    def frames(self, at_=(0, 20, 40)):
        out = []
        for ren in (render.Renderer(), self.gl):
            if ren is None:
                continue
            ren.errors = []
            got = [pixels(ren.render(copy.deepcopy(self.p), f, W, H)) for f in at_]
            self.assertEqual(list(ren.errors), [])
            out.append(got)
        return out

    def same_as_keys(self, clip_id, prop, slope=None, only_gl=False):
        """prop driven by `time * slope` (shown units a second) against the straight keyframes that do the same."""
        level = self.comp if clip_id != self.g["id"] else self.p
        c = edit.find(level, clip_id)[1]
        group, key = prop.split(".", 1)
        factor = components.number_info(c, prop)[2]
        base = components.number_at(c, prop, 0)
        c[group][key] = {"keys": [[0, base / factor, 0, 0, 0, 0], [4 * S, (base + 4 * slope) / factor, 0, 0, 0, 0]]}
        want = self.frames()
        c[group][key] = base / factor
        still = self.frames()
        edit.set_prop_expr(level, clip_id, prop, f"value + time * {slope}")
        got = self.frames()
        for i, (w, g, s) in enumerate(zip(want, got, still)):
            if only_gl and i == 0 and len(want) > 1:
                continue
            self.assertLess(max(np.abs(x - y).max() for x, y in zip(w, g)), 3, prop)
            self.assertGreater(np.abs(g[-1] - s[-1]).mean(), 0.2, f"{prop} does something")
            self.assertLess(np.abs(g[0] - s[0]).max(), 3)

    def test_the_cameras_of_the_scene(self):
        self.same_as_keys(self.g["id"], "camera.x", 0.4)
        self.g.pop("expr")
        self.same_as_keys(self.g["id"], "camera.fov", 10.0)

    def test_a_camera_whose_clip_is_faster_reads_its_own_time(self):
        """A compound's camera has its keyframes in the time of what is inside; an expression reads the clip's seconds."""
        edit.set_speed(self.p, self.g["id"], 2.0)
        self.g["camera"]["x"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [4 * S, 1.0, 0, 0, 0, 0]]}
        self.assertAlmostEqual(components.number_at(self.g, "camera.x", S), 0.5, places=6)
        edit.set_prop_expr(self.p, self.g["id"], "camera.x", "value * 1")
        out = propexpr.at(self.g, S)
        self.assertAlmostEqual(out["camera"]["x"], 0.5, places=6)
        edit.bake_prop_expr(self.p, self.g["id"], "camera.x", 30)
        self.assertAlmostEqual(curves.value(self.g["camera"]["x"], 2 * S), 0.5, places=2)

    def camera_object(self):
        a = assets.make(assets.get("empty.small") or assets.get("shape.rect"), "#ffffff", "#000000", 1920, 1080)
        c = shape(self.comp, "cam", w=100, h=100)
        c["transform"]["z"] = -2.747
        c["camera"] = {"fov": 40.0, "aperture": 0.0}
        return a and c

    def test_a_camera_object(self):
        self.camera_object()
        self.same_as_keys("cam", "camera.fov", 12.0)
        edit.find(self.comp, "cam")[1].pop("expr")
        edit.find(self.comp, "cam")[1]["camera"]["fov"] = 40.0
        self.same_as_keys("cam", "transform.x", 0.3)
        self.assertNotIn("camera.x", components.number_props_of(edit.find(self.comp, "cam")[1]))

    def solid(self):
        self.a["solid"] = {"on": True, "advanced": True, "depth": 60.0, "bevel": 3.0}
        self.a["transform"].update(rot_y=-35.0, rot_x=20.0)

    @unittest.skipIf(gl_renderer() is None, "no OpenGL 3.3 here")
    def test_a_solid_and_a_light(self):
        self.solid()
        self.same_as_keys("a", "solid.depth", 60.0, only_gl=True)
        self.a.pop("expr")
        light = shape(self.comp, "sun", w=100, h=100)
        from kiasecut import lights
        light["light"] = dict(lights.new_settings("sun"), power=30.0)
        light["transform"].update(lights.new_transform("sun"))
        self.same_as_keys("sun", "light.power", 60.0, only_gl=True)
        light.pop("expr")
        self.same_as_keys("sun", "transform.rot_y", 60.0, only_gl=True)

    def test_what_is_gone_is_left_alone(self):
        edit.set_prop_expr(self.p, self.g["id"], "camera.fov", "50")
        self.g.pop("camera")
        self.assertNotIn("camera", propexpr.at(self.g, 0))

    def test_the_menus_and_fields_know_them(self):
        from kiasecut.ui.inspector import Inspector
        ins = Inspector()
        ins.show_clips([self.g], 0, 30)
        asked = [k for k in ins.widgets if isinstance(k, tuple) and k[0] == "camera" and numberinfo.row(*k)]
        self.assertGreater(len(asked), 5)
        for k in asked:
            self.assertEqual(ins._number_prop(k), ".".join(k))
        self.assertIn("·", components.prop_label(self.g, "camera.fov"))

    def test_the_3d_view_shows_where_the_camera_is(self):
        from kiasecut.ui.preview import Preview
        self.camera_object()
        view = dict(self.p, tracks=self.comp["tracks"], duration_us=4 * S)
        pv = Preview()
        pv.set_scene(view, S, None, set())
        before = pv.view3d.scene_camera()
        edit.set_prop_expr(self.comp, "cam", "camera.fov", "40 + time * 10")
        pv.set_scene(view, S, None, set())
        self.assertAlmostEqual(pv.view3d.scene_camera()["fov"] - before["fov"], 10.0, places=5)


class EffectTests(unittest.TestCase):
    """混合程度, an effect's mask and its sources' places follow expressions too; what is bound to an effect goes where it goes."""

    def setUp(self):
        self.p = project.new(1920, 1080, 30)
        self.p["tracks"][:] = []
        self.c = shape(self.p)
        self.d = shape(self.p, "c2", start=4 * S)
        self.e = edit.add_effect(self.p, "c1", "builtin:blur")
        self.eid = self.e["id"]
        edit.set_effect_mask(self.p, "c1", self.eid, "circle")
        project.refresh_duration(self.p)

    def drive(self, prop, text):
        edit.set_prop_expr(self.p, "c1", prop, text)
        return propexpr.at(self.c, S)

    def test_mix_and_mask(self):
        out = self.drive(f"fxmix:{self.eid}.mix", "time * 25")
        self.assertAlmostEqual(out["effects"][0]["mix"], 0.25)
        self.assertNotIn("mix", self.c["effects"][0])
        out = self.drive(f"fxmask:{self.eid}.cx", "time * 0.5")
        self.assertAlmostEqual(out["effects"][0]["mask"]["cx"], 0.5)
        self.assertAlmostEqual(out["effects"][0]["mix"], 0.25)                 # (both)
        for prop in components.number_props_of(self.c):
            if prop.startswith("fxm"):
                info = components.number_info(self.c, prop)
                self.assertIn("·", info[0])
                self.assertEqual(components.number_at(self.c, prop, 0) / info[2],
                                 curves.value(components._holder_of(self.c, prop.rpartition(".")[0]).get(prop.rpartition(".")[2], info[1]), 0))

    def test_drawn_the_same_by_both_as_keyframes(self):
        prop = f"fxmix:{self.eid}.mix"
        self.e["params"][next(k for k, v in self.e["params"].items() if isinstance(v, (int, float)))] = 40.0
        edit.set_effect_mask(self.p, "c1", self.eid, None)
        for ren in (render.Renderer(), gl_renderer()):
            if ren is None:
                continue
            self.e["mix"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [2 * S, 1.0, 0, 0, 0, 0]]}
            want = pixels(ren.render(copy.deepcopy(self.p), 30, W, H))
            self.e.pop("mix")
            plain = pixels(ren.render(copy.deepcopy(self.p), 30, W, H))
            edit.set_prop_expr(self.p, "c1", prop, "time * 50")
            got = pixels(ren.render(copy.deepcopy(self.p), 30, W, H))
            edit.set_prop_expr(self.p, "c1", prop, "")
            self.assertLess(np.abs(got - want).max(), 3)
            self.assertGreater(np.abs(got - plain).max(), 5)

    def test_where_a_source_sits(self):
        name = next(iter([q.name for q in __import__("kiasecut.fx", fromlist=["get"]).get("builtin:stroke_shadow").params if q.type == "color"]))
        e = edit.add_effect(self.p, "c1", "builtin:stroke_shadow")
        edit.set_effect_source(self.p, "c1", e["id"], name, "image")
        prop = f"fxsrc:{e['id']}:{name}.cx"
        self.assertIn(prop, components.number_props_of(self.c))
        out = self.drive(prop, "0.3")
        self.assertAlmostEqual(out["effects"][1]["sources"][name]["cx"], 0.3)
        self.assertNotAlmostEqual(self.c["effects"][1]["sources"][name].get("cx", 0.0), 0.3)
        edit.bake_prop_expr(self.p, "c1", prop, 30)
        self.assertAlmostEqual(curves.value(self.c["effects"][1]["sources"][name]["cx"], 0), 0.3)

    def test_a_deleted_effect_takes_its_bindings_along(self):
        """Before, the clip was not drawn at all any more."""
        number = next(k for k, v in self.e["params"].items() if isinstance(v, (int, float)) and not isinstance(v, bool))
        for prop in (f"fx:{self.eid}.{number}", f"fxmix:{self.eid}.mix", f"fxmask:{self.eid}.w"):
            self.drive(prop, "1")
        self.drive("transform.x", "0.1")
        self.c["links"] = {f"fxon:{self.eid}": "go", "ac:color": "paint"}
        left = copy.deepcopy(self.c)
        left["effects"] = []                                                      # (an older project that still has them)
        self.assertAlmostEqual(propexpr.at(left, 0)["transform"]["x"], 0.1)
        edit.remove_effect(self.p, "c1", self.eid)
        self.assertEqual(self.c["expr"], {"transform.x": "0.1"})
        self.assertEqual(self.c["links"], {"ac:color": "paint"})

    def test_the_mask_taken_off_lets_go(self):
        self.drive(f"fxmask:{self.eid}.w", "2")
        self.drive(f"fxmix:{self.eid}.mix", "50")
        edit.set_effect_mask(self.p, "c1", self.eid, None)
        self.assertEqual(list(self.c["expr"]), [f"fxmix:{self.eid}.mix"])

    def test_copied_to_another_clip(self):
        swing = lfo.make(amp=20.0, offset=50.0)
        edit.set_prop_expr(self.p, "c1", f"fxmix:{self.eid}.mix", swing)
        what = edit.effect_to_copy(self.c, self.e)
        self.assertNotIn("binds", self.e)
        new = edit.put_effect(self.p, "c2", what)
        self.assertNotIn("binds", new)
        self.assertNotEqual(new["id"], self.eid)
        self.assertEqual(self.d["expr"], {f"fxmix:{new['id']}.mix": swing})
        f = edit.add_filter_clip(self.p, self.e["filter"], 0, effect=what)
        f = f if isinstance(f, dict) else edit.find(self.p, f)[1]
        self.assertEqual(list(f["expr"].values()), [swing])
        self.assertNotIn("binds", f["effects"][0])

    def test_swapped_for_another_filter(self):
        number = next(k for k, v in self.e["params"].items() if isinstance(v, (int, float)) and not isinstance(v, bool))
        self.drive(f"fx:{self.eid}.{number}", "1")
        self.drive(f"fxmix:{self.eid}.mix", "50")
        edit.swap_filter(self.p, "c1", self.eid, "builtin:grayscale")
        self.assertEqual(list(self.c["expr"]), [f"fxmix:{self.eid}.mix"])

    def test_the_panel_has_the_menu_and_marks_them(self):
        from kiasecut.ui.effects_panel import EffectsPanel
        self.drive(f"fxmix:{self.eid}.mix", "time * 5")
        panel = EffectsPanel()
        panel.show_clips([self.c], 0, 30)
        w = panel.widgets[("fxmix:" + self.eid, "mix")]
        self.assertIn("time * 5", w.toolTip())
        asked = []
        panel.menu_extender = lambda menu, ids, prop: asked.append((ids, prop))
        from PySide6.QtCore import QPoint, QTimer
        for key in (("fxmix:" + self.eid, "mix"), ("fxmask:" + self.eid, "cx")):
            QTimer.singleShot(50, lambda: QApplication.activePopupWidget() and QApplication.activePopupWidget().close())
            panel._number_menu(panel.widgets[key], ".".join(key), QPoint(1, 1))
        self.assertEqual(asked, [(["c1"], f"fxmix:{self.eid}.mix"), (["c1"], f"fxmask:{self.eid}.cx")])
        edit.set_prop_expr(self.p, "c1", f"fxmix:{self.eid}.mix", "")
        panel.show_clips([self.c], 0, 30)
        self.assertNotIn("time", panel.widgets[("fxmix:" + self.eid, "mix")].toolTip())


if __name__ == "__main__":
    unittest.main()
