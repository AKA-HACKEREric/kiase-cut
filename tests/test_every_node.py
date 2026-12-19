"""Every node of the add menu, one by one (the audit, test_node_audit.py, tries every kind of link on a few nodes; this tries
every node): put into a node effect with the clip's picture in its picture inputs and each of its outputs shown in turn, it is drawn
by both renderers without an error and alike, the same when drawn again and after the project was saved and loaded; every choice of
every menu and both ends of every number draw without an error; a number, a tick, a colour or a vector linked in from a constant node
gives what the same value typed into the field gives. The nodes of a 路徑效果's menu the same way on a shape's outline."""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, fx, glrender, nodegraph as ng, nodemenu, project, render  # noqa: E402
from kiasecut.nodegraph import kinds as K, nodetypes, validate  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H, US = 96, 54, 1_000_000
FRAME = 15
EXPOSURE = "builtin:nodes/exposure"
CONSTANT = {K.FLOAT: "builtin:nodes/value", K.INT: "builtin:nodes/integer", K.BOOL: "builtin:nodes/boolean", K.COLOR: "builtin:nodes/rgb",
            K.VEC2: "builtin:nodes/vector", K.VEC3: "builtin:nodes/vector"}
SLOW_S = 2.0                             # a picture this small taking longer than this is a node that hangs the editor at a real size
# a number linked in that is, on purpose, not the field's: Blender's Rotate takes radians from a link and shows degrees in its field
OTHER_UNIT = {("builtin:nodes/rotate", "angle")}


def unlike(a, b, by, near=0):
    """How many pixels of two pictures differ by more than `by` - when that is more than a hundredth of them, else 0: a few pixels at
    an edge (a derivative taken across a cut, a half-covered pixel) are the card's rounding, not another picture. near: a pixel is
    alike when the other picture has it that many pixels away (an outline's picture can sit half a pixel off the canvas's pixels:
    the two renderers round that to different sides)."""
    worst = np.abs(a - b).max(axis=2)
    for dy in range(-near, near + 1):
        for dx in range(-near, near + 1):
            if dx or dy:
                moved = np.roll(b, (dy, dx), axis=(0, 1))
                worst = np.minimum(worst, np.maximum(np.abs(a - moved).max(axis=2), np.abs(np.roll(a, (-dy, -dx), axis=(0, 1)) - b).max(axis=2)))
    n = int((worst > by).sum())
    return n if n > a.shape[0] * a.shape[1] // 100 else 0


def menu_nodes(items, path=""):
    """(where it is in the menu, the node as the menu adds it) of every item of a nodemenu layout."""
    for it in items:
        if it == nodemenu.SEP:
            continue
        if it == nodemenu.SHAPES:
            for a in assets.ASSETS:
                if a.cat == "shape":
                    yield f"{path}/形狀/{a.name}", {"type": ng.SOURCE, "kind": "shape", "asset": {"key": a.key}}
        elif it == nodemenu.PARTICLES:
            for a in assets.ASSETS:
                if a.cat == "particle":
                    yield f"{path}/粒子/{a.name}", {"type": ng.FILTER, "ref": "builtin:particle_system",
                                                   "set": assets.particle_values(a.key.split(".", 1)[1])}
        elif isinstance(it, str):
            yield f"{path}/{it}", {"type": ng.FILTER, "ref": nodemenu.ref_of(it)}
        elif it[0] == "menu":
            yield from menu_nodes(it[2], f"{path}/{it[1]}")
        else:
            yield f"{path}/{it[1]}", dict(it[2])


def unique(found):
    seen, out = set(), []
    for label, node in found:
        key = json.dumps(node, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            out.append((label, node))
    return out


def vfx_nodes():
    """Every node a node effect's add menu holds, and the built-in effects it lists after them."""
    out = unique(menu_nodes(nodemenu.ROOT + nodemenu.AFTER))
    refs = {n.get("ref") for _label, n in out}
    return out + [(f"效果/{ref}", {"type": ng.FILTER, "ref": ref}) for ref in fx.builtin_refs(nodes=True) if ref not in refs]


def path_nodes():
    return unique(menu_nodes(nodemenu.PATH_ROOT))


def pixels(image):
    im = image.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.width(), 4).astype(int).copy()


def hidden(p):
    """A parameter a node keeps but shows no row for (what a drag on the preview wrote: no number to type)."""
    return any(values == ["\0"] for _name, _negate, values in p.show)


