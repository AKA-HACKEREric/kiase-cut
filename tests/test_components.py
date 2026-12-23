"""Components (元件): compounds - live or static - whose clips' words, colours, pictures and
visibility are parameters each clip showing one sets for itself, keyframes included."""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, components, curves, edit, fx, glrender, project, render, renderexport  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import S, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])
RED, BLUE = [1.0, 0.0, 0.0, 1.0], [0.0, 0.0, 1.0, 1.0]


class ComponentTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = proj()
        p["tracks"][0]["clips"] = p["tracks"][0]["clips"][:1]
        a = assets.make(assets.get("shape.rect"), "#ff0000", "#000000", 1920, 1080)
        a.update(w=1920, h=1080)                           # the whole picture
        edit.replace_media(p, "c1", assets.item(a, "/nowhere.svg"), a)
        clip = edit.make_compound(p, p, ["c1"], 0, static=True, component=True)
        self.p, self.cid, self.kid = p, clip["id"], clip["compound_id"]
        self.comp = p["compounds"][self.kid]

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def colour(self, frame=0, x=96, renderer=None):
        view = dict(self.p, tracks=self.p["tracks"])
        im = (renderer or render.Renderer()).render(view, frame, 192, 108)
        return im.pixelColor(x, 54)

    def test_from_the_library_keeps_its_parameters(self):
        """存到 Library and back: the layers get new ids, and the parameters follow them."""
        from kiasecut import userlib
        pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        lib = os.path.join(self.dir, "Library")
        path = userlib.save_compound(lib, os.path.join(lib, "compounds"), "按鈕", self.p, self.kid)
        p2 = proj()
        kid = edit.add_library_compound(p2, userlib.load_compound(path))
        comp = p2["compounds"][kid]
        (cid, prop), = components.param(comp, pr["id"])["binds"]
        self.assertEqual(prop, "color")
        self.assertIn(cid, [c["id"] for c in project.walk_clips(comp["tracks"])])     # bound to its layer
        self.assertNotEqual(cid, "c1")
        self.assertEqual([(q["id"], k) for q, k in components.bound(comp)[cid]], [(pr["id"], "color")])

    def test_from_the_library_what_names_a_layer_names_its_copy(self):
        """A layer bound to another (父子綁定), and one masked by a shape, lost it: the ids they name were of the saved compound."""
        tracks = self.p["compounds"][self.kid]["tracks"]
        tracks.append({"id": "t9", "kind": "video", "name": "", "clips": [dict(copy.deepcopy(tracks[0]["clips"][0]), id="c9")]})
        clips = {c["id"]: c for c in project.walk_clips(tracks)}
        first, *more = clips
        for k in more:
            clips[k]["parent"] = first
            clips[k]["mask"] = {"kind": "track", "clip_id": first}
        self.assertTrue(more)
        pack = {"compounds": {self.kid: json.loads(project.dumps(self.p))["compounds"][self.kid]}, "root": self.kid, "source": "x"}
        p2 = proj()
        kid = edit.add_library_compound(p2, pack)
        top, *rest = project.walk_clips(p2["compounds"][kid]["tracks"])
        self.assertNotEqual(top["id"], first)
        self.assertEqual({(c["parent"], c["mask"]["clip_id"]) for c in rest}, {(top["id"], top["id"])})

    def test_a_parameter_made_by_hand_has_its_own_kind_and_default(self):
        p = edit.add_param(self.p, self.kid, "number", "速度", [])
        self.assertEqual((p["kind"], p["binds"], components.default(self.comp, p)), ("number", [], 0.0))
        edit.set_param_default(self.p, self.kid, p["id"], 2.5)
        self.assertEqual(components.default(self.comp, p), 2.5)
        edit.set_param_kind(self.p, self.kid, p["id"], "color")           # the kind is the user's to define
        self.assertEqual((p["kind"], components.default(self.comp, p)), ("color", [1.0, 1.0, 1.0, 1.0]))
        edit.set_param_default(self.p, self.kid, p["id"], BLUE)
        self.assertEqual(components.default(self.comp, p), BLUE)

    def test_a_parameter_that_sets_a_layer_keeps_its_kind(self):
        p = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        with self.assertRaises(edit.EditError):
            edit.set_param_kind(self.p, self.kid, p["id"], "text")

    def test_a_plain_compound_becomes_a_component_with_its_first_parameter(self):
        edit.unmake_component(self.p, self.kid)
        self.assertFalse(components.is_component(self.p["compounds"][self.kid]))
        p = edit.add_param(self.p, self.kid, "text", "標題", [], make=True)
        self.assertTrue(components.is_component(self.p["compounds"][self.kid]))
        self.assertEqual(components.default(self.p["compounds"][self.kid], p), "")

    def test_made_as_a_component(self):
        self.assertTrue(components.is_component(self.comp))
        self.assertTrue(self.comp["name"].startswith("靜態元件"))
        self.assertTrue(project.is_static(edit.find(self.p, self.cid)[1]))

    def test_instance_colour_and_default(self):
        pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        self.assertEqual(components.default(self.comp, pr)[:3], [1.0, 0.0, 0.0])
        self.assertEqual(self.colour().name(), "#ff0000")
        edit.set_param(self.p, self.cid, "params", pr["id"], BLUE)
        self.assertEqual(self.colour().name(), "#0000ff")
        self.assertEqual(curves.value(self.comp["tracks"][0]["clips"][0]["asset"]["color"], 0)[:3],
                         [1.0, 0.0, 0.0])                  # the component itself is left alone
        edit.reset_params(self.p, self.cid)
        self.assertEqual(self.colour().name(), "#ff0000")

    def test_gpu_draws_the_instance(self):
        try:
            gpu_ = glrender.GLRenderer()
            gpu_.render(dict(self.p, tracks=self.p["tracks"]), 0, 16, 16)
        except Exception as exc:                            # (no OpenGL 3.3 here)
            self.skipTest(f"no OpenGL: {exc}")
        pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        edit.set_param(self.p, self.cid, "params", pr["id"], BLUE)
        self.assertEqual(self.colour(renderer=gpu_).name(), "#0000ff")

    def test_instance_values_animate(self):
        pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        edit.toggle_key(self.p, self.cid, "params", pr["id"], 0)
        edit.set_param(self.p, self.cid, "params", pr["id"], BLUE, S)
        c = edit.find(self.p, self.cid)[1]
        self.assertEqual(curves.value(c["params"][pr["id"]], 0)[:3], [1.0, 0.0, 0.0])
        self.assertIn(S, edit.key_times(c))
        fps = self.p["fps"]
        self.assertEqual(self.colour(0).name(), "#ff0000")
        self.assertEqual(self.colour(round(fps)).name(), "#0000ff")

    def test_visible_and_one_param_per_property(self):
        pv = edit.add_param(self.p, self.kid, "visible", "顯示方塊", [("c1", "visible")])
        edit.set_param(self.p, self.cid, "params", pv["id"], False)
        self.assertEqual(self.colour().name(), "#000000")
        p1 = edit.add_param(self.p, self.kid, "color", "a", [("c1", "color")])
        p2 = edit.add_param(self.p, self.kid, "color", "b", [("c1", "color")])
        self.assertEqual(p1["binds"], [])
        self.assertEqual(p2["binds"], [["c1", "color"]])
        with self.assertRaises(edit.EditError):
            edit.add_param(self.p, self.kid, "text", "字", [("c1", "color")])     # not words

    def test_a_check_parameter_sets_a_filters_on_off_and_its_check_boxes(self):
        e = edit.add_effect(self.comp, "c1", "builtin:mirror")
        c1 = components.layer_index(self.comp)["c1"][1]
        props = components.props_of(c1)
        on, flip = components.FX_ON + e["id"], f"{components.FX_BOOL}{e['id']}.flip_y"
        self.assertIn(on, props)
        self.assertIn(flip, props)
        self.assertEqual(components.prop_kind(flip), "visible")
        self.assertEqual(components.prop_label(c1, flip), "鏡像·上下翻轉")
        p_on = edit.add_param(self.p, self.kid, "visible", "鏡像", [("c1", on)])
        p_flip = edit.add_param(self.p, self.kid, "visible", "上下", [("c1", flip)])
        self.assertEqual((p_on["binds"], p_flip["binds"]), ([["c1", on]], [["c1", flip]]))
        self.assertEqual(components.default(self.comp, p_on), True)
        self.assertEqual(components.default(self.comp, p_flip), False)
        edit.set_param(self.p, self.cid, "params", p_on["id"], False)
        edit.set_param(self.p, self.cid, "params", p_flip["id"], True)
        inst = edit.find(self.p, self.cid)[1]
        got = components.layer_index(components.content(inst, 0))["c1"][1]["effects"][0]
        self.assertTrue(got.get("disabled"))
        self.assertIs(got["params"]["flip_y"], True)
        self.assertNotIn("disabled", self.comp["tracks"][0]["clips"][0]["effects"][0])        # (the component itself is as it was)
        edit.set_param(self.p, self.cid, "params", p_on["id"], True)
        got = components.layer_index(components.content(edit.find(self.p, self.cid)[1], 0))["c1"][1]["effects"][0]
        self.assertNotIn("disabled", got)
        edit.set_param_default(self.p, self.kid, p_on["id"], False)          # (the default goes into the component's own filter)
        edit.set_param_default(self.p, self.kid, p_flip["id"], True)
        own = self.comp["tracks"][0]["clips"][0]["effects"][0]
        self.assertEqual((own.get("disabled"), own["params"]["flip_y"]), (True, True))

    def test_a_parameter_bound_to_a_filter_that_is_gone_still_shows_and_works(self):
        """The filter was deleted: its bindings stay behind unused (the parameter list and the layer list threw on them)."""
        e = edit.add_effect(self.comp, "c1", "builtin:mirror")
        e2 = edit.add_effect(self.comp, "c1", "builtin:blur")
        c1 = components.layer_index(self.comp)["c1"][1]
        pc = edit.add_param(self.p, self.kid, "visible", "反轉", [("c1", components.FX_ON + e["id"])])
        pn = edit.add_param(self.p, self.kid, "number", "模糊", [("c1", f"fx:{e2['id']}.radius")]) \
            if any(q.name == "radius" for q in fx.def_of(e2).params) else None
        c1["effects"] = []                                   # (both filters deleted)
        self.assertEqual(components.prop_label(c1, components.FX_ON + e["id"]), "（已刪除的效果）")
        self.assertEqual(components.default(self.comp, pc), True)         # (its own default: no layer has it any more)
        if pn:
            self.assertEqual(components.prop_label(c1, pn["binds"][0][1]), "（已刪除的效果）")
        edit.set_param(self.p, self.cid, "params", pc["id"], False)
        components.content(edit.find(self.p, self.cid)[1], 0)             # (nothing to set, and no error)
        edit.set_param_default(self.p, self.kid, pc["id"], False)

    def test_a_filters_prop_is_the_one_at_the_same_place_of_every_selected_layer(self):
        mk = lambda *es: {"id": "x", "effects": [{"id": i, "filter": f} for i, f in es]}
        a, b = mk(("a1", "builtin:blur"), ("a2", "builtin:mirror")), mk(("b1", "builtin:blur"), ("b2", "builtin:mirror"))
        self.assertEqual(components.prop_in(a, components.FX_ON + "a2", b), components.FX_ON + "b2")
        self.assertEqual(components.prop_in(a, "fxb:a2.flip_y", b), "fxb:b2.flip_y")
        self.assertEqual(components.prop_in(a, "fx:a1.radius", b), "fx:b1.radius")
        self.assertEqual(components.prop_in(a, "transform.x", b), "transform.x")            # (not a filter's: as it is)
        self.assertIsNone(components.prop_in(a, components.FX_ON + "a2", mk(("b1", "builtin:blur"))))     # (no such filter there)
        self.assertIsNone(components.prop_in(a, components.FX_ON + "a2", mk(("b1", "builtin:mirror"), ("b2", "builtin:blur"))))
        self.assertEqual(components.prop_in(a, components.FX_ON + "a2", a), components.FX_ON + "a2")

    def test_a_component_parameter_can_set_a_parameter_of_a_component_inside_it(self):
        """Passed down: the outer component's colour sets the inner instance's colour (and its number, and its check box)."""
        inner_color = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        inner_num = edit.add_param(self.p, self.kid, "number", "大小", [])
        inner_show = edit.add_param(self.p, self.kid, "visible", "顯示方塊", [("c1", "visible")])
        outer = edit.make_compound(self.p, self.p, [self.cid], 0, static=True, component=True)
        okid = outer["compound_id"]
        comp = self.p["compounds"][okid]
        inst = components.layer_index(comp)[self.cid][1]
        props = components.props_of(inst)
        for prop in (f"inst:color:{inner_color['id']}", f"params.{inner_num['id']}", f"inst:visible:{inner_show['id']}"):
            self.assertIn(prop, props)
        self.assertEqual(components.prop_kind(f"inst:color:{inner_color['id']}"), "color")
        self.assertEqual(components.prop_label(inst, f"inst:color:{inner_color['id']}"), "主色")
        oc = edit.add_param(self.p, okid, "color", "外色", [(self.cid, f"inst:color:{inner_color['id']}")])
        on = edit.add_param(self.p, okid, "number", "外大小", [(self.cid, f"params.{inner_num['id']}")])
        os_ = edit.add_param(self.p, okid, "visible", "外顯示", [(self.cid, f"inst:visible:{inner_show['id']}")])
        self.assertEqual([x["binds"] for x in (oc, on, os_)], [[[self.cid, f"inst:color:{inner_color['id']}"]],
                                                              [[self.cid, f"params.{inner_num['id']}"]],
                                                              [[self.cid, f"inst:visible:{inner_show['id']}"]]])
        self.assertEqual(components.default(comp, oc), RED[:3] + [1.0])             # (the inner instance's: the inner default)
        with self.assertRaises(edit.EditError):                                      # (a colour parameter cannot set a number)
            edit.add_param(self.p, okid, "color", "x", [(self.cid, f"params.{inner_num['id']}")])
        outer_clip = next(c for c in project.all_clips(self.p) if c.get("compound_id") == okid)
        edit.set_param(self.p, outer_clip["id"], "params", oc["id"], BLUE)
        edit.set_param(self.p, outer_clip["id"], "params", on["id"], 7.0)
        shown = components.layer_index(components.content(edit.find(self.p, outer_clip["id"])[1], 0))[self.cid][1]
        self.assertEqual(curves.value(shown["params"][inner_color["id"]], 0)[:3], [0.0, 0.0, 1.0])
        self.assertEqual(shown["params"][inner_num["id"]], 7.0)
        self.assertEqual(self.colour().name(), "#0000ff")                            # (drawn through both levels)
        edit.set_param_default(self.p, okid, oc["id"], RED)                          # (the default goes into the inner instance)
        self.assertEqual(curves.value(components.layer_index(comp)[self.cid][1]["params"][inner_color["id"]], 0)[:3], [1.0, 0.0, 0.0])

    def lfo_clip(self):
        """A static clip (made from c1) whose layer's opacity an LFO swings: 50 % +- 50 %, one cycle a second."""
        from kiasecut import lfo
        c1 = components.layer_index(self.comp)["c1"][1]
        c1["expr"] = {"transform.opacity": lfo.make("sine", unit="hz", rate=1.0, amp=50.0, offset=50.0, bipolar=True)}
        return c1

    def test_a_static_clips_lfo_stays_at_its_start_with_read_time_off(self):
        self.lfo_clip()
        inst = edit.find(self.p, self.cid)[1]
        inst.pop("static_live", None)
        at = lambda t: components.layer_index(components.content(inst, t))["c1"][1]
        for t in (0, 250_000, 750_000):
            self.assertAlmostEqual(components.number_at(at(t), "transform.opacity", 0), 50.0, places=3, msg=t)
        self.assertFalse(at(250_000).get("expr"))                                   # (the renderer must not swing it either)
        fps = self.p["fps"]
        for renderer in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            a, b = (self.colour(round(fps * x), renderer=renderer).red() for x in (0.25, 0.75))
            self.assertLess(abs(a - b), 3, type(renderer).__name__)

    def test_old_projects_static_clips_with_lfos_read_the_time(self):
        self.lfo_clip()
        inst = edit.find(self.p, self.cid)[1]
        inst.pop("static_live", None)
        stored = json.loads(project.dumps(self.p))
        stored["version"] = 10                                                  # (before 讀取時間 decided it, the LFO swung)
        self.assertTrue(edit.find(project.normalize(stored), self.cid)[1].get("static_live"))
        stored = json.loads(project.dumps(self.p))                              # (a project of now: left off)
        self.assertFalse(edit.find(project.normalize(stored), self.cid)[1].get("static_live"))

    def test_a_static_clips_lfo_swings_as_the_clip_made_from_it_plays(self):
        c1 = self.lfo_clip()
        inst = edit.find(self.p, self.cid)[1]
        inst["static_live"] = True                                              # (讀取時間 on)
        self.assertTrue(edit.has_lfo([c1]))
        at = lambda t: components.layer_index(components.content(inst, t))["c1"][1]
        self.assertAlmostEqual(components.number_at(at(0), "transform.opacity", 0), 50.0, places=3)        # (the sine's 0)
        self.assertAlmostEqual(components.number_at(at(250_000), "transform.opacity", 0), 100.0, places=3)  # (a quarter cycle: its peak)
        self.assertAlmostEqual(components.number_at(at(750_000), "transform.opacity", 0), 0.0, places=3)
        self.assertFalse(at(250_000).get("expr"))                                   # (the renderer must not swing it again)
        self.assertIn("expr", c1)                                               # (the component itself is as it was)
        fps = self.p["fps"]                                                     # (and the picture itself, in both renderers)
        for renderer in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            peak, trough = (self.colour(round(fps * x), renderer=renderer).red() for x in (0.25, 0.75))
            self.assertGreater(peak, 240, type(renderer).__name__)
            self.assertLess(trough, 15, type(renderer).__name__)

    def test_static_clips_with_lfos_put_together_into_another_static_clip_keep_swinging(self):
        """The inner static clip is drawn at the outer one's time: its LFO is not frozen at the outer picture's 0."""
        self.lfo_clip()
        outer = edit.make_compound(self.p, self.p, [self.cid], 0, static=True)       # (the static clip made from c1 goes into another)
        inst = edit.find(self.p, outer["id"])[1]
        self.assertTrue(components.swings(inst["compound"]))
        at = lambda t: components.layer_index(components.content(inst, t))[self.cid][1]
        opacity = lambda t: components.number_at(components.layer_index(components.content(at(t), 0))["c1"][1], "transform.opacity", 0)
        self.assertAlmostEqual(opacity(0), 50.0, places=3)
        self.assertAlmostEqual(opacity(250_000), 100.0, places=3)
        self.assertAlmostEqual(opacity(750_000), 0.0, places=3)
        fps = self.p["fps"]
        for renderer in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            peak, trough = (self.colour(round(fps * x), renderer=renderer).red() for x in (0.25, 0.75))
            self.assertGreater(peak, 240, type(renderer).__name__)
            self.assertLess(trough, 15, type(renderer).__name__)

    def test_turning_clips_into_a_static_clip_keeps_or_bakes_their_lfo(self):
        from kiasecut import lfo
        for mode in ("keep", "bake"):
            p = proj()
            p["tracks"][0]["clips"] = p["tracks"][0]["clips"][:1]
            c = p["tracks"][0]["clips"][0]
            c["expr"] = {"transform.opacity": lfo.make("sine", unit="hz", rate=1.0, amp=50.0, offset=50.0, bipolar=True)}
            clip = edit.make_compound(p, p, ["c1"], c["start_us"] + 250_000, static=True, lfo_mode=mode)
            layer = p["compounds"][clip["compound_id"]]["tracks"][0]["clips"][0]
            if mode == "keep":
                self.assertTrue(lfo.is_lfo(layer["expr"]["transform.opacity"]))
            else:
                self.assertNotIn("expr", layer)
                self.assertAlmostEqual(components.number_at(layer, "transform.opacity", 0), 100.0, places=3)     # (the peak, where it was frozen)

    def test_text_and_picture(self):
        txt = {"id": "tx", "type": "text", "name": "", "start_us": 0, "duration_us": S,
               "text": {"content": "原本", "size": 5.0, "color": [1, 1, 1]},
               "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
        self.comp["tracks"].append({"id": "tt", "kind": "text", "name": "t", "clips": [txt]})
        pt = edit.add_param(self.p, self.kid, "text", "標題", [("tx", "content")])
        pi = edit.add_param(self.p, self.kid, "image", "圖", [("c1", "source")])
        png = os.path.join(self.dir, "g.png")
        im = QImage(40, 20, QImage.Format_ARGB32)
        im.fill(QColor("#00ff00"))
        im.save(png)
        edit.set_param(self.p, self.cid, "params", pt["id"], "新的字")
        edit.set_param(self.p, self.cid, "params", pi["id"], png)
        c = edit.find(self.p, self.cid)[1]
        got = components.content(c, 0)
        index = components.layer_index(got)
        self.assertEqual(index["tx"][1]["text"]["content"], "新的字")
        self.assertEqual(index["c1"][1]["media"], {"path": png, "width": 40, "height": 20})
        self.assertNotIn("asset", index["c1"][1])
        self.assertEqual(self.comp["tracks"][1]["clips"][0]["text"]["content"], "原本")
        self.assertEqual(self.colour(x=10).name(), "#00ff00")              # (beside the words)

    def test_picture_placed_in_its_frame(self):
        pi = edit.add_param(self.p, self.kid, "image", "圖", [("c1", "source")])
        png = os.path.join(self.dir, "g.png")
        im = QImage(160, 90, QImage.Format_ARGB32)                          # 16:9, as the frame
        im.fill(QColor("#00ff00"))
        im.save(png)
        edit.set_param(self.p, self.cid, "params", pi["id"], png)
        g = "place:" + pi["id"]
        edit.set_param(self.p, self.cid, g, "w", 0.5)                       # half as big,
        edit.set_param(self.p, self.cid, g, "h", 0.5)
        edit.set_param(self.p, self.cid, g, "cx", 0.5)                      # its centre a quarter right
        c = edit.find(self.p, self.cid)[1]
        self.assertEqual(components.content(c, 0)["tracks"][0]["clips"][0]["place"],
                         {"cx": 0.5, "cy": 0.0, "w": 0.5, "h": 0.5})
        rs = [render.Renderer()]
        try:
            rs.append(glrender.GLRenderer())
        except Exception:
            pass
        for r in rs:                                                         # (192 px wide: it covers 96 - 192)
            name = type(r).__name__
            self.assertEqual(self.colour(x=60, renderer=r).name(), "#000000", name)
            self.assertEqual(self.colour(x=144, renderer=r).name(), "#00ff00", name)
        self.assertTrue(renderexport.needs_renderer(self.p))
        edit.toggle_key(self.p, self.cid, g, "cx", 0)                        # it moves: keyframes
        edit.set_param(self.p, self.cid, g, "cx", -0.5, S)
        self.assertIn(S, edit.key_times(c))
        self.assertEqual(self.colour(round(self.p["fps"]), x=48).name(), "#00ff00")
        edit.reset_params(self.p, self.cid, [pi["id"]])                      # ↺: the picture and its place
        self.assertNotIn("places", c)
        edit.set_param(self.p, self.cid, g, "w", 0.5)
        edit.delete_param(self.p, self.kid, pi["id"])
        self.assertNotIn("places", c)
        with self.assertRaises(edit.EditError):
            edit.set_param(self.p, self.cid, g, "w", 0.5)                    # (no such parameter now)

    def test_saved_paths_and_round_trip(self):
        pi = edit.add_param(self.p, self.kid, "image", "圖", [("c1", "source")])
        png = os.path.join(self.dir, "media", "g.png")
        os.makedirs(os.path.dirname(png))
        QImage(4, 4, QImage.Format_ARGB32).save(png)
        edit.set_param(self.p, self.cid, "params", pi["id"], png)
        path = os.path.join(self.dir, "x.kiasecut.json")
        project.save(self.p, path)
        with open(path, encoding="utf-8") as fh:
            stored = json.load(fh)
        clip = next(c for t in stored["compounds"]["tl1"]["tracks"] for c in t["clips"] if c["id"] == self.cid)
        self.assertEqual(clip["params"][pi["id"]], "media/g.png")
        back = project.load(path)
        c = edit.find(back, self.cid)[1]
        self.assertEqual(os.path.normpath(c["params"][pi["id"]]), os.path.normpath(png))

    def test_defaults_set_and_params_deleted(self):
        pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        edit.set_param(self.p, self.cid, "params", pr["id"], BLUE)
        edit.set_param_default(self.p, self.kid, pr["id"], [0.0, 1.0, 0.0, 1.0])
        self.assertEqual(components.default(self.comp, pr)[:3], [0.0, 1.0, 0.0])
        edit.delete_param(self.p, self.kid, pr["id"])
        self.assertNotIn("params", edit.find(self.p, self.cid)[1])
        self.assertEqual(self.colour().name(), "#00ff00")

    def test_back_to_static(self):
        pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        edit.set_param(self.p, self.cid, "params", pr["id"], BLUE)
        edit.unmake_component(self.p, self.kid)
        self.assertFalse(components.is_component(self.comp))
        self.assertNotIn("params", edit.find(self.p, self.cid)[1])
        edit.make_component(self.p, self.kid)
        self.assertTrue(components.is_component(self.comp))


class LiveComponentTests(unittest.TestCase):
    """A live component (not static): played like any compound, its clips set at any time."""

    def setUp(self):
        p = proj()
        p["tracks"][0]["clips"] = p["tracks"][0]["clips"][:1]
        a = assets.make(assets.get("shape.rect"), "#ff0000", "#000000", 1920, 1080)
        a.update(w=1920, h=1080)
        edit.replace_media(p, "c1", assets.item(a, "/nowhere.svg"), a)
        clip = edit.make_compound(p, p, ["c1"], component=True)
        self.p, self.cid, self.kid = p, clip["id"], clip["compound_id"]
        self.comp = p["compounds"][self.kid]

    def colour(self, frame=0):
        view = dict(self.p, tracks=self.p["tracks"])
        return render.Renderer().render(view, frame, 192, 108).pixelColor(96, 54).name()

    def test_live_instance(self):
        self.assertTrue(components.is_component(self.comp))
        self.assertFalse(self.comp.get("static"))
        self.assertTrue(self.comp["name"].startswith("元件"))
        self.assertFalse(project.is_static(edit.find(self.p, self.cid)[1]))
        pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        self.assertFalse(renderexport.needs_renderer(self.p))
        edit.set_param(self.p, self.cid, "params", pr["id"], BLUE)
        self.assertEqual(self.colour(), "#0000ff")
        self.assertTrue(renderexport.needs_renderer(self.p))     # (MLT would show the component's own)

    def test_shown_on_a_hidden_track(self):
        c2 = dict(edit.find(self.comp, "c1")[1], id="c9", start_us=S)
        tr = self.comp["tracks"][0]
        tr["clips"].append(c2)
        tr["hidden"] = True
        pv = edit.add_param(self.p, self.kid, "visible", "顯示", [("c1", "visible")])
        with self.assertRaises(edit.EditError):                 # (the default would hide c9 too)
            edit.set_param_default(self.p, self.kid, pv["id"], True)
        edit.set_param(self.p, self.cid, "params", pv["id"], True)
        got = components.content(edit.find(self.p, self.cid)[1], 0)["tracks"]
        self.assertEqual([([c["id"] for c in t["clips"]], bool(t.get("hidden"))) for t in got[:2]],
                         [(["c9"], True), (["c1"], False)])

    def test_any_compound_converts(self):
        edit.unmake_component(self.p, self.kid)
        self.assertFalse(components.is_component(self.comp))
        edit.make_component(self.p, self.kid)
        self.assertTrue(components.is_component(self.comp))
        with self.assertRaises(edit.EditError):
            edit.make_component(self.p, "tl1")                   # (a timeline is not one)

    def test_timeline_menu(self):
        from PySide6.QtWidgets import QMenu
        from kiasecut.ui.timeline import Timeline
        tl = Timeline()
        view = {"width": 1920, "height": 1080, "fps": 60.0, "duration_us": 2 * S, "tracks": self.comp["tracks"],
                "compounds": self.p["compounds"], "open_component": self.comp}
        tl.set_project(view)
        edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])
        self.assertIn("c1", tl._bound())
        got = []
        tl.paramBind.connect(lambda *a: got.append(a))
        from kiasecut.ui.params import param_menu
        menu = QMenu()
        param_menu(menu, self.comp, [self.comp["tracks"][0]["clips"][0]], tl.paramBind.emit, tl.paramUnbind.emit)
        next(a for a in menu.actions()[0].menu().actions() if a.text() == "新參數：外框顏色").trigger()
        self.assertEqual(got, [("", "stroke_color", ["c1"])])


