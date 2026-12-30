"""gles.py: the part of moderngl KiaseCut uses, on OpenGL ES 3 (Android's GPUs speak nothing else).

The shader rewrite is tried everywhere; what needs a context (textures, framebuffers, programs, uniforms)
is skipped on a computer with no OpenGL ES 3.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from kiasecut import gles  # noqa: E402

try:
    gles.create_standalone_context().release()
    HAVE_GLES = True
except Exception:
    HAVE_GLES = False

VERTEX = "#version 330\nin vec2 pos;\nout vec2 uv_;\nvoid main() { uv_ = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }\n"


class ConvertTest(unittest.TestCase):
    def test_version_and_precision(self):
        out = gles.converted("#version 330\nvoid main() {}\n")
        self.assertTrue(out.startswith("#version 300 es\nprecision highp float;"))
        self.assertNotIn("#version 330", out)

    def test_macro_not_defined_yet_is_zero_in_an_if(self):
        out = gles.converted("#version 330\n#if LINEARIZE\nint a;\n#endif\n#define LINEARIZE 1\n#if LINEARIZE\nint b;\n#endif\n")
        self.assertIn("#if 0", out)
        self.assertEqual(out.count("#if LINEARIZE"), 1)

    def test_gradient_eval_reads_the_uniforms_not_array_arguments(self):
        src = ("#version 330\nvec4 gradient_eval(float p[32], vec4 c[32], int n, float x) {\n    return c[n] * p[0];\n}\n"
               "uniform float a_p[32]; uniform vec4 a_c[32];\nvec4 f() { return gradient_eval(a_p, a_c, 2, 0.5); }\n")
        out = gles.converted(src)
        self.assertIn("vec4 gradient_eval_0_(int n, float x) {\n    return a_c[n] * a_p[0];", out)
        self.assertIn("return gradient_eval_0_(2, 0.5);", out)

    def test_integers_in_float_array_constructors_are_floats(self):
        out = gles.converted("#version 330\nconst float A[4] = float[4](0, -755.9907, 4.87202079e-06, 12);\nint k = 3;\n")
        self.assertIn("float[4](0.0, -755.9907, 4.87202079e-06, 12.0)", out)
        self.assertIn("int k = 3;", out)

    def test_token_pasting_macro_is_written_out(self):
        out = gles.converted("#version 330\n#define DIM(F) { if (d == 0) F##_1d(ARGS); else F##_2d(ARGS); }\nvoid f() { DIM(noise) }\n")
        self.assertNotIn("##", out)
        self.assertIn("noise_1d(ARGS)", out)
        self.assertIn("noise_2d(ARGS)", out)

    def test_a_function_taking_an_array_reads_the_uniform_itself(self):
        src = ("#version 330\nuniform float a[128]; uniform float k;\nfloat through(float c[128], float x) {\n    return c[1] * x + vec2(x).c;\n}\n"
               "uniform float b[128];\nconst float[4] t = float[4](0.0, 1.0,\n 2.0, 3.0);\nfloat along(float c[128], float v) { return through(c, v); }\n"
               "float four(float c[4]) {\n    return c[3];\n}\nfloat f() { return along(a, k) + along(b, 0.5) + through(a, 1.0) + four(t); }\n")
        out = gles.converted(src)
        for text in ("float through_a_(float x) {\n    return a[1] * x + vec2(x).c;\n}", "return b[1] * x", "float along_b_(float v) { return through_b_(v); }",
                     "return along_a_(k) + along_b_(0.5) + through_a_(1.0) + four_t_();", "float four_t_() {\n    return t[3];"):
            self.assertIn(text, out)
        self.assertNotIn("(float c[", out)
        self.assertGreater(out.index("float through_b_("), out.index("uniform float b[128]"))
        self.assertGreater(out.index("float four_t_("), out.index("3.0);"))

    def test_an_array_a_name_hides_is_left_alone(self):
        src = ("#version 330\nuniform float a[8];\nfloat g(float c[8], float a) {\n    return c[1] * a;\n}\nfloat f() { return g(a, 1.0); }\n")
        self.assertIn("return g(a, 1.0);", gles.converted(src))

    def test_not_a_330_shader_is_refused(self):
        with self.assertRaises(gles.GLError):
            gles.converted("#version 450\nvoid main() {}\n")


FLAT = "#version 330\nin vec2 uv_;\nout vec4 fragColor;\nuniform vec4 c;\nvoid main() { fragColor = c; }\n"
READS = "#version 330\nin vec2 uv_;\nout vec4 fragColor;\nuniform sampler2D t;\nvoid main() { fragColor = texture(t, uv_); }\n"


@unittest.skipUnless(HAVE_GLES, "no OpenGL ES 3 here")
class StateTest(unittest.TestCase):
    """What is bound is remembered and not bound again: never past the life of the object."""

    def setUp(self):
        self.ctx = gles.create_standalone_context()
        quad = self.ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
        self.flat = self.ctx.program(vertex_shader=VERTEX, fragment_shader=FLAT)
        self.reads = self.ctx.program(vertex_shader=VERTEX, fragment_shader=READS)
        self.vf, self.vr = (self.ctx.vertex_array(p, [(quad, "2f", "pos")]) for p in (self.flat, self.reads))
        self.tex = self.ctx.texture((4, 4), 4)
        self.fbo = self.ctx.framebuffer([self.tex])

    def tearDown(self):
        self.ctx.release()

    def paint(self, colour):
        self.fbo.use()
        self.flat["c"].value = colour
        self.vf.render(gles.TRIANGLE_STRIP)
        return np.frombuffer(self.fbo.read(), np.uint8).reshape(4, 4, 4)

    def test_scissor(self):
        self.fbo.clear(0, 0, 0, 0)
        self.fbo.use()
        self.fbo.scissor = (1, 2, 2, 1)
        got = self.paint((1.0, 0.0, 0.0, 1.0))[..., 0] > 0
        self.assertEqual([tuple(p) for p in np.argwhere(got)], [(2, 1), (2, 2)])
        self.fbo.clear(0, 1.0, 0, 1.0)                       # (a clear is of the whole)
        self.assertTrue((np.frombuffer(self.fbo.read(), np.uint8).reshape(4, 4, 4)[..., 1] == 255).all())
        self.fbo.scissor = None
        self.assertTrue((self.paint((1.0, 0.0, 0.0, 1.0))[..., 0] == 255).all())

    def test_a_new_object_with_a_deleted_ones_number_is_bound(self):
        self.reads["t"].value = 0
        for i in range(6):
            pic = self.ctx.texture((1, 1), 4, bytes([40 * i, 0, 0, 255]))      # (the card gives it the number of the one just let go of)
            pic.use(0)
            self.fbo.use()
            self.vr.render(gles.TRIANGLE_STRIP)
            self.assertEqual(np.frombuffer(self.fbo.read(), np.uint8)[0], 40 * i)
            pic.release() if i % 2 else None
            del pic

    def test_planes_of_bytes(self):
        """A video picture's planes: one and two bytes a pixel, rows of any width."""
        self.reads["t"].value = 0
        for n, data in ((1, bytes(range(9))), (2, bytes(range(18)))):
            tex = self.ctx.texture((3, 3), n)
            tex.filter = (gles.NEAREST, gles.NEAREST)
            tex.write(data)
            fbo = self.ctx.framebuffer([self.ctx.texture((3, 3), 4)])
            fbo.use()
            tex.use(0)
            self.vr.render(gles.TRIANGLE_STRIP)
            got = np.frombuffer(fbo.read(), np.uint8).reshape(-1, 4)
            self.assertEqual(got[:, :n].tobytes(), data)

    def test_the_framebuffer_in_use(self):
        self.fbo.use()
        self.assertIs(self.ctx.fbo, self.fbo)
        other = self.ctx.framebuffer([self.ctx.texture((2, 2), 4)])       # (made, not used: moderngl says the same)
        self.assertIs(self.ctx.fbo, self.fbo)
        other.use()
        self.assertIs(self.ctx.fbo, other)
        other.release()
        self.assertIsNone(self.ctx.fbo)

    def test_discard_then_draw(self):
        self.paint((1.0, 1.0, 1.0, 1.0))
        self.fbo.discard()
        self.assertTrue((self.paint((0.0, 0.0, 1.0, 1.0)) == [0, 0, 255, 255]).all())


