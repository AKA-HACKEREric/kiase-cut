"""An infinite number, or one that is not a number, linked into a number of a shape, a text, a sound picture or a path node: its largest, its
smallest, or its default - what that number typed in draws - and the clip does not go. Any other number stays as it is, past the range too."""
import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import test_menu_infinite as menus  # noqa: E402
from kiasecut import assets, edit, fx, glrender, nodegraph as ng, project, render  # noqa: E402
from kiasecut.nodegraph import nodetypes  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_even_numbers import build  # noqa: E402
from test_svg_out import H, W, shape  # noqa: E402


def built_in(key):
    return {"kind": "shape", "asset": {"key": key}}


def path_node(op):
    return {"kind": "vector", "op": op}


# (node, the parameters a number that is not finite made the clip vanish by, what else is set)
CASES = (
    (built_in("shape.triangle"), ("sides", "w", "h"), {}),
    (built_in("shape.star"), ("points", "rotation", "cx"), {}),
    (built_in("shape.grid"), ("gcols", "grows"), {}),
    (built_in("shape.circle"), ("arc_start",), {}),
    (built_in("shape.ring"), ("arc_start",), {}),
    (built_in("gradient.0"), ("angle",), {}),
    ({"kind": "text"}, ("size", "letter_spacing", "line_spacing", "italic_deg", "max_chars", "max_lines", "baseline", "scale_h", "scale_v", "indent", "stroke",
                        "box_w", "box_h"), {}),
    ({"kind": "waveform"}, ("length_ms", "line_w", "w", "h"), {}),
    ({"kind": "waveform"}, ("smooth",), {"style": "填滿"}),
    ({"kind": "spectrum"}, ("gap", "smooth", "w", "h"), {}),
    (path_node("points"), ("spacing",), {}),
    (path_node("wave"), ("wavelength",), {}),
    (path_node("grid"), ("dx", "dy"), {}),
    (path_node("scribble"), ("spacing", "phase"), {}),
    (path_node("spiral"), ("turns",), {}),
    (path_node("tile"), ("angle", "scale", "gap", "offset"), {}),
    (path_node("dash"), ("length", "gap", "width"), {}),
    (path_node("line"), ("angle",), {}),
)
TYPED = {"inf": lambda p: p.hi, "minus": lambda p: p.lo, "nan": lambda p: p.default}


def whole(node):
    return {"type": ng.SOURCE, **json.loads(json.dumps(node))}


def params_of(node):
    """{name: Param} of the sockets of a drawn node, those that say where it sits too."""
    return {s.param.name: s.param for s in nodetypes.of(node).inputs(node) if s.param is not None}


