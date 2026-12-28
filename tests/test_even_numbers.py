"""A number that is the same everywhere (an LFO, a constant, 數學 / 浮點曲線 of them) is drawn as one pixel, not as a picture of the full
size (nodegraph.single_pixels) - and every picture is the one it was, bit for bit."""
import contextlib
import glob
import math
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiasecut import fuse, fx, lfo, nodegraph as ng  # noqa: E402

P = ng.PARAM


def build(nodes, links, **params):
    """nodes {name: filter name, "lfo", "reroute" or a filter file's path}, links [(from, to, socket[, output])]; "input" and "output" are the graph's own."""
    g = ng.new_graph()
    ids = {k: next(i for i, n in g["nodes"].items() if n["type"] == t) for k, t in (("input", ng.INPUT), ("output", ng.OUTPUT))}
    for name, ref in nodes.items():
        node = {"type": ng.LFO, "lfo": lfo.make()} if ref == "lfo" else {"type": ng.REROUTE} if ref == "reroute" else \
            {"type": ng.FILTER, "ref": ref if ref.endswith(".glsl") else "builtin:" + ref}
        ids[name] = ng.add_node(g, node, base=name)
    for f, t, sock, *out in links:
        ng.connect(g, ids[f], ids[t], sock, out[0] if out else None)
    values = ng.default_params(g)
    for key, v in params.items():
        name, p = key.split("__")
        values[ids[name] + "." + p] = v
    return g, values, ids


def written(case, code):
    """The path of a filter file of the test's own."""
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    case.addCleanup(tmp.cleanup)
    path = os.path.join(tmp.name, "own.glsl")
    with open(path, "w", encoding="utf-8") as f:
        f.write("// @filter own\n" + code)
    return path


BROKEN = "vec4 effect(vec2 uv) { return src(uv) * no_such_name; }"          # (reads its picture at the pixel: the node before it may be one pixel)


def before_a_broken_one(case):
    """(what is between, graph, values): a number -> nothing / a 繞線 / a node turned off / both -> a filter whose shader does not compile -> output."""
    path = written(case, BROKEN)
    for between in ((), ("reroute",), ("off",), ("off", "reroute")):
        chain = ["m", *between, "bad", "output"]
        g, values, ids = build({"c": "nodes/value", "m": "nodes/math", "reroute": "reroute", "off": "nodes/math", "bad": path},
                               [("c", "m", "src")] + [(a, b, "src") for a, b in zip(chain, chain[1:])], m__op="相乘", m__value=1.0)
        g["nodes"][ids["off"]]["mute"] = True
        yield between, g, values, ids


def heard(t):
    """What the LFOs give at t (the renderer works them out: render.Renderer.hearing)."""
    return lambda nid: 0.6 + 0.3 * math.sin(t / 1e5 + len(nid))


def scene(**more):
    """An LFO -> 數學 -> the place of two 變換; another -> 浮點曲線 -> the 透明度 of two 設定透明度 (each number is read twice: it is no part of a
    fused group of theirs)."""
    return build({"l": "lfo", "l2": "lfo", "m": "nodes/math", "m2": "nodes/math", "c": "nodes/float_curve", "t": "nodes/transform", "t2": "nodes/transform",
                  "a": "nodes/set_alpha", "a2": "nodes/set_alpha"},
                 [("l", "m", "src"), ("m", "m2", "src"), ("l2", "c", "src"), ("input", "t", "src"), ("m", "t", P + "pos_x"), ("m2", "t", P + "pos_y"),
                  ("t", "a", "src"), ("c", "a", "alpha_img"), ("a", "t2", "src"), ("m", "t2", P + "pos_y"), ("m2", "t2", P + "pos_x"),
                  ("t2", "a2", "src"), ("c", "a2", "alpha_img"), ("a2", "output", "src")],
                 **{"m__op": "相乘", "m__value": 13.7, "m2__op": "相減", "m2__value": 3.3, **more})


class EvenNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.eng = fx.Engine()
        except fx.FilterError as exc:
            raise unittest.SkipTest(str(exc))
        cls.drawn = []
        real = cls.eng.run_outputs

        def counted(d, values, src, w, h, outs, *a, **k):
            cls.drawn += [(d.ref, dest[0].size) for _k, dest in outs]
            return real(d, values, src, w, h, outs, *a, **k)
        cls.eng.run_outputs = counted

    def draw(self, g, values, w=64, h=36, once=True, fused=True, overscan=None, pool=None, fails=False, **kw):
        """(the bytes of the output's picture, its kind of number, its size); what was drawn is in self.drawn."""
        pool, errors = pool or ng.Pool(self.eng), []
        kw.setdefault("heard", heard(kw.get("t", 0)))
        was, fuse.enabled, fuse.numbers_once = (fuse.enabled, fuse.numbers_once), fused, once
        del self.drawn[:]
        try:
            with self.eng.ctx:
                rgba = (np.random.default_rng(2).random((h, w, 4)) * 255).astype(np.uint8)
                rgba[..., :3] = np.minimum(rgba[..., :3], rgba[..., 3:])
                src = self.eng.ctx.texture((w, h), 4, rgba.tobytes())
                src.repeat_x = src.repeat_y = False
                tex, owner = ng.evaluate(self.eng, g, values, src, w, h, pool.alloc, pool.free, errors=errors, overscan=overscan, **kw)
                got = tex.read(), tex.dtype, tex.size
                if owner is not None:
                    pool.free(owner)
                src.release()
        finally:
            fuse.enabled, fuse.numbers_once = was
        self.assertEqual(bool(errors), fails, errors)
        return got

    def same(self, g, values, **kw):
        """The output is the same bytes with the numbers drawn as whole pictures; returns the sizes drawn when they are not."""
        old = self.draw(g, values, once=False, **kw)
        self.assertNotIn((1, 1), [size for _r, size in self.drawn])
        new = self.draw(g, values, **kw)
        self.assertTrue(any(old[0]), "nothing in the picture")
        self.assertEqual(new[1:], old[1:])
        self.assertTrue(new[0] == old[0], "another picture")
        return [size for _r, size in self.drawn]

    def test_numbers_take_no_pass_of_the_full_size(self):
        g, values, _ = scene()
        for overscan, whole in ((None, (64, 36)), ("auto", (128, 72))):
            for fused in (True, False):
                with self.subTest(overscan=overscan, fused=fused):
                    self.draw(g, values, overscan=overscan, fused=fused)
                    full = [r for r, size in self.drawn if size == whole and not r.startswith("builtin:_")]
                    self.assertEqual(sorted(full), ["builtin:nodes/set_alpha"] * 2 + ["builtin:nodes/transform"] * 2)

    def test_the_picture_is_the_same(self):
        g, values, _ = scene()
        for size in ((64, 36), (101, 57), (320, 180)):
            for overscan in (None, "auto", 25):
                for fused in (True, False):
                    for t in (0, 130_000, 710_000):
                        with self.subTest(size=size, overscan=overscan, fused=fused, t=t):
                            self.assertIn((1, 1), self.same(g, values, w=size[0], h=size[1], overscan=overscan, fused=fused, t=t))

    def test_numbers_past_0_and_1_and_no_numbers_at_all(self):
        """(596.9 and -286.2 are of a real scene; 1 / 0, a root of -1 as the nodes give them; e^100 does not fit; 1e-42 is no normal float)"""
        for v in (596.9, -286.2, 0.0, -0.0, 1 / 3, 70000.0, -1e6, 1e-42, 100.0):
            for op in ("相乘", "相除", "指數", "正弦", "次方", "對數", "平方根"):
                g, values, _ = build({"c": "nodes/value", "m": "nodes/math", "x": "nodes/mix", "y": "nodes/mix"},
                                     [("c", "m", "src"), ("input", "x", "src"), ("m", "x", "b"), ("m", "x", P + "fac"), ("x", "y", "src"), ("m", "y", "b"),
                                      ("y", "output", "src")], c__value=v, m__op=op, m__value=1.0009, y__fac=0.3)
                with self.subTest(v=v, op=op):
                    self.assertIn((1, 1), self.same(g, values, w=16, h=9))

    def test_what_differs_from_place_to_place_stays_a_picture(self):
        """Coordinates, a noise, the clip's picture, and whatever is made of them."""
        for ref, out in (("nodes/coordinate", "uniform"), ("nodes/tex_noise", None), ("nodes/tex_white_noise", None), ("blur", None)):
            links = [("n", "m", "src", out) if out else ("n", "m", "src"), ("input", "x", "src"), ("m", "x", "b"), ("m", "x", P + "fac"), ("x", "output", "src")]
            if ref == "blur":
                links.append(("input", "n", "src"))
            g, values, _ = build({"n": ref, "m": "nodes/math", "x": "nodes/mix"}, links)
            with self.subTest(ref=ref):
                self.assertNotIn((1, 1), self.same(g, values))

    def test_a_number_read_at_the_pixel_beside_a_picture_read_elsewhere(self):
        """旋轉 turns its picture (read anywhere) by its angle (read at the pixel)."""
        g, values, ids = build({"l": "lfo", "m": "nodes/math", "r": "nodes/rotate", "r2": "nodes/rotate"},
                               [("l", "m", "src"), ("input", "r", "src"), ("m", "r", "angle"), ("r", "r2", "src"), ("m", "r2", "angle"), ("r2", "output", "src")], m__value=0.2)
        for overscan in (None, "auto"):
            self.assertIn((1, 1), self.same(g, values, w=101, h=57, overscan=overscan))
        self.assertFalse(fuse.input_at_pixel(fx.parse("// @filter x\n// @input a \"a\"\nvec4 effect(vec2 uv) { return input_a(uv * 0.5); }", "test:y"), "a"))

    def test_a_number_a_picture_drives_is_not_the_same_in_the_margin(self):
        """A parameter read off a picture is the node's own number round the frame (fx.SAMPLED_NUMBER): with 延伸範圍 what comes of it is not one number."""
        g, values, _ = build({"c": "nodes/value", "m": "nodes/math", "c2": "nodes/float_curve", "t": "nodes/transform", "x": "nodes/mix"},
                             [("c", "m", "src"), ("m", "c2", "src"), ("m", "c2", P + "fac"), ("input", "x", "src"), ("c2", "x", "b"), ("c2", "x", P + "fac"),
                              ("x", "t", "src"), ("t", "output", "src")], c__value=0.3, t__pos_x=25.0, t__angle=20.0, c2__fac=0.1)
        self.assertEqual(self.same(g, values).count((1, 1)), 2)
        self.assertEqual(self.same(g, values, overscan="auto").count((1, 1)), 1)

    def test_a_node_that_reads_beside_its_pixel_gets_the_whole_picture(self):
        """(變換 as a picture filter asks how big its picture is; the result of the graph has the size asked for)"""
        for ref in ("nodes/transform", "blur", "nodes/tex_noise"):
            g, values, _ = build({"c": "nodes/value", "m": "nodes/math", "n": ref}, [("c", "m", "src"), ("m", "n", "src" if ref != "nodes/tex_noise" else P + "tex_scale"),
                                                                                  ("n", "output", "src")], c__value=0.4)
            with self.subTest(ref=ref):
                self.same(g, values)
        g, values, ids = build({"c": "nodes/value", "m": "nodes/math"}, [("c", "m", "src"), ("m", "output", "src")], c__value=0.4)
        for fused in (True, False):
            self.same(g, values, fused=fused)
        g["nodes"][ids["m"]]["mute"] = True                       # (a node turned off hands its picture on)
        self.assertNotIn((1, 1), self.same(g, values))
        self.assertEqual(self.draw(g, values)[2], (64, 36))

    def test_a_filter_that_asks_how_big_its_picture_is_gets_the_whole_one(self):
        for code in ("vec4 effect(vec2 uv) { return vec4(src_px * 100.0, src(uv).r, 1.0); }",
                     "// @input a \"a\"\nvec4 effect(vec2 uv) { return vec4(vec2(textureSize(inp_a_, 0)) / 1000.0, input_a(uv).r, 1.0); }"):
            path = written(self, code)
            self.assertEqual(fx.get(path).error or "", "")
            g, values, _ = build({"c": "nodes/value", "m": "nodes/math", "n": path},
                                 [("c", "m", "src"), ("m", "n", "a" if "@input" in code else "src"), ("n", "output", "src")], c__value=0.4)
            for overscan in (None, "auto", 25):
                with self.subTest(code=code, overscan=overscan):
                    self.same(g, values, overscan=overscan)

    def test_a_broken_filter_hands_on_a_number_as_a_whole_picture(self):
        """What a filter that does not compile was given goes on: as big as it was, the same kind of floats, the same bytes."""
        for between, g, values, ids in before_a_broken_one(self):
            for v in (0.4, 596.9, -286.2, 1 / 3, 70000.0, 1e-42, float("inf"), float("-inf"), float("nan")):
                values[ids["c"] + ".value"] = v
                for overscan in (None, "auto", 25):
                    with self.subTest(between=between, v=v, overscan=overscan):
                        self.assertIn((1, 1), self.same(g, values, overscan=overscan, fails=True))

    def test_the_viewer_and_the_thumbnails_show_what_they_showed(self):
        g, values, ids = scene()
        v = ng.add_node(g, {"type": ng.VIEWER})
        for name in ("m", "c", "t", "a2"):
            ng.connect(g, ids[name], v, "src")
            for overscan in (None, "auto"):
                with self.subTest(viewed=name, overscan=overscan):
                    self.same(g, values, viewer=True, overscan=overscan)
        seen = []
        for once in (False, True):
            store = {}
            self.draw(g, values, w=320, h=180, once=once, tap=ng.thumb_tap(store))
            seen.append(store)
        self.assertEqual(*seen)
        self.assertIn(ids["m"], seen[0])

    def test_a_kept_pixel_is_not_taken_for_a_picture(self):
        """The cache's picture of a number was drawn as one pixel; now it is the result (the viewer goes there), then a pixel again."""
        g, values, ids = scene()
        v = ng.add_node(g, {"type": ng.VIEWER})
        pool, cache = ng.Pool(self.eng), ng.Cache()
        views = [None, "m", None, "c", "m2", None]
        with contextlib.ExitStack() as after:
            after.callback(pool.close)
            for i, name in enumerate(views * 2):
                if name:
                    ng.connect(g, ids[name], v, "src")
                values[ids["a"] + ".type"] = ("套用遮罩", "取代透明度")[i % 2]          # (something changes: what feeds it is kept)
                kw = {"viewer": bool(name), "input_stamp": "clip"}
                want = self.draw(g, values, once=False, **kw)
                self.assertTrue(self.draw(g, values, pool=pool, cache=cache, scope="e", **kw) == want, f"{i}: {name}")

    def test_every_filter_said_to_be_even_is(self):
        """fuse.even(d): with one colour in, drawn as a whole picture it is one colour, and as a pixel the same one."""
        one = {}
        for path in sorted(glob.glob(os.path.join(fx.PKG, "**", "*.glsl"), recursive=True)):
            ref = "builtin:" + os.path.relpath(path, fx.PKG)[:-5].replace(os.sep, "/")
            if "_template" in ref or ref == "builtin:nodes/curve":     # (a curve constant is a setting for a curve, not a number; Mesa refuses to draw it - "invalid uniform size" - with or without this)
                continue
            d = fx.get(ref)
            if not d.error and not fx.is_cpu_only(ref) and fuse.even(d):
                one[ref] = d
        self.assertLessEqual({"builtin:nodes/" + n for n in ("value", "math", "float_curve", "mix", "map_range", "clamp", "vector_math", "vector", "time")}, set(one))
        self.assertFalse([r for r in one if "/tex_" in r or r.endswith("/coordinate")])
        with self.eng.ctx:
            pool = ng.Pool(self.eng)
            colour = pool.alloc(1, 1, "f4")
            colour.tex.write(np.array([0.3, 0.7, -0.2, 1.0], "f4").tobytes())
            for ref, d in one.items():
                values = {p.name: fx.uniform_value(p, p.default, 0) for p in d.params}
                for k in range(max(1, len(d.outputs))):
                    with self.subTest(ref=ref, output=k):
                        got = []
                        for size in ((33, 19), (1, 1)):
                            it = pool.alloc(*size, "f4")
                            self.eng.run_outputs(d, values, colour.tex, 33, 19, [(k, (it.tex, it.fbo))], time=0.4, frame=12, inputs={n: colour.tex for n, _l in d.inputs})
                            data = it.tex.read()
                            got.append({data[i:i + 16] for i in range(0, len(data), 16)})
                            pool.free(it)
                        self.assertEqual(len(got[0]), 1)
                        self.assertEqual(*got)
            pool.close()

    def test_what_a_filter_s_code_says(self):
        def of(code):
            return fuse.even(fx.parse("// @filter x\n// @param k float 1 0 1 \"k\"\n" + code, "test:x"))
        self.assertTrue(of("vec4 effect(vec2 uv) { return src(uv) * k; }"))
        self.assertTrue(of("float b(vec2 p) { return src(p).r; }\nvec4 effect(vec2 uv) { return vec4(b(uv)); }"))
        self.assertTrue(of("vec4 effect(vec2 uv) { return vec4(sin(time), progress, k, resolution.x); }"))
        for code in ("vec4 effect(vec2 uv) { return vec4(uv, 0.0, 1.0); }", "vec4 effect(vec2 uv) { return src(uv + 0.1); }",
                     "float b(vec2 p) { return p.x; }\nvec4 effect(vec2 uv) { return vec4(b(uv)); }",
                     "vec4 effect(vec2 uv) { return vec4(gl_FragCoord.x); }", "vec4 effect(vec2 uv) { return vec4(uv_.x); }",
                     "#define HERE uv\nvec4 effect(vec2 uv) { return vec4(HERE.x); }", "vec4 effect(vec2 uv) { return vec4(rand(uv)); }",
                     "vec4 effect(vec2 uv) { return vec4(frame_px_().x); }", "vec4 effect(vec2 uv) { return vec4(ov_margin_px(), 0, 1); }",
                     "// @passes 2\nvec4 effect(vec2 uv) { return vec4(k); }"):
            with self.subTest(code=code):
                self.assertFalse(of(code))


if __name__ == "__main__":
    unittest.main()