@unittest.skipUnless(HAVE_GLES, "no OpenGL ES 3 here")
@unittest.skipUnless(HAVE_GLES, "no OpenGL ES 3")
class InsideAnotherTest(unittest.TestCase):
    def test_the_outer_context_is_current_again(self):
        a, b = gles.create_standalone_context(), gles.create_standalone_context()
        now = a.egl.eglGetCurrentContext
        with a:
            outer = now()
            with b:
                self.assertNotEqual(now(), outer)
            self.assertEqual(now(), outer)
        b.release()
        a.release()


class ContextTest(unittest.TestCase):
    def setUp(self):
        try:
            self.ctx = gles.create_standalone_context()
        except gles.GLError as e:
            if "0x3002" not in str(e):                                # (EGL_BAD_ACCESS: a desktop OpenGL context another test file made
                raise                                                 #  is still bound in this process - run this file by itself then)
            self.skipTest(str(e))
        self.addCleanup(self.ctx.release)

    def draw(self, fragment, size=(8, 4), dtype="f1", **uniforms):
        ctx = self.ctx
        prog = ctx.program(vertex_shader=VERTEX, fragment_shader="#version 330\nin vec2 uv_;\nout vec4 fragColor;\n" + fragment)
        for k, v in uniforms.items():
            prog[k].value = v
        quad = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
        tex = ctx.texture(size, 4, dtype=dtype)
        fbo = ctx.framebuffer(color_attachments=[tex])
        fbo.use()
        ctx.vertex_array(prog, [(quad, "2f", "pos")]).render(gles.TRIANGLE_STRIP)
        return np.frombuffer(fbo.read(components=4, dtype=dtype), {"f1": np.uint8, "f2": np.float16, "f4": np.float32}[dtype]
                             ).reshape(size[1], size[0], 4)

    def test_uniforms_of_every_kind(self):
        px = self.draw("uniform float a; uniform int n; uniform bool on; uniform vec3 v; uniform mat3 m;\n"
                       "void main() { vec3 t = m * vec3(1.0, 0.0, 0.0);"
                       " fragColor = vec4(a, float(n) / 255.0, on ? 1.0 : 0.0, t.y + v.z); }",
                       a=0.5, n=255, on=True, v=(0.0, 0.0, 0.25), m=(0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0))
        self.assertEqual(px[0, 0].tolist(), [128, 255, 255, 191])

    def test_3d_texture_is_read_smoothed_in_both_float_sizes(self):
        """A .cube table (fx.Engine.lut_texture): 2 x 2 x 2 RGB floats, read half way between its corners - as 32-bit floats and
        as the 16-bit ones a card without OES_texture_float_linear gets."""
        table = np.zeros((2, 2, 2, 3), "f4")                         # [z, y, x]: red grows along x, green along y, blue along z
        table[:, :, 1, 0] = table[:, 1, :, 1] = table[1, :, :, 2] = 1.0
        for smooth in (self.ctx.float_linear, False):
            self.ctx.float_linear = smooth
            lut = self.ctx.texture3d((2, 2, 2), 3, table.tobytes(), dtype="f4")
            lut.filter = (gles.LINEAR, gles.LINEAR)
            lut.repeat_x = lut.repeat_y = lut.repeat_z = False
            lut.use(5)
            px = self.draw("uniform sampler3D lut;\nvoid main() { fragColor = vec4(texture(lut, vec3(0.5, 0.25, 0.75)).rgb, 1.0); }",
                           lut=5)
            self.assertEqual(px[0, 0].tolist(), [128, 0, 255, 255])
            lut.release()

    def test_array_uniform_written_from_bytes(self):
        px = self.draw("uniform float c[3];\nvoid main() { fragColor = vec4(c[0], c[1], c[2], 1.0); }")
        self.assertEqual(px.shape, (4, 8, 4))
        prog = self.ctx.program(vertex_shader=VERTEX, fragment_shader="#version 330\nin vec2 uv_;\nout vec4 fragColor;\n"
                                "uniform float c[3];\nvoid main() { fragColor = vec4(c[0], c[1], c[2], 1.0); }")
        self.assertIn("c", prog)
        prog["c"].write(np.array([0.0, 0.5, 1.0], "f4").tobytes())

    def test_float_targets_keep_what_8_bit_cannot(self):
        px = self.draw("void main() { fragColor = vec4(2.5, -1.0, 0.25, 1.0); }", dtype="f4")
        self.assertEqual(px[0, 0].tolist(), [2.5, -1.0, 0.25, 1.0])
        px = self.draw("void main() { fragColor = vec4(2.5, -1.0, 0.25, 1.0); }", dtype="f2")
        self.assertEqual(px[0, 0].tolist(), [2.5, -1.0, 0.25, 1.0])

    def test_read_into_a_picture_and_the_info_glrender_reads(self):
        from PySide6.QtGui import QImage
        data = bytes(range(0, 32))                                   # 4 x 2 pixels
        img = QImage(4, 2, QImage.Format_RGBA8888)
        self.ctx.texture((4, 2), 4, data).framebuffer().read_into(img.bits(), components=4)
        self.assertEqual(bytes(img.constBits()), data)
        wide = self.ctx.texture((4, 2), 4, dtype="f4")               # (a float target: through read(), then copied)
        wide.write((np.frombuffer(data, np.uint8) / 255.0).astype("f4").tobytes())
        img.fill(0)
        wide.framebuffer().read_into(img.bits(), components=4)
        self.assertEqual(bytes(img.constBits()), data)
        self.assertGreaterEqual(int(self.ctx.info["GL_MAX_TEXTURE_SIZE"]), 2048)
        self.assertEqual(self.ctx.info["GL_RENDERER"], self.ctx.info["renderer"])

    def test_texture_write_read_swizzle_and_copy(self):
        ctx = self.ctx
        data = bytes(range(0, 32))                                   # 4 x 2 pixels, with zero bytes in it
        tex = ctx.texture((4, 2), 4, data)
        self.assertEqual(tex.read(), data)
        tex.write(bytes(reversed(data)))
        self.assertEqual(tex.read(), bytes(reversed(data)))
        other = ctx.texture((4, 2), 4)
        ctx.copy_framebuffer(other, tex.framebuffer())
        self.assertEqual(other.read(), bytes(reversed(data)))
        tex.swizzle = "BGRA"
        self.assertEqual(tex.swizzle, "BGRA")

    def test_mip_level_read(self):
        tex = self.ctx.texture((8, 8), 4, bytes([100, 150, 200, 255]) * 64)
        tex.build_mipmaps(0, 2)
        small = np.frombuffer(tex.read(level=2), np.uint8).reshape(2, 2, 4)
        self.assertLessEqual(int(np.abs(small.astype(int) - [100, 150, 200, 255]).max()), 1)

    def test_blend_and_viewport(self):
        ctx = self.ctx
        prog = ctx.program(vertex_shader=VERTEX, fragment_shader="#version 330\nin vec2 uv_;\nout vec4 fragColor;\n"
                           "void main() { fragColor = vec4(0.5, 0.0, 0.0, 0.5); }")
        quad = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
        vao = ctx.vertex_array(prog, [(quad, "2f", "pos")])
        tex = ctx.texture((4, 4), 4)
        fbo = ctx.framebuffer(color_attachments=[tex])
        fbo.clear(0.0, 0.0, 1.0, 1.0)
        fbo.use()
        ctx.viewport = (0, 0, 2, 4)                                  # the left half only
        ctx.enable(gles.BLEND)
        ctx.blend_func = (gles.ONE, gles.ONE_MINUS_SRC_ALPHA)
        vao.render(gles.TRIANGLE_STRIP)
        ctx.disable(gles.BLEND)
        px = np.frombuffer(fbo.read(components=4), np.uint8).reshape(4, 4, 4)
        self.assertLessEqual(int(np.abs(px[0, 0].astype(int) - [128, 0, 128, 255]).max()), 1)
        self.assertEqual(px[0, 3].tolist(), [0, 0, 255, 255])

    def test_compile_error_names_the_shader(self):
        with self.assertRaises(gles.GLError) as cm:
            self.ctx.program(vertex_shader=VERTEX, fragment_shader="#version 330\nvoid main() { nonsense; }\n")
        self.assertIn("fragment shader", str(cm.exception))

    def test_context_made_current_for_a_block(self):
        a, b = self.ctx, gles.create_standalone_context()
        self.addCleanup(b.release)
        with a:
            tex = a.texture((2, 2), 4, bytes(16))
            with b:
                b.texture((2, 2), 4, bytes(16))
            self.assertEqual(tex.read(), bytes(16))                  # (a is current again)


if __name__ == "__main__":
    unittest.main()