class Nodes(unittest.TestCase):
    path = False                          # (a 路徑效果 on a shape, not a node effect on a picture)

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.pic = os.path.join(cls.dir, "in.png").replace("\\", "/")           # (opaque: light a filter adds over nothing is kept by the GPU renderer alone)
        img = QImage(W, H, QImage.Format_RGB32)
        p = QPainter(img)
        g = QLinearGradient(0, 0, W, H)
        g.setColorAt(0, QColor(255, 40, 20))
        g.setColorAt(1, QColor(20, 90, 255))
        p.fillRect(0, 0, W, H, g)
        p.fillRect(W // 3, H // 3, W // 3, H // 3, QColor(240, 240, 240))
        p.end()
        img.save(cls.pic)
        cls.gl = glrender.make(lambda *a: None)
        cls.cpu = render.Renderer(lambda *a: None)
        cls.have_gl = isinstance(cls.gl, glrender.GLRenderer)
        cls.have_fx = cls.cpu.engine() is not None

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def fresh(self):
        """(project, its node effect) on a clip of the picture - or, a 路徑效果, on a rectangle shape."""
        root = project.new(W, H, 30)
        clip = {"id": "pic", "type": "image", "name": "g", "start_us": 0, "duration_us": 4 * US, "source_start_us": 0,
                "media": {"path": self.pic, "width": W, "height": H},
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
        if self.path:
            clip["asset"] = assets.make(assets.get("shape.rect"), "#ff8800", "", W, H)
            clip["asset"].update(w=48, h=28)                 # (even: its edges are on whole pixels)
            clip["media"] = {"path": "/none.svg", "width": 48, "height": 28}
        root["tracks"].append({"id": "vid", "kind": "video", "name": "V", "clips": [clip]})
        root["duration_us"] = 4 * US
        return root, edit.add_effect(root, "pic", fx.PATHFX if self.path else fx.GRAPH)

    def build(self, node):
        """(project, effect, the node's id): the node with what the clip gives in every input that takes it."""
        root, e = self.fresh()
        g = e["graph"]
        nid = edit.add_graph_node(root, "pic", e["id"], copy.deepcopy(node))
        for s in nodetypes.inputs(g, nid):
            if s.kind in (K.IMAGE, K.OUTLINE):
                before = copy.deepcopy(g["links"])
                ng.connect(g, "input", nid, s.name)
                if validate.errors(g, e.get("sources")):
                    g["links"][:] = before
        return root, e, nid

    def show(self, root, e, nid, out):
        """Output `out` of the node to where it shows: the 輸出 when it may go there, else the number of an 曝光 over the clip's picture
        (a 路徑效果: the radius of a 圓角 on the clip's outline). None: neither takes it (what is wrong is said)."""
        g = e["graph"]
        g["links"][:] = [l for l in g["links"] if l["from"] != nid and not (l["to"] == "output")]
        ng.connect(g, nid, "output", "src", out or None)
        if not validate.errors(g, e.get("sources")):
            return None
        ng.disconnect(g, "output", "src")
        helper = {"type": ng.SOURCE, "kind": "vector", "op": "round"} if self.path else {"type": ng.FILTER, "ref": EXPOSURE}
        mid = next((i for i, n in g["nodes"].items() if i != nid and all(n.get(k) == v for k, v in helper.items())), None) \
            or edit.add_graph_node(root, "pic", e["id"], helper)
        ng.connect(g, "input", mid, "v1" if self.path else "src")
        ng.connect(g, mid, "output", "src")
        ng.connect(g, nid, mid, ng.PARAM + ("radius" if self.path else "exposure"), out or None)
        wrong = validate.errors(g, e.get("sources"))
        return "; ".join(str(x) for x in wrong) if wrong else None

    def first_shown(self, root, e, nid):
        """Show the first output that can be shown; False when the node has none."""
        g = e["graph"]
        if not ng.has_output(g["nodes"][nid]):
            return False
        return any(self.show(root, e, nid, s.name) is None for s in nodetypes.outputs(g, nid))

    def draw(self, renderer, root):
        """(pixels, errors, seconds) of the frame as `renderer` draws it."""
        import time
        began = time.perf_counter()
        img = renderer.render(copy.deepcopy(root), FRAME, W, H)
        took = time.perf_counter() - began
        errors = list(renderer.errors)
        del renderer.errors[:]
        return pixels(img), errors, took

    def nodes(self):
        return path_nodes() if self.path else vfx_nodes()

    # -- the checks ------------------------------------------------------------------------------------------------------------
    def check_draws(self):
        for label, node in self.nodes():
            with self.subTest(node=label):
                root, e, nid = self.build(node)
                g = e["graph"]
                if not ng.has_output(g["nodes"][nid]):
                    self.assertEqual(validate.errors(g, e.get("sources")), [])
                    self.assertEqual(self.draw(self.gl, root)[1], [])
                    continue
                for s in nodetypes.outputs(g, nid):
                    if s.kind in (K.FONT, K.CURVE, K.GRADIENT):          # (they go into their own kind of socket alone: the audit links those)
                        continue
                    self.assertIsNone(self.show(root, e, nid, s.name), s)
                    a, errors, took = self.draw(self.gl, root)
                    self.assertEqual(errors, [], s)
                    self.assertLess(took, SLOW_S, s)
                    again, _errors, _took = self.draw(self.gl, root)
                    self.assertEqual(unlike(a, again, 0), 0, f"{s}: drawn again it is another picture")
                    loaded = json.loads(json.dumps(root, ensure_ascii=False))
                    self.assertEqual(unlike(a, self.draw(self.gl, loaded)[0], 0), 0, f"{s}: another picture once saved and loaded")
                    if self.have_fx:
                        b, errors, _took = self.draw(self.cpu, root)
                        self.assertEqual(errors, [], s)
                        self.assertEqual(unlike(a, b, 3, near=1 if self.path else 0), 0, f"{s}: the two renderers differ")

    def check_settings(self):
        for label, node in self.nodes():
            with self.subTest(node=label):
                root, e, nid = self.build(node)
                d = ng.node_def(e["graph"]["nodes"][nid])
                if d is None or not self.first_shown(root, e, nid):
                    continue
                for q in d.params:
                    if hidden(q):
                        continue
                    key = ng.param_key(nid, q.name)
                    had = e["params"].get(key)
                    tries = list(q.items) if q.items else [q.lo, q.hi] if q.type in ("float", "int") else [not q.default] if q.type == "bool" else []
                    for v in tries:
                        e["params"][key] = v
                        _a, errors, took = self.draw(self.gl, root)
                        self.assertEqual(errors, [], f"{q.name} = {v!r}")
                        self.assertLess(took, SLOW_S, f"{q.name} = {v!r}")
                    if had is None:
                        e["params"].pop(key, None)
                    else:
                        e["params"][key] = had

    @staticmethod
    def other_value(q, kind):
        """A value of parameter q that is not its default, as (what the field holds, what the constant node of that kind holds)."""
        if kind == K.BOOL:
            return (not q.default,) * 2
        if kind == K.COLOR:
            return ([0.2, 0.7, 0.4, 1.0],) * 2
        if kind in (K.VEC2, K.VEC3):
            n = 2 if kind == K.VEC2 else 3
            base = [float(x) for x in (list(q.default) if isinstance(q.default, (list, tuple)) else [q.default] * n)][:n]
            v = [min(q.hi, x + 0.125 * (i + 1)) if x + 0.125 * (i + 1) <= q.hi else max(q.lo, x - 0.125) for i, x in enumerate(base)]
            return v, v + [0.0] * (3 - n)
        default = float(q.default)
        if kind == K.INT:
            v = int(default) + 1 if default + 1 <= q.hi else int(default) - 1
            return v, v
        step = min(max((q.hi - q.lo) * 0.2, 0.01), 2.0)
        v = default + step if default + step <= q.hi else default - step
        return v, v

    def check_links(self):
        for label, node in self.nodes():
            with self.subTest(node=label):
                root, e, nid = self.build(node)
                if not self.first_shown(root, e, nid):
                    continue
                for s in nodetypes.inputs(e["graph"], nid):
                    q = s.param
                    if q is None or s.kind not in CONSTANT or hidden(q) or q.items or (q.type in ("float", "int") and q.lo >= q.hi):
                        continue
                    if (node.get("ref"), q.name) in OTHER_UNIT:
                        continue
                    if any(l["to"] == nid and l["socket"] in ng.spellings(e["graph"], nid, s.name) for l in e["graph"]["links"]):
                        continue                         # (the box of an input the picture is already linked into - 混合's A, B: it says nothing then)
                    typed, held = self.other_value(q, s.kind)
                    root, e, nid = self.build(node)
                    self.first_shown(root, e, nid)
                    g = e["graph"]
                    e["params"][ng.param_key(nid, q.name)] = typed
                    a, errors, _took = self.draw(self.gl, root)
                    self.assertEqual(errors, [], s)
                    e["params"].pop(ng.param_key(nid, q.name))
                    const = edit.add_graph_node(root, "pic", e["id"], {"type": ng.FILTER, "ref": CONSTANT[s.kind]})
                    for k, v in ng.constant_params(CONSTANT[s.kind], held).items():
                        e["params"][ng.param_key(const, k)] = v
                    ng.connect(g, const, nid, s.name)
                    self.assertEqual(validate.errors(g, e.get("sources")), [], s)
                    b, errors, _took = self.draw(self.gl, root)
                    self.assertEqual(errors, [], s)
                    self.assertEqual(unlike(a, b, 2), 0, f"{s} = {typed!r}: linked in, it is not what the field gives")


class NodeEffectTests(Nodes):
    def setUp(self):
        if not self.have_gl:
            self.skipTest("no OpenGL")

    def test_every_node_is_drawn_by_both_renderers(self):
        self.check_draws()

    def test_every_choice_and_both_ends_of_every_number(self):
        self.check_settings()

    def test_a_linked_value_is_the_field_s(self):
        self.check_links()


class PathEffectTests(Nodes):
    path = True

    def setUp(self):
        if not self.have_gl:
            self.skipTest("no OpenGL")

    def test_every_node_is_drawn_by_both_renderers(self):
        self.check_draws()

    def test_every_choice_and_both_ends_of_every_number(self):
        self.check_settings()

    def test_a_linked_value_is_the_field_s(self):
        self.check_links()


if __name__ == "__main__":
    unittest.main()