class ComponentUiTests(unittest.TestCase):
    """The layer panel's 參數 and 設為參數, the inspector's 元件參數."""

    def setUp(self):
        t = ComponentTests("test_made_as_a_component")
        t.setUp()
        self.addCleanup(t.tearDown)
        self.p, self.cid, self.kid, self.comp = t.p, t.cid, t.kid, t.comp
        self.pr = edit.add_param(self.p, self.kid, "color", "主色", [("c1", "color")])

    def test_layer_panel(self):
        from PySide6.QtWidgets import QMenu
        from kiasecut.ui.layers import LayerPanel
        panel = LayerPanel()
        panel.set_layers(self.comp, set(), None)
        self.assertFalse(panel.params_box.isHidden())
        self.assertTrue(panel.to_component.isHidden())
        self.assertIn("主色", panel.params.item(0).text())
        got = []
        panel.paramBind.connect(lambda pid, prop, ids: got.append((pid, prop, ids)))
        panel.paramUnbind.connect(got.append)
        menu = QMenu()
        from kiasecut.ui.params import param_menu
        param_menu(menu, self.comp, [self.comp["tracks"][0]["clips"][0]], panel.paramBind.emit, panel.paramUnbind.emit)
        sub = {a.text(): a for a in menu.actions()}
        bind = {a.text(): a for a in sub["設為參數"].menu().actions()}
        self.assertIn("新參數：填充顏色", bind)
        bind["　交給「主色」：外框顏色"].trigger()
        sub["解除參數"].menu().actions()[0].trigger()
        self.assertEqual(got, [(self.pr["id"], "stroke_color", ["c1"]), [("c1", "color")]])
        edit.unmake_component(self.p, self.kid)
        panel.set_layers(self.comp, set(), None)
        self.assertTrue(panel.params_box.isHidden())             # (a plain compound takes no parameters: 轉為元件 first)
        self.assertFalse(panel.to_component.isHidden())

    def placed_picture(self):
        """An image parameter on c1 with a 16:9 green picture, placed half size, a quarter right."""
        pi = edit.add_param(self.p, self.kid, "image", "圖", [("c1", "source")])
        png = os.path.join(tempfile.mkdtemp(), "g.png")
        self.addCleanup(shutil.rmtree, os.path.dirname(png), True)
        im = QImage(160, 90, QImage.Format_ARGB32)
        im.fill(QColor("#00ff00"))
        im.save(png)
        edit.set_param(self.p, self.cid, "params", pi["id"], png)
        for k, v in (("w", 0.5), ("h", 0.5), ("cx", 0.5)):
            edit.set_param(self.p, self.cid, "place:" + pi["id"], k, v)
        return pi

    def test_picture_placed_on_the_preview(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from kiasecut.ui.preview import LayerFrame, MaskGeo, Preview
        pi = self.placed_picture()
        g = "place:" + pi["id"]
        pv = Preview()
        pv.resize(960, 540)                                                  # the canvas at half size
        pv.set_scene(self.p, 0, self.cid)
        pv.set_mask_mode(True, g)
        frame = LayerFrame(pv.selected_box(), pi["id"])
        geo = MaskGeo(frame, pv.mask_of(edit.find(self.p, self.cid)[1]))
        self.assertAlmostEqual(geo.centre().x(), 1440, places=3)             # (canvas px)
        self.assertEqual([n for n, _ in geo.handles(1.0)], ["w", "h", "wh"])  # (no turning)
        self.assertFalse(pv.grab().isNull())                                 # (its outline and handles drawn)
        got = []
        pv.paramsCommitted.connect(lambda *a: got.append(a))
        a, b = QPoint(720, 270), QPoint(620, 270)
        QTest.mousePress(pv, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(pv, QPoint(670, 270))
        QTest.mouseMove(pv, b)
        QTest.mouseRelease(pv, Qt.LeftButton, Qt.NoModifier, b)
        self.assertEqual(len(got), 1)
        cid, group, vals = got[0]
        self.assertEqual((cid, group), (self.cid, g))
        self.assertAlmostEqual(vals["cx"], 0.5 - 200 / 960, places=3)
        for k, v in vals.items():
            edit.set_param(self.p, cid, group, k, v)                          # (a valid edit)

    def test_inspector_places_the_picture(self):
        from kiasecut.ui.inspector import Inspector
        pi = self.placed_picture()
        g = "place:" + pi["id"]
        ins = Inspector()
        got, places = [], []
        ins.paramEdited.connect(lambda ids, gr, k, v: got.append((gr, k, v)))
        ins.placeEditChanged.connect(lambda: places.append(ins.place_edit))
        c = edit.find(self.p, self.cid)[1]
        ins.show_clips([c], 0, 60)
        self.assertEqual(ins.widgets[(g, "cx")].value(), 0.5)
        self.assertEqual(ins.widgets[(g, "w")].value(), 0.5)
        self.assertTrue(ins.widgets[("reset", pi["id"])].isEnabled())
        ins.widgets[(g, "cy")].edited.emit(0.25)
        ins._flush()
        self.assertEqual(got, [(g, "cy", 0.25)])
        ins.widgets[("place_edit", pi["id"])].click()
        self.assertEqual(places, [pi["id"]])
        ins.show_clips([], 0, 60)                                            # nothing selected: off
        self.assertEqual(places, [pi["id"], None])

    def test_inspector(self):
        from kiasecut.ui.inspector import Inspector
        ins = Inspector()
        got = []
        ins.paramEdited.connect(lambda ids, g, k, v: got.append((ids, g, k, v)))
        c = edit.find(self.p, self.cid)[1]
        ins.show_clips([c], 0, 60)
        self.assertEqual(ins.widgets["類型"].text(), "靜態元件")
        self.assertEqual(ins.widgets[("params", self.pr["id"])].text(), "#ff0000")
        self.assertFalse(ins.widgets[("reset", self.pr["id"])].isEnabled())
        ins._queue("params", self.pr["id"], BLUE)
        ins._flush()
        self.assertEqual(got, [([self.cid], "params", self.pr["id"], BLUE)])
        edit.set_param(self.p, self.cid, "params", self.pr["id"], BLUE)
        ins.show_clips([c], 0, 60)
        self.assertEqual(ins.widgets[("params", self.pr["id"])].text(), "#0000ff")
        self.assertTrue(ins.widgets[("reset", self.pr["id"])].isEnabled())


if __name__ == "__main__":
    unittest.main()