class FloatInfinite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.renderers = [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else [])

    @classmethod
    def tearDownClass(cls):
        for r in cls.renderers:
            r.close()

    def pictures(self, node, settings, name, fed_by=None, typed=None):
        """What every renderer draws of the node with parameter `name` linked to menus.NUMBERS' fed_by, or with `typed` in it: [(picture, errors)]."""
        g, values, ids = build(menus.NUMBERS, menus.LINKS, **menus.SETTINGS)
        p = project.new(W, H, 30)
        c = shape(p, w=300, h=200)
        e = edit.add_effect(p, c["id"], fx.GRAPH)
        e["graph"] = g
        e["params"].update(values)
        nid = edit.add_graph_node(p, c["id"], e["id"], whole(node))
        if node["kind"] == "vector":
            star = edit.add_graph_node(p, c["id"], e["id"], whole(built_in("shape.star")))
            for sock in ng.vecop_sockets(e["graph"]["nodes"][nid]):
                ng.connect(e["graph"], star, nid, sock)
        ng.connect(e["graph"], nid, ids["output"], "src")
        for k, v in settings.items():
            e["params"][ng.param_key(nid, k)] = v
        if fed_by:
            e["graph"]["links"].append({"from": ids[fed_by], "to": nid, "socket": ng.PARAM + name})        # (as a project has it: one that could not be made now too)
        else:
            e["params"][ng.param_key(nid, name)] = typed
        view = project.link(json.loads(project.dumps(project.link(p))))
        out = []
        for r in self.renderers:
            del r.errors[:]                                                  # (they add up from picture to picture)
            out.append((render.image_to_array(r.render(view, 0, W, H, alpha=True)).copy(), list(r.errors)))
        return out

    def test_it_draws_what_the_number_typed_in_draws(self):
        for node, names, settings in CASES:
            ps = params_of(whole(node))
            for name in names:
                p = ps[name]
                for fed_by, number in TYPED.items():
                    v = number(p)
                    if p.type == "vec2" and fed_by != "nan":
                        v = [v, v]
                    with self.subTest(node=node, param=name, fed_by=fed_by):
                        linked, by_hand = self.pictures(node, settings, name, fed_by), self.pictures(node, settings, name, typed=v)
                        for (a, wrong), (b, _) in zip(linked, by_hand):
                            self.assertEqual(wrong, [])
                            self.assertTrue((a == b).all())

    def test_the_three_are_told_apart(self):
        pics = [self.pictures({"kind": "text"}, {}, "size", fed_by) for fed_by in TYPED]
        for i in range(len(self.renderers)):
            a, b, c = (pic[i][0].tobytes() for pic in pics)
            self.assertEqual(len({a, b, c}), 3)

    def test_the_number_a_parameter_is(self):
        p = fx.Param("x", "float", 2.5, -3.0, 7.0)
        for v, want in ((math.inf, 7.0), (-math.inf, -3.0), (math.nan, 2.5), (1e30, 1e30), (-50.0, -50.0), (0.25, 0.25)):
            self.assertEqual(fx.finite(p, v), want)
        p = fx.Param("x", "vec2", [2.0, 3.0], -5.0, 9.0)
        self.assertEqual(fx.finite(p, [math.nan, math.nan]), [2.0, 3.0])
        self.assertEqual(fx.finite(p, [math.inf, 1e30]), [9.0, 1e30])
        self.assertEqual(fx.finite(p, [0.5, -math.inf]), [0.5, -5.0])

    def test_every_number_of_every_drawn_node_has_one(self):
        nodes = [built_in(a.key) for a in assets.ASSETS if a.cat in ("solid", "gradient", "shape")] + [{"kind": "text"}] + \
            [{"kind": k} for k in ng.SOUND_PICTURES] + [path_node(op) for op, _name in ng.VECOPS]
        seen = 0
        for node in nodes:
            for p in params_of(whole(node)).values():
                if p.type in ("float", "vec2", "vec3"):
                    for v in (math.inf, -math.inf, math.nan):
                        with self.subTest(node=node, param=p.name, v=v):
                            got = fx.finite(p, v if p.type == "float" else [v] * len(p.default))
                            for x in [got] if p.type == "float" else got:
                                self.assertTrue(math.isfinite(x) and p.lo <= x <= p.hi)
                                seen += 1
        self.assertGreater(seen, 500)

    def test_the_points_dragged_by_hand_take_no_link(self):
        """移動點 keeps them as a list in a parameter it never shows: no number is a list."""
        g = ng.new_graph()
        nid = ng.add_node(g, whole(path_node("movepoints")))
        self.assertNotIn(ng.PARAM + "edits", [s for s, _label in ng.sockets(g["nodes"][nid])])
        self.assertIn("edits", [p.name for p in ng.node_def(g["nodes"][nid]).params])          # (it is still kept)
        with self.assertRaises(ng.GraphError):
            ng.connect(g, "input", nid, ng.PARAM + "edits")
        by_hand = {"amount": 0.0, "edits": [[0, 0, 0, 40.0, 0.0]]}
        moved, still = (self.pictures(path_node("movepoints"), {**by_hand, "edits": edits}, "amount", typed=0.0) for edits in (by_hand["edits"], []))
        for (a, wrong), (b, _) in zip(moved, still):
            self.assertEqual(wrong, [])
            self.assertFalse((a == b).all())
        for (a, wrong), (b, _) in zip(self.pictures(path_node("movepoints"), by_hand, "edits", fed_by="big"), moved):       # (a link of an older project)
            self.assertEqual(wrong, [])
            self.assertTrue((a == b).all())


if __name__ == "__main__":
    unittest.main()
