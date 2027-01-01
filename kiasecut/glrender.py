"""GPU compositor: the live renderer's pictures (render.py), put together with OpenGL.

render.Renderer paints every layer with QPainter on the CPU and copies whole frames between
Qt, numpy and the filter engine. This one keeps the frame on the graphics card: pictures,
texts and video frames become textures; each clip is one quad drawn with its transform, and
its opacity, anti-aliased edges, mask (feather included) and blend mode are worked out per
pixel in a shader; compounds and static clips are drawn into layers; filters (fx.py) run on
those layers without leaving the card. Only the finished frame is read back.

The rules are render.py's (same clip order, sizes, transforms, mask geometry - masks.alpha -
and text / picture / video choices); tests/test_glrender.py compares the two frame by frame.
make() gives a GLRenderer, or the CPU Renderer when OpenGL 3.3 is not available.

Coordinates: device pixels with y down everywhere; textures hold their first row (the top)
at v = 0 and frame buffers are read back first row first, so nothing is ever flipped.
"""
import json
import math
import os
import struct
import sys

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QTransform

from . import assets, camera, components, curves, fx, fxreach, ghosts, gpusync, lights, livepicture, mesh, mesh3d, models, nodegraph, project, propexpr, rack, render, shadows, sharedgl, soundmeter, sysmem, textlayout, textvars, transitions, upright, videoreader
from .i18n import tr
from .render import TEXT_FIELDS, US, quantize

BLEND_INDEX = {"normal": 0, "multiply": 1, "screen": 2, "overlay": 3, "darken": 4, "lighten": 5,
               "color_dodge": 6, "color_burn": 7, "hard_light": 8, "soft_light": 9, "difference": 10,
               "exclusion": 11, "add": 12}
MASK_INDEX = {"line": 1, "mirror": 2, "circle": 3, "rectangle": 4, "compound": 5, "image": 5, "video": 5, "track": 5, "path": 5}
_QUAD = struct.Struct("8f")
MAX_LAYER = 8192
TEX_CACHE = 160
FLUSH_EVERY = int(os.environ.get("KIASECUT_FLUSH", "4"))
AHEAD = os.environ.get("KIASECUT_AHEAD", "1") != "0"       # (render.Renderer.look_ahead; 0: every picture is decoded in the frame that first draws it)
TINT = os.environ.get("KIASECUT_TINT", "1") != "0"         # (render.Renderer.tint_of; 0: a shape whose colours have keyframes is drawn anew for every frame)
INK = os.environ.get("KIASECUT_INK", "1") != "0"           # (see GL.draw's ink; 0: a group's layer is always drawn down whole)
NO_INK = (0, 0, 0, 0)                                      # a layer nothing has been drawn on (Layer.ink)
FLAT = os.environ.get("KIASECUT_FLAT", "1") != "0"         # (see GLRenderer.flat_content: the preview's; 0: every compound and group on a layer of its own)


def aligned(m):
    """Whether transform m puts whole px on whole px: no turn, no scaling, moved by whole px."""
    return abs(m.m11() - 1) < 1e-6 and abs(m.m22() - 1) < 1e-6 and abs(m.m12()) < 1e-9 and abs(m.m21()) < 1e-9 \
        and abs(m.dx() - round(m.dx())) < 1e-4 and abs(m.dy() - round(m.dy())) < 1e-4
FREE_LAYER_BYTES = sysmem.scaled(384 << 20, 64 << 20)         # (the layers waiting to be drawn on again, between frames)
FREE_LAYER_MOST = sysmem.scaled(1536 << 20, 192 << 20)       # (... while a frame is drawn, and the sizes the last frame drew in: a frame that needs more
                                                             #  than FREE_LAYER_BYTES at once made its layers anew every frame, ~25 ms each on an Intel card)
GRAPH_CACHE_BYTES = sysmem.scaled(384 << 20, 128 << 20)        # (the pictures of node effects' costly nodes kept between frames: nodegraph.Cache)
FRAME_MATTE_BYTES = sysmem.scaled(256 << 20, 48 << 20)       # (the mask pictures kept while a frame is drawn: GLRenderer._gl_matte)
TEX_CACHE_BYTES = sysmem.scaled(768 << 20, 96 << 20)          # (of the card's memory: animated texts are a new picture every frame)
TEX_MOST_BYTES = sysmem.scaled(3 << 30, 512 << 20)           # (... no picture file is kept there past this, even for the frame that draws it: GLRenderer.file_texture)
FINISH_BYTES = 256 << 20         # (... and of those not kept, the card is waited for after this much: what it was told to let go of is really gone then)
_budgets_fitted = False


def fit_budgets(info):
    """On a card with no memory of its own (sysmem.shared_gpu: an Intel chip in the processor...) every texture and layer is the
    system's memory, on top of the pictures they were made from: the caches sized for a card of its own are made smaller (between
    those and a tablet's). Done once, at the first context."""
    global _budgets_fitted, FREE_LAYER_BYTES, FREE_LAYER_MOST, GRAPH_CACHE_BYTES, TEX_CACHE_BYTES, FRAME_MATTE_BYTES, TEX_MOST_BYTES
    if _budgets_fitted:
        return
    _budgets_fitted = True
    if not sysmem.shared_gpu(info):
        return
    FREE_LAYER_BYTES, FREE_LAYER_MOST = 128 << 20, 512 << 20
    GRAPH_CACHE_BYTES, TEX_CACHE_BYTES = 192 << 20, 256 << 20
    FRAME_MATTE_BYTES = 128 << 20
    memory = sysmem.available()
    TEX_MOST_BYTES = min(TEX_MOST_BYTES, max(512 << 20, memory[1] // 5 if memory else 0))      # (a fifth of all there is)
    render.IMAGE_CACHE_BYTES, render.TEXT_CACHE_BYTES = 384 << 20, 96 << 20
    render.AHEAD_BYTES = 256 << 20       # (96 MB: the pictures a part of the project opens with did not fit, and the rest were decoded in the frame that drew them - 0.9 s)
    fx.TARGET_SIZES, fx.LEVEL_TARGETS, fx.LEVEL_BYTES = 5, 64, 256 << 20
    pics = sys.modules.get(__package__ + ".ui.layerpictures")       # (the window's layer list; not there in an export)
    if pics is not None:
        pics.CACHE_BYTES = 256 << 20


VERTEX = """#version 330
uniform vec2 size;
in vec2 pos;                                  // device px
void main() { gl_Position = vec4(pos / size * 2.0 - 1.0, 0.0, 1.0); }
"""

MASK_GLSL = """
uniform int mkind;           // 0: no mask; 1 line, 2 mirror, 3 circle, 4 rectangle (masks.alpha),
                             // 5 a compound's picture (mtex) over the w x h frame
uniform int minvert;
uniform mat3 dev_mask;       // device px -> mask space (origin at its centre, y up)
uniform vec2 mwh;            // mask width / height in clip units
uniform float msoft;         // feather half-width in clip units (at least half a device pixel)
uniform sampler2D mtex;      // kind 5: the compound's picture (premultiplied)
uniform int mluma;           // kind 5: its brightness lets the clip through, not its alpha
float mask_at(vec2 p) {
    if (mkind == 0) return 1.0;
    vec2 m = (dev_mask * vec3(p, 1.0)).xy;
    if (mkind == 5) {
        vec2 uv = vec2(m.x / mwh.x + 0.5, 0.5 - m.y / mwh.y);
        float c = 0.0;
        if (uv.x >= 0.0 && uv.x < 1.0 && uv.y >= 0.0 && uv.y < 1.0) {
            vec4 s = texture(mtex, uv);
            c = mluma == 1 ? dot(s.rgb, vec3(0.2126, 0.7152, 0.0722)) : s.a;
        }
        return minvert == 1 ? 1.0 - c : c;
    }
    float d;
    if (mkind == 1) d = m.y;
    else if (mkind == 2) d = mwh.y / 2.0 - abs(m.y);
    else if (mkind == 3) {
        vec2 r = max(mwh / 2.0, vec2(1e-6));
        d = (1.0 - length(m / r)) * min(r.x, r.y);
    } else d = min(mwh.x / 2.0 - abs(m.x), mwh.y / 2.0 - abs(m.y));
    vec2 fw = fwidth(m);
    float soft = max(msoft, 0.5 * max(fw.x, fw.y));
    float a = clamp(d / (2.0 * soft) + 0.5, 0.0, 1.0);
    return minvert == 1 ? 1.0 - a : a;
}
"""

COMPOSITE = """#version 330
uniform vec2 size;
uniform sampler2D tex;
uniform mat3 dev_uv;         // device px -> texture uv
uniform int straight;        // the texture holds straight (not premultiplied) alpha
uniform int tint;            // the texture holds a shape's coverage: its fill's in red, its outline's in green, both at once in blue
uniform vec4 tint_fill;      // ... drawn in these colours (premultiplied), the outline over the fill
uniform vec4 tint_line;
uniform int edge;            // soften the picture's own border (a quad, not a whole layer)
uniform float opacity;
uniform int blend;           // 0 normal (GL blending does it), else BLEND_INDEX
uniform sampler2D backdrop;  // what was there, for the other blend modes
uniform int cround;          // 圓角: cut the picture's corners round
uniform int plane;           // 攝影機: dev_uv is a homography (a layer standing in space); nothing behind the camera
uniform mat3 dev_clip;       // device px -> clip space (origin at the frame's centre, y down)
uniform vec2 chalf;          // half the frame's size in clip units
uniform vec4 crad;           // radii: top left, top right, bottom right, bottom left
%(mask)s
out vec4 frag;

float corner_at(vec2 p) {
    if (cround == 0) return 1.0;
    vec2 q = (dev_clip * vec3(p, 1.0)).xy;
    float r = q.x < 0.0 ? (q.y < 0.0 ? crad.x : crad.w) : (q.y < 0.0 ? crad.y : crad.z);
    vec2 d = abs(q) - chalf + r;
    float dist = length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - r;
    vec2 fw = fwidth(q);
    return clamp(0.5 - dist / max(max(fw.x, fw.y), 1e-6), 0.0, 1.0);
}

float soft_light_d(float cb) {
    return cb <= 0.25 ? ((16.0 * cb - 12.0) * cb + 4.0) * cb : sqrt(cb);
}
float mix1(int mode, float cs, float cb) {
    if (mode == 1) return cs * cb;
    if (mode == 2) return cs + cb - cs * cb;
    if (mode == 3) return cb <= 0.5 ? 2.0 * cs * cb : 1.0 - 2.0 * (1.0 - cs) * (1.0 - cb);
    if (mode == 4) return min(cs, cb);
    if (mode == 5) return max(cs, cb);
    if (mode == 6) return cb <= 0.0 ? 0.0 : (cs >= 1.0 ? 1.0 : min(1.0, cb / (1.0 - cs)));
    if (mode == 7) return cb >= 1.0 ? 1.0 : (cs <= 0.0 ? 0.0 : 1.0 - min(1.0, (1.0 - cb) / cs));
    if (mode == 8) return cs <= 0.5 ? 2.0 * cs * cb : 1.0 - 2.0 * (1.0 - cs) * (1.0 - cb);
    if (mode == 9) return cs <= 0.5 ? cb - (1.0 - 2.0 * cs) * cb * (1.0 - cb)
                                    : cb + (2.0 * cs - 1.0) * (soft_light_d(cb) - cb);
    if (mode == 10) return abs(cs - cb);
    if (mode == 11) return cs + cb - 2.0 * cs * cb;
    return cs;
}
vec4 blended(int mode, vec4 s, vec4 b) {
    if (mode == 12) return min(s + b, vec4(1.0));
    vec3 cs = s.a > 0.0 ? s.rgb / s.a : vec3(0.0);
    vec3 cb = b.a > 0.0 ? b.rgb / b.a : vec3(0.0);
    vec3 m = vec3(mix1(mode, cs.r, cb.r), mix1(mode, cs.g, cb.g), mix1(mode, cs.b, cb.b));
    return vec4(s.rgb * (1.0 - b.a) + b.rgb * (1.0 - s.a) + s.a * b.a * m, s.a + b.a - s.a * b.a);
}

void main() {
    vec2 p = gl_FragCoord.xy;
    vec3 h = dev_uv * vec3(p, 1.0);
    if (plane == 1 && h.z <= 0.0) discard;
    vec2 uv = h.xy / h.z;
    vec4 c = texture(tex, uv);
    if (tint == 1) c = tint_line * c.g + tint_fill * (c.r - tint_line.a * c.b);      // (the outline over the fill)
    else if (straight == 1) c.rgb *= c.a;
    float a = opacity * mask_at(p) * corner_at(p);
    if (edge == 1) {
        vec2 fw = max(fwidth(uv), vec2(1e-7));
        vec2 e = min(uv, 1.0 - uv) / fw;
        a *= clamp(e.x + 0.5, 0.0, 1.0) * clamp(e.y + 0.5, 0.0, 1.0);
    }
    c *= a;
    frag = blend == 0 ? c : blended(blend, c, texture(backdrop, p / size));
}
""" % {"mask": MASK_GLSL}

MIX = """#version 330
uniform vec2 size;
uniform sampler2D a_tex;     // before
uniform sampler2D b_tex;     // after (filtered)
uniform float strength;
%(mask)s
out vec4 frag;
void main() {
    vec2 p = gl_FragCoord.xy;
    frag = mix(texture(a_tex, p / size), texture(b_tex, p / size), strength * mask_at(p));
}
""" % {"mask": MASK_GLSL}


EDGE_BOX = """#version 330
uniform sampler2D src;
uniform ivec4 box;           // x0, y0, x1, y1: device px kept; past them the edge pixels repeat (render.repeat_edges)
out vec4 frag;
void main() { frag = texelFetch(src, clamp(ivec2(gl_FragCoord.xy), box.xy, box.zw), 0); }
"""

YUV_RGB = """#version 330
uniform sampler2D y_tex;     // a video picture as it was decoded (videoreader.YuvImage): its Y values,
uniform sampler2D c_tex;     // and its U, V pairs, one for 2 x 2 pixels
uniform mat3 to_rgb;         // videoreader.yuv_to_rgb
uniform vec3 offsets;
out vec4 frag;
void main() {
    // as MLT makes RGBA of a 4:2:0 picture, to the very value (a jump shows its picture), and ffmpeg asked for it (videoreader.TO_RGB): a colour value for each of its 2 x 2 pixels,
    // and the result rounded (cut to a whole value it is half a step too dark, and an export's Y 1 lower in 4 of 10 places)
    ivec2 at = ivec2(gl_FragCoord.xy);
    vec3 yuv = vec3(texelFetch(y_tex, at, 0).r, texelFetch(c_tex, at / 2, 0).rg) + offsets;
    frag = vec4(floor(clamp(to_rgb * yuv, 0.0, 1.0) * 255.0 + 0.5) / 255.0, 1.0);
}
"""

MIX_COVER = """#version 330
uniform vec2 size;
uniform sampler2D a_tex;     // before
uniform sampler2D b_tex;     // after (filtered)
uniform sampler2D c_tex;     // the clip as it shows: its alpha says where b goes (套用至背景)
uniform int flip;            // b goes where c is clear instead
out vec4 frag;
void main() {
    vec2 uv = gl_FragCoord.xy / size;
    float k = texture(c_tex, uv).a;
    frag = mix(texture(a_tex, uv), texture(b_tex, uv), flip == 1 ? 1.0 - k : k);
}
"""


def mat3(t):
    """A QTransform as a GLSL mat3 (column first)."""
    return (t.m11(), t.m12(), t.m13(), t.m21(), t.m22(), t.m23(), t.m31(), t.m32(), t.m33())


def rect_uv(r):
    """Clip-space rect (QRectF) -> texture uv."""
    return QTransform(1 / r.width(), 0, 0, 1 / r.height(), -r.left() / r.width(), -r.top() / r.height())


def looks_of(kind, made_of, rect, world, corners):
    """What the picture GL.draw puts on a clip's own layer (rect, world, corners as it takes them) is, as something that
    is the same while the layer is: None when made_of, the cacheKey of the QImage it is drawn from, is not known (a video's
    frame, a compound, a visualizer: pictures that may change without a new key). The key is what GL.picture keeps the
    texture by, so it says the same about the layer as about the texture."""
    if made_of is None:
        return None
    return (kind, made_of, (rect.x(), rect.y(), rect.width(), rect.height()),
            (world.m11(), world.m12(), world.m13(), world.m21(), world.m22(), world.m23(), world.m31(), world.m32(), world.m33()),
            corners and (tuple(corners[0]), tuple(float(r) for r in corners[1])))


def mask_frame(mask, t, disp):
    """Clip space (centre origin, y down) -> mask space (centre origin, y up), as render.coverage."""
    v = lambda k, d: curves.value(mask.get(k, d), t)
    dw, dh = disp
    b = math.radians(v("rotation", 0.0))
    move = QTransform.fromTranslate(-v("cx", 0.0) * dw / 2, v("cy", 0.0) * dh / 2)
    turn = QTransform(math.cos(b), math.sin(b), math.sin(b), -math.cos(b), 0, 0)
    return move * turn


class Picture:
    """A texture where a layer is expected (an image mask's picture: never given back)."""

    def __init__(self, tex):
        self.tex = tex


class Layer:
    def __init__(self, gl, w, h, dtype="f1"):
        self.w, self.h, self.dtype = w, h, dtype      # f2: 16-bit floats (what 動態模糊 adds up in)
        self.key, self.bytes = (w, h, dtype), w * h * {"f1": 4, "f2": 8, "f4": 16}[dtype]
        self.tex = gl.ctx.texture((w, h), 4, dtype=dtype)
        self.tex.filter = (gl.mgl.LINEAR, gl.mgl.LINEAR)
        self.tex.repeat_x = self.tex.repeat_y = False
        self.fbo = gl.ctx.framebuffer(color_attachments=[self.tex])
        self.ink = None

    def release(self):
        self.fbo.release()
        self.tex.release()


class GL:
    """The OpenGL side: a context of this thread, the two programs, textures and layers."""

    def __init__(self, shared=False):
        self.shared = shared                # the context is in Qt's share group (sharedgl.py): frames can be shown without leaving the GPU
        self.mgl, self.ctx = sharedgl.make_context() if shared else fx.make_context()
        mgl, ctx = self.mgl, self.ctx
        self.composite = ctx.program(vertex_shader=VERTEX, fragment_shader=COMPOSITE)
        self.mixer = ctx.program(vertex_shader=VERTEX, fragment_shader=MIX)
        self.coverer = ctx.program(vertex_shader=VERTEX, fragment_shader=MIX_COVER)
        self.edger = ctx.program(vertex_shader=VERTEX, fragment_shader=EDGE_BOX)
        self.yuv = ctx.program(vertex_shader=VERTEX, fragment_shader=YUV_RGB)
        self.vbo = ctx.buffer(reserve=4 * 2 * 4, dynamic=True)
        self.vao = {id(p): ctx.vertex_array(p, [(self.vbo, "2f", "pos")])
                    for p in (self.composite, self.mixer, self.coverer, self.edger, self.yuv) if p is not None}
        try:
            fit_budgets(ctx.info)
        except Exception:
            pass
        self.fx = fx.Engine(mgl, ctx)
        self.solids = None              # mesh3d.Drawer, made when a 立體 object is first drawn
        self.shadows = None             # shadows.Maps, made when a light first casts shadows
        self.textures = {}              # QImage cacheKey -> texture (pictures, texts)
        self.tex_bytes = 0
        self.passing = 0                # bytes of textures let go of since the card was last waited for (let_go)
        self.tex_frame = {}             # the same keys -> (self.frame_no when last drawn, its bytes)
        self.frame_no = 0
        self.moving = {}                # (w, h) -> [texture], reused every frame (video frames)
        self.moving_used = {}
        self.live = {}                  # which source of OBS -> (texture, its picture's key, straight alpha, has mipmaps): live_texture
        self.live_share = None          # (kiaselive/share.py's Opener: how they are read from the graphics card)
        self.moving_yuv = {}            # (w, h, "yuv") -> [(Y texture, UV texture, the RGBA Layer they are drawn into)], reused as moving
        self.free = {}                  # (w, h) -> [Layer], the sizes least recently given back first
        self.free_bytes = 0             # what they hold
        self.frame_keys = set()         # the layer sizes asked for while this frame is drawn
        self.backdrops = {}             # (w, h) -> Layer
        self.matte = None               # texture of the compound mask about to be drawn with (unit 2)
        self.uniforms = {}              # (id(program), name) -> the value the uniform was last given (put)
        self.sent = 0                   # drawings asked for since the GPU was last told to start on them (FLUSH_EVERY)

    # -- textures and layers --------------------------------------------------------------------
    def _upload(self, tex, img):
        fmt = img.format()
        if fmt in (QImage.Format_RGBA8888, QImage.Format_RGBA8888_Premultiplied):
            tex.swizzle = "RGBA"
        else:
            if fmt not in (QImage.Format_ARGB32_Premultiplied, QImage.Format_ARGB32):
                img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
            tex.swizzle = "BGRA"                     # ARGB32 is B, G, R, A in memory
        tex.write(img.constBits())                    # (32-bit rows are never padded; no copy: a video frame is 8 MB at 1080p)
        return img.format() in (QImage.Format_RGBA8888, QImage.Format_ARGB32)    # straight alpha?

    def kept(self, key):
        """The (texture, straight alpha) kept under key, as drawn in this frame, or None."""
        hit = self.textures.pop(key, None)
        if hit is not None:
            self.tex_frame[key] = (self.frame_no, self.tex_frame[key][1])
            self.textures[key] = hit                  # (most recently used last)
        return hit

    def let_go(self, key):
        """Release the texture kept under key: what is drawn with it has been asked for."""
        hit = self.textures.pop(key, None)
        if hit is None:
            return
        size = self.tex_frame.pop(key)[1]
        self.tex_bytes -= size
        hit[0].release()
        self.passing += size
        if self.passing > FINISH_BYTES:               # (the card frees it once it has drawn: hundreds in one frame were all held till its end)
            self.passing = 0
            gpusync.finish(self.ctx)

    def picture(self, img, mipmap=False, key=None):
        """(texture, straight alpha) of a QImage that stays the same (pictures, texts). key: what it is kept under, when that says better
        than the QImage itself what picture it is (a file's level, decoded again: GLRenderer.file_texture)."""
        key = key or (img.cacheKey(), mipmap)
        hit = self.textures.pop(key, None)
        if hit is None:
            tex = self.ctx.texture((img.width(), img.height()), 4)
            straight = self._upload(tex, img)
            tex.repeat_x = tex.repeat_y = False
            if mipmap:
                tex.build_mipmaps()
                tex.filter = (self.mgl.LINEAR_MIPMAP_LINEAR, self.mgl.LINEAR)
            else:
                tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
            hit = (tex, straight)
            size = img.width() * img.height() * 4
            if mipmap:
                size = size * 4 // 3                  # (its smaller levels)
            self.tex_bytes += size
            # (the longest unused go first, but never one this frame has drawn: a frame whose pictures are
            # more than the budget would drop each picture before the next frame, and upload them all again)
            while self.textures and (len(self.textures) >= TEX_CACHE or self.tex_bytes > TEX_CACHE_BYTES):
                oldest = next(iter(self.textures))
                if self.tex_frame[oldest][0] >= self.frame_no - 1:
                    break                             # (nor one the frame before drew: this frame most likely draws it too, further
                    #                                   on - when a frame's pictures are more than the budget, those drawn late
                    #                                   were dropped at its start and sent again, 200 MB of them every frame)
                old = self.textures.pop(oldest)
                self.tex_bytes -= self.tex_frame.pop(oldest)[1]
                old[0].release()
            self.tex_frame[key] = (self.frame_no, size)
        else:
            self.tex_frame[key] = (self.frame_no, self.tex_frame[key][1])
        self.textures[key] = hit                      # (most recently used last)
        return hit

    def frame_texture(self, img):
        """(texture, straight alpha) for a picture used once (a video frame): textures of each
        size are reused from frame to frame."""
        if isinstance(img, videoreader.YuvImage):
            if self.yuv is None:
                img = img.toImage()
            else:
                return self._yuv_texture(img), True
        size = (img.width(), img.height())
        pool = self.moving.setdefault(size, [])
        n = self.moving_used.get(size, 0)
        if n >= len(pool):
            tex = self.ctx.texture(size, 4)
            tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
            tex.repeat_x = tex.repeat_y = False
            pool.append(tex)
        self.moving_used[size] = n + 1
        tex = pool[n]
        return tex, self._upload(tex, img)

    def live_texture(self, c, tw):
        """(texture, straight alpha, picture) of what OBS 物件 clip c shows now, about tw px wide. One texture for each source, written
        only when there is another picture."""
        key = json.dumps(c["obs"], sort_keys=True)
        pic = livepicture.picture(c, self)
        tex, was, straight, small = self.live.pop(key, (None, None, False, False))
        size = (pic.width(), pic.height())
        if tex is not None and tex.size != size:
            tex.release()
            tex = None
        if tex is None:
            tex = self.ctx.texture(size, 4)
            tex.repeat_x = tex.repeat_y = False
            was = None
        if was != pic.cacheKey():
            if isinstance(pic, QImage):
                straight = self._upload(tex, pic)
            elif pic.copy_into(self, tex):
                tex.swizzle, straight = "RGBA", False
            else:                                    # (it cannot be opened here: the next ones are a QImage)
                self.live[key] = tex, None, False, False
                return self.live_texture(c, tw)
            small = False
        if pic.width() > 1.5 * tw:                   # (shown much smaller than it is)
            if not small:
                tex.build_mipmaps()
                small = True
            tex.filter = (self.mgl.LINEAR_MIPMAP_LINEAR, self.mgl.LINEAR)
        else:
            tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
        self.live[key] = tex, pic.cacheKey(), straight, small         # (most recently used last)
        while len(self.live) > 16:
            self.live.pop(next(iter(self.live)))[0].release()
        return tex, straight, pic

    def _yuv_texture(self, img):
        """The RGBA texture of a video picture sent as YUV (videoreader.YuvImage): its two planes are uploaded as they are (3 MB
        of a 1080p picture where RGBA is 8) and the shader makes the colours. What is being drawn into stays as it was."""
        key = (img.w, img.h, "yuv")
        pool = self.moving_yuv.setdefault(key, [])
        n = self.moving_used.get(key, 0)
        if n >= len(pool):
            y, c = self.ctx.texture((img.w, img.h), 1), self.ctx.texture((img.w // 2, img.h // 2), 2)
            for tex in (y, c):
                tex.filter = (self.mgl.NEAREST, self.mgl.NEAREST)
                tex.repeat_x = tex.repeat_y = False
            pool.append((y, c, Layer(self, img.w, img.h)))
        self.moving_used[key] = n + 1
        y, c, lay = pool[n]
        ys, cs = img.planes()
        y.write(ys)
        c.write(cs)
        was, view = self.ctx.fbo, self.ctx.viewport
        prog = self.yuv
        self._quad(lay, [QPointF(0, 0), QPointF(lay.w, 0), QPointF(0, lay.h), QPointF(lay.w, lay.h)])
        if "size" in prog:
            prog["size"].value = (lay.w, lay.h)
        m, off = videoreader.yuv_to_rgb(img.matrix, img.full)
        prog["to_rgb"].value = (m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8])      # (column first)
        prog["offsets"].value = off
        y.use(0)
        c.use(1)
        prog["y_tex"].value, prog["c_tex"].value = 0, 1
        self.ctx.disable(self.mgl.BLEND)
        self.vao[id(prog)].render(self.mgl.TRIANGLE_STRIP)
        if was is not None:
            was.use()
            self.ctx.viewport = view
        return lay.tex

    def new_frame(self):
        self.moving_used.clear()
        self.frame_no += 1
        last, self.frame_keys = self.frame_keys, set()
        # the sizes the last frame did not draw in go first (a size following an animated clip is new every frame), then the oldest
        for key in [k for k in self.free if k not in last]:
            if self.free_bytes <= FREE_LAYER_BYTES:
                break
            self._drop_free(key)
        self._trim(FREE_LAYER_MOST)

    def end_frame(self):
        """After a frame: the layers of the sizes it did not draw in go past FREE_LAYER_BYTES now, not at the next frame's new_frame()
        (a preview at rest kept those of the frame before - a zoom, a bigger compound - up to FREE_LAYER_MOST until the next one);
        what nothing holds any more is freed (fx.sweep)."""
        for key in [k for k in self.free if k not in self.frame_keys]:
            if self.free_bytes <= FREE_LAYER_BYTES:
                break
            self._drop_free(key)
        fx.sweep(self.ctx)

    def _drop_free(self, key):
        for gone in self.free.pop(key):
            self.free_bytes -= gone.bytes
            gone.release()

    def _trim(self, most):
        while self.free_bytes > most and self.free:
            self._drop_free(next(iter(self.free)))

    def layer(self, w, h, clear=(0.0, 0.0, 0.0, 0.0), dtype="f1"):
        self.frame_keys.add((w, h, dtype))
        pool = self.free.get((w, h, dtype))
        if pool:
            lay = pool.pop()
            self.free_bytes -= lay.bytes
        else:
            lay = Layer(self, w, h, dtype)
        lay.fbo.clear(*clear)
        lay.ink = None             # (x0, y0, x1, y1): the px that may have been drawn on since, when someone keeps count (see draw); None: any of them
        return lay

    def release(self, lay):
        pool = self.free.pop(lay.key, [])          # (most recently used size last)
        pool.append(lay)
        self.free[lay.key] = pool
        self.free_bytes += lay.bytes
        # a layer whose size follows an animated clip is a new size every frame: without a cap
        # the pool grew by one for each, and the export slowed down as the card's memory filled (new_frame() trims to FREE_LAYER_BYTES)
        self._trim(FREE_LAYER_MOST)

    def backdrop(self, tgt):
        """A copy of what tgt shows now (the other blend modes read it)."""
        b = self.backdrops.get((tgt.w, tgt.h))
        if b is None:
            if len(self.backdrops) >= 4:               # (sizes that followed an animated clip)
                self.backdrops.pop(next(iter(self.backdrops))).release()
            b = self.backdrops[(tgt.w, tgt.h)] = Layer(self, tgt.w, tgt.h)
        self.ctx.copy_framebuffer(b.tex, tgt.fbo)
        return b

    # -- drawing ----------------------------------------------------------------------------------
    def _mask_uniforms(self, prog, mask, t, disp, inv_world):
        if mask is None:
            self.put(prog, "mkind", 0)
            return
        v = lambda k, d: curves.value(mask.get(k, d), t)
        kind = MASK_INDEX.get(v("kind", "rectangle"), 4)
        if kind == 5 and self.matte is None:             # (no picture to cut with: cut nothing)
            self.put(prog, "mkind", 0)
            return
        self.put(prog, "mkind", kind)
        self.put(prog, "minvert", 1 if v("invert", False) else 0)
        self.put(prog, "dev_mask", mat3(inv_world * mask_frame(mask, t, disp)))
        w, h = v("w", 1.0) * disp[0], v("h", 1.0) * disp[1]
        self.put(prog, "mwh", (max(w, 1e-6), max(h, 1e-6)))
        feather = v("feather", 0.0)
        self.put(prog, "msoft", feather * min(w, h) / 2 if feather > 1e-3 and kind != 5 else 0.0)
        if kind == 5:
            self.matte.use(2)
            self.put(prog, "mtex", 2)
            self.put(prog, "mluma", 1 if v("matte", "alpha") == "luma" else 0)

    def put(self, prog, name, value):
        """prog[name] = value, sent only when it is not what the uniform has already: most of a drawing's twenty are what the
        drawing before it set (every uniform of these programs is set through here, so what is kept is what the card has)."""
        key = (id(prog), name)
        if self.uniforms.get(key, self) != value:
            prog[name].value = value
            self.uniforms[key] = value

    def _quad(self, tgt, pts):
        a, b, c, d = pts
        self.vbo.write(_QUAD.pack(a.x(), a.y(), b.x(), b.y(), c.x(), c.y(), d.x(), d.y()))
        tgt.fbo.use()
        self.ctx.viewport = (0, 0, tgt.w, tgt.h)
        tgt.ink = None             # (drawn on: whoever knows where says so afterwards - draw, draw_layer)

    @staticmethod
    def _inked(tgt, ink, x0, y0, x1, y1):
        """tgt.ink after a drawing inside the box x0, y0, x1, y1 (px, any numbers), when it was ink (not None) before."""
        x0, y0 = max(0, math.floor(x0)), max(0, math.floor(y0))
        x1, y1 = min(tgt.w, math.ceil(x1)), min(tgt.h, math.ceil(y1))
        if x1 <= x0 or y1 <= y0:
            tgt.ink = ink
        elif ink[2] <= ink[0] or ink[3] <= ink[1]:
            tgt.ink = (x0, y0, x1, y1)
        else:
            tgt.ink = (min(ink[0], x0), min(ink[1], y0), max(ink[2], x1), max(ink[3], y1))

    def draw(self, tgt, tex, straight, rect, world, opacity=1.0, mask=None, t=0, disp=None, blend=0, corners=None, tint=None,
             part=None):
        """Draw texture tex, which covers clip-space rect, onto layer tgt through world (clip ->
        device), with opacity, mask (in clip space, disp = the clip's size there), blend and
        corners ((w, h) of the frame round the clip's origin, (radii clockwise from top left)):
        圓角. tint ((r, g, b, a), (r, g, b, a)) premultiplied: tex is a shape's coverage (Renderer.tint_picture), drawn
        with its fill in the first colour and its outline over it in the second.

        part: the piece of rect to draw, when the rest of tex is known to be nothing (a group's layer with one small
        thing on it: GLRenderer.gl_clip) - every px of it comes out as it does drawn whole.
        A tgt that keeps count of where it was drawn on (tgt.ink not None: asked for by whoever made the layer) still
        does after this."""
        inv, ok = world.inverted()
        if not ok or rect.isEmpty():               # (縮放 / 字號 0: nothing to draw)
            return
        prog = self.composite
        k = math.sqrt(abs(world.determinant())) or 1.0
        e = 1.5 / k                                       # a pixel and a half around, for the soft edge
        r = (part or rect).adjusted(-e, -e, e, e)
        pts = [world.map(r.topLeft()), world.map(r.topRight()), world.map(r.bottomLeft()), world.map(r.bottomRight())]
        ink = tgt.ink
        self._quad(tgt, pts)
        if ink is not None:
            xs, ys = [q.x() for q in pts], [q.y() for q in pts]
            self._inked(tgt, ink, min(xs), min(ys), max(xs), max(ys))
        self.put(prog, "cround", 1 if corners else 0)
        if corners:
            (fw, fh), radii = corners
            self.put(prog, "dev_clip", mat3(inv))
            self.put(prog, "chalf", (fw / 2, fh / 2))
            self.put(prog, "crad", tuple(float(r) for r in radii))
        if tint:
            self.put(prog, "tint", 1)
            self.put(prog, "tint_fill", tint[0])
            self.put(prog, "tint_line", tint[1])
        try:
            self._common(prog, tgt, tex, straight, inv * rect_uv(rect), opacity, 1, mask, t, disp, inv, blend)
        finally:
            if tint:                                   # (the other drawings with this program - whole layers, planes - never tint)
                self.put(prog, "tint", 0)

    def draw_layer(self, tgt, lay, opacity=1.0, mask=None, t=0, disp=None, inv_world=None, blend=0, add=False):
        """A whole layer (the size of tgt) onto tgt, with opacity, mask and blend; add: added to
        what tgt has (its alpha too), as 動態模糊 sums its drawings."""
        pts = [QPointF(0, 0), QPointF(tgt.w, 0), QPointF(0, tgt.h), QPointF(tgt.w, tgt.h)]
        ink, of = tgt.ink, lay.ink if not blend and (lay.w, lay.h) == (tgt.w, tgt.h) else None
        if of is not None and (of[2] <= of[0] or of[3] <= of[1]):
            return                                    # (a layer known to have nothing on it: over anything, nothing changes)
        self._quad(tgt, pts)
        to_uv = QTransform.fromScale(1 / tgt.w, 1 / tgt.h)
        self.put(self.composite, "cround", 0)
        if of is None:
            self._common(self.composite, tgt, lay.tex, False, to_uv, opacity, 0, mask, t, disp, inv_world, blend, add)
            return
        tgt.fbo.scissor = (of[0], of[1], of[2] - of[0], of[3] - of[1])      # (only where lay has something: the rest of it adds nothing)
        try:
            self._common(self.composite, tgt, lay.tex, False, to_uv, opacity, 0, mask, t, disp, inv_world, blend, add)
        finally:
            tgt.fbo.scissor = None
        if ink is not None:
            self._inked(tgt, ink, *of)

    def draw_plane(self, tgt, lay, hd, blend=0):
        """A layer of tgt's size standing in space (攝影機): hd takes its pixels to tgt's (a homography); drawn with a soft edge, in blend."""
        inv, ok = hd.inverted()
        if not ok:
            return
        self._quad(tgt, [QPointF(0, 0), QPointF(tgt.w, 0), QPointF(0, tgt.h), QPointF(tgt.w, tgt.h)])
        self.put(self.composite, "cround", 0)
        self.put(self.composite, "plane", 1)
        try:
            self._common(self.composite, tgt, lay.tex, False, inv * QTransform.fromScale(1 / lay.w, 1 / lay.h), 1.0, 1, None, 0, None, None, blend)
        finally:
            self.put(self.composite, "plane", 0)

    def _common(self, prog, tgt, tex, straight, dev_uv, opacity, edge, mask, t, disp, inv_world, blend, add=False):
        self.put(prog, "size", (tgt.w, tgt.h))
        self.put(prog, "dev_uv", mat3(dev_uv))
        self.put(prog, "straight", 1 if straight else 0)
        self.put(prog, "edge", edge)
        self.put(prog, "opacity", float(opacity))
        self._mask_uniforms(prog, mask, t, disp, inv_world)
        self.put(prog, "tex", 0)
        self.put(prog, "blend", blend)
        if blend:
            back = self.backdrop(tgt)
            tgt.fbo.use()
            back.tex.use(1)
            self.put(prog, "backdrop", 1)
            self.ctx.disable(self.mgl.BLEND)
        else:
            self.ctx.enable(self.mgl.BLEND)
            self.ctx.blend_func = (self.mgl.ONE, self.mgl.ONE if add else self.mgl.ONE_MINUS_SRC_ALPHA)
        tex.use(0)
        self.vao[id(prog)].render(self.mgl.TRIANGLE_STRIP)
        self.ctx.disable(self.mgl.BLEND)
        self.sent += 1
        if self.sent >= FLUSH_EVERY:
            self.sent = 0
            gpusync.flush(self.ctx)

    def mix(self, dst, a, b, strength=1.0, mask=None, t=0, disp=None, inv_world=None, part=None):
        """dst = a and b mixed by strength x mask (whole layers of dst's size; no blending). part (x0, y0, x1, y1): only
        those px of dst are drawn (a and b are both nothing elsewhere, and dst is too)."""
        prog = self.mixer
        self._quad(dst, [QPointF(0, 0), QPointF(dst.w, 0), QPointF(0, dst.h), QPointF(dst.w, dst.h)])
        self.put(prog, "size", (dst.w, dst.h))
        self.put(prog, "strength", float(strength))
        self._mask_uniforms(prog, mask, t, disp, inv_world)
        a.use(0)
        b.use(1)
        self.put(prog, "a_tex", 0)
        self.put(prog, "b_tex", 1)
        self.ctx.disable(self.mgl.BLEND)
        if part:
            dst.fbo.scissor = (part[0], part[1], part[2] - part[0], part[3] - part[1])
        try:
            self.vao[id(prog)].render(self.mgl.TRIANGLE_STRIP)
        finally:
            if part:
                dst.fbo.scissor = None


    def repeat_edges(self, dst, src, edges):
        """dst = layer src (dst's size) with what lies outside device pixel box edges (render.edge_box) made of the box's
        edge pixels, repeated (as render.repeat_edges)."""
        prog = self.edger
        self._quad(dst, [QPointF(0, 0), QPointF(dst.w, 0), QPointF(0, dst.h), QPointF(dst.w, dst.h)])
        self.put(prog, "size", (dst.w, dst.h))
        self.put(prog, "box", tuple(edges))
        src.use(0)
        self.put(prog, "src", 0)
        self.ctx.disable(self.mgl.BLEND)
        self.vao[id(prog)].render(self.mgl.TRIANGLE_STRIP)

    def mix_cover(self, dst, a, b, cover, flip=False):
        """dst = a and b mixed by cover's alpha (by 1 - alpha with flip; whole layers of dst's
        size; no blending)."""
        prog = self.coverer
        self._quad(dst, [QPointF(0, 0), QPointF(dst.w, 0), QPointF(0, dst.h), QPointF(dst.w, dst.h)])
        self.put(prog, "size", (dst.w, dst.h))
        self.put(prog, "flip", 1 if flip else 0)
        a.use(0)
        b.use(1)
        cover.use(2)
        self.put(prog, "a_tex", 0)
        self.put(prog, "b_tex", 1)
        self.put(prog, "c_tex", 2)
        self.ctx.disable(self.mgl.BLEND)
        self.vao[id(prog)].render(self.mgl.TRIANGLE_STRIP)


class GpuFrame:
    """A frame left in a texture of the GPU compositor's context (render_gpu): the preview draws it from there.
    glo: the texture's name (valid in any context of Qt's share group), w x h: its size, margin: as the text "margin" of a QImage frame."""
    __slots__ = ("layer", "glo", "w", "h", "margin", "rect")

    def __init__(self, layer, w, h, margin, rect=None):
        self.layer, self.glo, self.w, self.h, self.margin = layer, layer.tex.glo, w, h, margin
        self.rect = rect                          # the part of the canvas drawn (render.frame_geometry), when it is not the canvas and its margin


SHOWN = 4                             # frames kept out of the layer pool: the preview may still be drawing one of the last few


SURFACE_PX = 2048          # px: the longest side a picture on a solid's surface is read with
MAX_SLICES = 16                             # a particle system in a 3D 場景 is drawn in at most this many stretches of depth (one more than the planes it is among)


class GLRenderer(render.Renderer):
    """render.Renderer's pictures, composited on the GPU (same interface)."""

    window = None                      # (w, h, (x0, y0, x1, y1)) of the layer in which a clip's last effect only works out that part (a static_live compound)

    def __init__(self, video_frame=None, cache_limit=600, shared=False):
        super().__init__(video_frame, cache_limit)
        self.gl = GL(shared)
        self.shown = []                # the GpuFrames not yet given back
        self.gl_stills = {}            # still key -> Layer (static compounds)
        self.graph_cache = nodegraph.Cache(GRAPH_CACHE_BYTES)
        self.frame_mattes = {}         # (compound, size, moment...) -> (the compound, the Layer with its picture as a mask), for the frame being drawn
        self.frame_matte_bytes = 0

    @textvars.at_view_rate
    def render(self, view, frame, width, height, alpha=False, margin=0.0, region=None):
        """RGBA frame `frame` of a project-like view, drawn at width x height (RGBA8888); on a
        transparent background instead of black with alpha (premultiplied RGBA8888 then).
        margin: the picture is given that fraction of width / height more on every side, the
        canvas in the middle (what lies outside the canvas, for the preview). region: only that part of the canvas
        (left, top, right, bottom as fractions of it), at the same scale (render.frame_geometry)."""
        gl = self.gl
        self.root = view
        full_w, full_h, tx, ty, _rect = render.frame_geometry(width, height, margin, region)
        img = QImage(full_w, full_h, QImage.Format_RGBA8888_Premultiplied if alpha else QImage.Format_RGBA8888)
        with gl.ctx:                    # (another renderer's filters may have made theirs current)
            gl.new_frame()
            self.drop_frame_mattes()
            self.graph_cache.frame()
            clear = alpha or view.get("clear_under")
            tgt = gl.layer(full_w, full_h, (0.0, 0.0, 0.0, 0.0 if clear else 1.0))
            self.begin(view)
            self.names = rack.values(view, frame / view["fps"] * US)
            self.frame = self.frame_of(view, full_w, full_h, tx, ty, width, height)
            try:
                base = QTransform.fromScale(width / view["width"], height / view["height"]) * QTransform.fromTranslate(tx, ty)
                self.gl_tracks(tgt, base, view["tracks"], view["width"], view["height"], view["fps"],
                               frame / view["fps"] * US, width / view["width"], view.get("camera"))
                if clear and not alpha:
                    tgt = self.gl_on_black(tgt)
                gpusync.finish(gl.ctx)                # (the read below holds the GIL while it waits for the GPU: wait here without it)
                tgt.fbo.read_into(img.bits(), components=4)      # (straight into the picture: reading to bytes and copying took ~2.5 ms more at 1080p)
            finally:
                gl.release(tgt)
                self.drop_frame_mattes()
                gl.end_frame()
        if region:
            img.setText("rect", repr(_rect))
        return img

    @textvars.at_view_rate
    def render_gpu(self, view, frame, width, height, margin=0.0, region=None):
        """render() (on black) without the read back: a GpuFrame of the texture the picture was drawn in (the renderer must be
        shared: GL(shared=True)). The texture stays out of the layer pool until SHOWN newer frames have been made."""
        gl = self.gl
        full_w, full_h, tx, ty, rect = render.frame_geometry(width, height, margin, region)
        with gl.ctx:
            gl.new_frame()
            self.drop_frame_mattes()
            self.graph_cache.frame()
            tgt = gl.layer(full_w, full_h, (0.0, 0.0, 0.0, 0.0 if view.get("clear_under") else 1.0))
            self.begin(view)
            self.names = rack.values(view, frame / view["fps"] * US)
            self.frame = self.frame_of(view, full_w, full_h, tx, ty, width, height)
            try:
                base = QTransform.fromScale(width / view["width"], height / view["height"]) * QTransform.fromTranslate(tx, ty)
                self.gl_tracks(tgt, base, view["tracks"], view["width"], view["height"], view["fps"],
                               frame / view["fps"] * US, width / view["width"], view.get("camera"))
                if view.get("clear_under"):
                    tgt = self.gl_on_black(tgt)
                gpusync.finish(gl.ctx)                # (what the preview's context draws from must be complete)
            except BaseException:
                gl.release(tgt)
                raise
            finally:
                self.drop_frame_mattes()
                gl.end_frame()
        out = GpuFrame(tgt, full_w, full_h, margin, rect if region else None)
        self.shown.append(out)
        while len(self.shown) > SHOWN:
            gl.release(self.shown.pop(0).layer)
        return out

    def gl_on_black(self, lay):
        """A new layer: lay laid over black (view["clear_under"], render.py); lay is given back."""
        gl = self.gl
        black = gl.layer(lay.w, lay.h, (0.0, 0.0, 0.0, 1.0))
        gl.draw(black, lay.tex, False, QRectF(0, 0, lay.w, lay.h), QTransform())
        gl.release(lay)
        return black

    def read_frame(self, frame):
        """A GpuFrame of render_gpu as the QImage render() gives (RGBA8888, its text "margin" set), for the RAM preview."""
        img = QImage(frame.w, frame.h, QImage.Format_RGBA8888)
        with self.gl.ctx:
            frame.layer.fbo.read_into(img.bits(), components=4)     # (render_gpu waited for the GPU already)
        img.setText("margin", repr(frame.margin))
        return img

    def gpu_frame_of(self, img, margin=0.0):
        """A picture (a frame the RAM preview kept) as a GpuFrame, as render_gpu gives one."""
        gl = self.gl
        with gl.ctx:
            lay = gl.layer(img.width(), img.height())
            try:
                lay.tex.write(img.constBits())
                gpusync.finish(gl.ctx)                # (what the preview's context draws from must be complete)
            except BaseException:
                gl.release(lay)
                raise
        out = GpuFrame(lay, img.width(), img.height(), margin)
        self.shown.append(out)
        while len(self.shown) > SHOWN:
            gl.release(self.shown.pop(0).layer)
        return out

    def gl_content(self, tgt, base, comp, W, H, fps, t_us, ppu, through=False):
        """A compound's or a group's tracks (as render.draw_content: a group's matte); through
        (穿透): what tgt has is under them, not a clear layer."""
        matte = (comp.get("matte") or {}) if comp.get("group") else {}
        if matte.get("boolean"):                              # 布林群組 (as render.draw_content): its shapes as one path
            scale = math.sqrt(abs(base.determinant())) or 1.0
            got = render.boolean_path(comp, t_us, W, H, fps, scale=scale)
            if got:
                img, rect = render.boolean_image(got[0], got[1], scale)
                tex, straight = self.gl.frame_texture(img)
                self.gl.draw(tgt, tex, straight, rect, base)
            return
        tracks, first, rest = self.matte_split(comp["tracks"])
        a = project.anchor_of(comp, t_us) if comp.get("group") else None
        moved = QTransform.fromTranslate(a[1] * W / 2, -a[2] * H / 2) * base if a else base   # (中心點跟隨最下層物件)
        if not matte.get("on") or len(tracks) < 2:
            cam = comp.get("camera")
            if not a:                                 # (the list itself, not a copy of it: what is kept for a level is found again by it)
                self.gl_tracks(tgt, base, comp["tracks"], W, H, fps, t_us, ppu, cam)
                return
            i = next(i for i, t in enumerate(comp["tracks"]) if t is a[0]) + 1
            self.gl_tracks(tgt, base, comp["tracks"][:i], W, H, fps, t_us, ppu, cam)
            self.gl_tracks(tgt, moved, comp["tracks"][i:], W, H, fps, t_us, ppu, cam)
            return
        gl = self.gl
        cut, under, above, kept = (gl.layer(tgt.w, tgt.h) for _ in range(4))
        try:
            with self.cuts():
                self.gl_tracks(cut, base, first, W, H, fps, t_us, ppu)
            if through:
                gl.ctx.copy_framebuffer(under.tex, tgt.fbo)
            if matte.get("show"):
                gl.draw_layer(under, cut)
            out = under
            if matte.get("body", True):                              # (顯示主體)
                # as Photoshop's clipping masks: the clips above are drawn on what is under them
                # (the shown mask object), so their blend modes mix with it, and kept where the
                # mask object is (inverted: where it is not)
                gl.ctx.copy_framebuffer(above.tex, under.fbo)
                self.gl_tracks(above, moved, rest, W, H, fps, t_us, ppu)
                gl.mix_cover(kept, under.tex, above.tex, cut.tex, flip=matte.get("invert"))
                out = kept
            if through:
                gl.ctx.copy_framebuffer(tgt.tex, out.fbo)
            else:
                gl.draw_layer(tgt, out)
        finally:
            for lay in (cut, under, above, kept):
                gl.release(lay)

    def inked_content(self, comp, t_us, fps):
        """Whether what a compound's or group's content draws at its time t_us can be kept count of (GL.draw's ink): only
        pictures, shapes, texts and videos lying over what is under them (flat_content), each drawn by GL.draw or
        GL.draw_layer and nothing else - no group inside, no particles, 殘影, 軌跡, 動態模糊 or 時間降噪."""
        if not self.flat_content(comp, t_us, fps, straight=False):      # (on a layer of its own all the same: effects are as ever)
            return False
        for _i, _track, clips in self.level_shown(comp["tracks"], t_us, fps):
            for q in clips:
                if q["type"] not in ("image", "text", "video") or project.has_particles(q) or project.backdrop_of(q)[0]:
                    return False
                if q.get("effects") and (project.shutter_times(q, t_us, fps) or project.denoise_times(q, t_us, fps)
                                         or ghosts.effect_of(q)):
                    return False
        return True

    def flat_content(self, comp, t_us, fps, straight=True):
        """Whether a compound's or group's content at its time t_us only lies over what is under it: every clip showing is
        drawn with the normal blend, none works on what is under it (a 效果片段, 套用至背景, 效果穿透), and there is no matte,
        camera, light or transition - then a layer of its own changes nothing."""
        matte = comp.get("matte") or {}
        tracks = comp["tracks"]
        if matte.get("on") or matte.get("boolean") or comp.get("anchor") or camera.on(comp.get("camera")) or self._has_camera_clips(tracks):
            return False
        for _i, _track, clips in self.level_shown(tracks, t_us, fps):
            if clips is None:                         # (a track with transitions)
                return False
            for q in clips:
                if q["type"] == "filter" or q.get("blend", "normal") != "normal" or q.get("expr") or q.get("backdrop") \
                        or q.get("fx_through") or q.get("matte_only") or lights.is_clip(q):
                    return False
                # An effect works on a layer the size of what its clip is drawn on, and so does everything in a group or
                # compound inside, and in a compound used as a mask: on the content's own layer that is the target and 2 px
                # round it, drawn straight it is the target - a lens distortion, a glare, a mirror came out a few px off.
                if not straight:
                    continue
                if q.get("effects") or (q.get("mask") or {}).get("kind") in ("compound", "layer"):
                    return False
                if q["type"] == "group" and not self.effectless(q.get("tracks") or ()):
                    return False
                if q["type"] == "compound" and not self.effectless(((self.compounds.get(q.get("compound_id")) or q.get("compound") or {}).get("tracks")) or (), True):
                    return False
        return True

    def effectless(self, tracks, known=False, depth=0):
        """Whether nothing in tracks - at any moment, however deep - has an effect, is a 效果片段 or is cut by a compound:
        what is drawn of them does not depend on the size of the layer they are drawn on. known: the tracks are a
        compound's own (kept for the view, found again by the list); a group's tracks are looked through each time."""
        key = ("effectless", id(tracks))
        got = self._facts.get(key) if known else None
        if got is not None and got[0] is tracks:
            return got[1]
        ok = depth < 12
        for track in tracks if ok else ():
            for q in track.get("clips") or ():
                if q.get("effects") or q["type"] == "filter" or (q.get("mask") or {}).get("kind") in ("compound", "layer") or q.get("expr") or q.get("links"):
                    ok = False
                elif q["type"] == "group":
                    ok = self.effectless(q.get("tracks") or (), False, depth + 1)
                elif q["type"] == "compound":
                    ok = self.effectless(((self.compounds.get(q.get("compound_id")) or q.get("compound") or {}).get("tracks")) or (), True, depth + 1)
                if not ok:
                    break
            if not ok:
                break
        if known:
            self._facts[key] = (tracks, ok)
        return ok

    def gl_through(self, tgt, c, comp, base, t, fps, ppu, opacity, disp, world, inv):
        """穿透 (as Photoshop's pass-through groups): group c's clips drawn straight on tgt, so
        their blend modes mix with what is under the group; its opacity and mask fade between
        that and what was there (base: group content -> device)."""
        gl = self.gl
        mask = self.clip_mask(c, t)
        fade = opacity < 1 or mask is not None
        before = now = matte = None
        try:
            if mask is not None:                         # (before anything is drawn on tgt: its picture may not be there to read)
                matte = self.gl_matte(mask, t, disp, world, fps)
            if fade:
                before = gl.layer(tgt.w, tgt.h)
                gl.ctx.copy_framebuffer(before.tex, tgt.fbo)
            self.gl_content(tgt, base, comp, comp["width"], comp["height"], fps, project.source_time(c, t), ppu, through=True)
            if fade:
                now = gl.layer(tgt.w, tgt.h)
                gl.ctx.copy_framebuffer(now.tex, tgt.fbo)
                gl.matte = matte and matte[0].tex
                gl.mix(tgt, before.tex, now.tex, opacity, mask, t, disp, inv)
        finally:
            gl.matte = None
            if matte and matte[1]:
                gl.release(matte[0])
            for lay in (before, now):
                if lay is not None:
                    gl.release(lay)

    def gl_seen(self, tgt, snap):
        """snap (a copy of tgt) as 套用至背景 and filter clips see it (as render.seen): over what
        is under the compound clip when tgt is that 效果穿透 compound's layer - a new layer then
        (the caller gives it back), else snap itself."""
        if not (self.outer and self.outer[0] is tgt):
            return snap
        lay = self.gl.layer(tgt.w, tgt.h)
        self.gl.ctx.copy_framebuffer(lay.tex, self.outer[1].fbo)
        self.gl.draw_layer(lay, snap)
        return lay

    def gl_tracks(self, tgt, base, tracks, W, H, fps, t_us, ppu, cam=None):
        outer, self.track_ctx = self.track_ctx, (tracks, W, H, t_us)     # (what a 軌道 source reads: render.py)
        try:
            cam = self.level_camera(cam, tracks, fps, t_us)
            if camera.on(cam, t_us):
                self.gl_scene(tgt, base, cam, tracks, W, H, fps, t_us, ppu)
            else:
                self._gl_tracks(tgt, base, tracks, W, H, fps, t_us, ppu)
        finally:
            self.track_ctx = outer

    def _gl_tracks(self, tgt, base, tracks, W, H, fps, t_us, ppu):
        if self.trust and AHEAD:
            self.look_ahead(tracks, W, H, fps, t_us, ppu)
        for i, track, clips in self.level_shown(tracks, t_us, fps):
            for c in clips if clips is not None else transitions.shown(track, t_us, fps, W, H, self.compounds):
                if (clips is not None or render.on_frame(c, t_us, fps)) and (not c.get("matte_only") or c["id"] in self._matte_ok):
                    try:
                        if c.get("effects"):                  # (殘影, 軌跡, 動態模糊 and 時間降噪 are effects of the clip)
                            now = project.at_switches(c, t_us - c["start_us"])     # (switched by keyframes: which are on)
                            ghost = ghosts.plan(now, t_us, fps)
                            if ghost:
                                self.gl_ghosts(tgt, base, c, ghost, W, H, fps, t_us, ppu)
                                continue
                            times = project.shutter_times(now, t_us, fps)
                            if times:
                                self.gl_blurred(tgt, base, c, times, W, H, fps, ppu)
                                continue
                            quiet = project.denoise_times(now, t_us, fps)
                            if quiet:
                                self.gl_denoised(tgt, base, c, *quiet, W, H, fps, ppu)
                                continue
                        if c.get("expr") or c.get("links") or project.switched(c):
                            c = propexpr.at(c, t_us - c["start_us"], self.names)
                        if c["type"] == "filter":
                            self.gl_filter_clip(tgt, base, c, W, H, fps, t_us, ppu, tracks[:i])
                        else:
                            self.gl_clip(tgt, base, c, W, H, fps, t_us, ppu)
                    except fx.FilterError as exc:
                        self.missed(c, exc)
                    except Exception as exc:          # one bad clip must not blank the frame
                        self.missed(c, exc)

    def gl_scene(self, tgt, base, cam, tracks, W, H, fps, t_us, ppu):
        """The clips of tracks as planes in space seen by the camera cam (camera.py): each drawn flat on a layer of its own, and the layers
        put on tgt far to near through the perspective; a filter clip works on what is drawn at the end."""
        gl = self.gl
        items = []
        for i, track in enumerate(tracks):
            if track["kind"] == "audio" or not project.visible(track, self.level):
                continue
            for c in render.clips_at(track["clips"], t_us, fps) if transitions.FLAG not in track else transitions.shown(track, t_us, fps, W, H, self.compounds):
                if render.on_frame(c, t_us, fps) and (not c.get("matte_only") or c["id"] in self._matte_ok) and not camera.is_clip(c) and not lights.is_clip(c):
                    c = propexpr.at(c, t_us - c["start_us"], self.names)
                    t = project.stepped(c, t_us - c["start_us"])
                    items.append((1e9 if c["type"] == "filter" else -camera.depth(cam, c.get("transform") or {}, t, W, H, t_us), len(items), c, i, t, None))
        solids = []                                          # [(depth, Part, its corners in the camera's axes, its own pass or None)]
        flat_solids = set()                                  # (item numbers of the solids with effects or a mask: drawn as one layer each, by depth)
        for it in [it for it in items if mesh3d.on(it[2], it[4])]:
            c, t = it[2], it[4]
            if project.visual_effects(c, True) or self.clip_mask(c, t):
                flat_solids.add(it[1])                       # (stays in items: put in the picture with the planes, far to near)
                continue
            items.remove(it)
            try:
                part = self.solid_part(c, t, W, H, fps)
            except Exception as exc:
                self.missed(c, exc)
                continue
            if part is not None:
                own = {"c": c, "times": project.shutter_times(c, t_us, fps), "dof": self.solid_dof(cam, c, t, W, H, t_us)}
                solids.append((-it[0], part, part.corners(cam, W, H, t_us), own if own["times"] or own["dof"] >= 0.25 else None))
        rig = self.level_lights(tracks, W, H, fps, t_us)
        maps, held = None, {}                                # 投射陰影: the maps, and the layers of the planes drawn already for them
        if rig and rig["shadows"]:
            maps = self.shadow_maps(rig, cam, [it for it in items if it[1] not in flat_solids], solids, base, tgt, W, H, fps, t_us, ppu, held)
        planes = {-it[0] for it in items if it[2]["type"] != "filter" and not project.has_particles(it[2])}
        for d, _part, corners, _own in solids:                     # (a solid's own stretch of depth cuts a system's into more)
            planes |= {float(corners[:, 2].min()) / (H / 2.0), d, float(corners[:, 2].max()) / (H / 2.0)}
        planes = sorted(planes)
        if planes and len(planes) <= MAX_SLICES - 1:           # (particles between planes: the system is drawn again for each stretch of depth between them, in its place in the order)
            cuts, out = [-1e30] + planes + [1e30], []
            for it in items:
                if it[2]["type"] == "filter" or not project.has_particles(it[2]):
                    out.append(it)
                    continue
                for j in range(len(cuts) - 1):
                    lo, hi = cuts[j], cuts[j + 1]
                    mid = lo + 1.0 if hi > 1e29 else hi - 1.0 if lo < -1e29 else (lo + hi) / 2.0     # (the open ends: just past the plane)
                    out.append((-mid, it[1] + j * 1e-3, it[2], it[3], it[4], (lo * H / 2.0, hi * H / 2.0)))
            items = out
        inv_base, _ = base.inverted()
        # the solids that are simply drawn over what is behind them share one pass (they cut through each other); the others, far first,
        # each have their own
        solids.sort(key=lambda sd: -sd[0])
        simple = lambda sd: sd[1].opacity >= 0.999 and sd[1].blend == 0 and sd[3] is None
        solid_groups = [[sd for sd in solids if simple(sd)]]
        solid_groups += [[sd] for sd in solids if not simple(sd)]      # (faded, blended, blurred: a pass of its own)
        surfaces = []                                        # of the planes drawn so far, in the order they were

        def solid_pass(ahead):
            """What of the solids is behind plane `ahead` (None: what is left) and was not drawn before it."""
            all_ = surfaces + ([ahead] if ahead is not None else [])
            for group in solid_groups:
                parts = [sd[1] for sd in group if mesh3d.needed(sd[2], all_, len(surfaces))]
                if parts:
                    self.gl_solids(tgt, base, cam, parts, W, H, t_us, all_, len(surfaces), rig, maps, own=group[0][3], fps=fps, ppu=ppu)
        finished = False
        for _d, _n, c, i, t, zr in sorted(items, key=lambda it: it[:2]):
            try:
                if c["type"] == "filter":
                    if solids and not finished:              # (filters work on the finished picture)
                        finished = True
                        solid_pass(None)
                    self.gl_filter_clip(tgt, base, c, W, H, fps, t_us, ppu, tracks[:i])
                    continue
                q, d = camera.plane(cam, c.get("transform") or {}, t, W, H, t_us)
                if d <= camera.NEAR:
                    continue
                if _n in flat_solids:                        # (a solid with effects or a mask: one layer at its depth)
                    if solids:
                        here = (0.0, 0.0, 1.0, max(0.0, -_d * H / 2.0))
                        solid_pass(here)
                        surfaces.append(here)
                    self.gl_flat_solid(tgt, base, cam, c, t, q, W, H, fps, t_us, ppu, rig, maps)
                    continue
                if solids:
                    if zr:                                   # (a stretch of a particle system's depth: as a plane facing the camera in its middle)
                        here = (0.0, 0.0, 1.0, max(0.0, -_d * H / 2.0))
                    else:
                        here = mesh3d.surface(camera.scene_matrix(cam, c.get("transform") or {}, t, W, H, t_us)[0])
                    solid_pass(here)
                    surfaces.append(here)
                drawn = held.pop(_n, None)
                lay = drawn or gl.layer(tgt.w, tgt.h)
                try:
                    if drawn is None:
                        lay.fbo.clear(0.0, 0.0, 0.0, 0.0)
                    blend = BLEND_INDEX.get(curves.value(c.get("blend", "normal"), t), 0)
                    if project.has_particles(c):          # (its particles are drawn through the camera one by one, not the picture as a plane)
                        gl.fx.scene = camera.scene_matrix(cam, c.get("transform") or {}, t, W, H, t_us) + (zr or (-1e30, 1e30))
                        try:
                            self.gl_clip(lay, base, camera.deepfocus(cam, c, t, W, H, t_us), W, H, fps, t_us, ppu)
                        finally:
                            gl.fx.scene = None
                        gl.draw_layer(tgt, lay, blend=blend)
                    else:
                        if drawn is None:
                            self.gl_clip(lay, base, camera.deepfocus(cam, c, t, W, H, t_us), W, H, fps, t_us, ppu)
                        shown = lay
                        if maps is not None and lights.shaded(c, "receive", t):
                            shown = self.shadowed_plane(maps, lay, inv_base, c, t, W, H, _n + 1)
                        try:
                            gl.draw_plane(tgt, shown, inv_base * q * base, blend)
                        finally:
                            if shown is not lay:
                                gl.release(shown)
                finally:
                    gl.release(lay)
            except fx.FilterError as exc:
                self.missed(c, exc)
            except Exception as exc:
                self.missed(c, exc)
        if solids and not finished:
            try:
                solid_pass(None)
            except Exception as exc:
                self.errors.append(tr("立體: {exc}").format(exc=exc))
        for lay in held.values():                            # (planes behind the camera: drawn for their shadows only)
            gl.release(lay)

    def shadow_maps(self, rig, cam, items, solids, base, tgt, W, H, fps, t_us, ppu, held):
        """The shadows.Maps of a scene built for this frame, or None when nothing casts. The planes that cast are drawn for it, each on a
        layer of its own, which is left in held {item's number: layer} to be put in the picture later."""
        gl = self.gl
        inv_base, _ = base.inverted()
        casting = []
        for _d, n, c, _i, t, _zr in items:
            if c["type"] == "filter" or project.has_particles(c) or not lights.shaded(c, "cast", t):
                continue
            lay = gl.layer(tgt.w, tgt.h)
            try:
                lay.fbo.clear(0.0, 0.0, 0.0, 0.0)
                self.gl_clip(lay, base, camera.deepfocus(cam, c, t, W, H, t_us), W, H, fps, t_us, ppu)
            except Exception:
                gl.release(lay)                      # (drawn again in its turn, where what is wrong with it is told)
                continue
            held[n] = lay
            corners = [(0.0, 0.0), (lay.w, 0.0), (lay.w, lay.h), (0.0, lay.h)]
            flat = [inv_base.map(QPointF(x, y)) for x, y in corners]
            world = np.array(camera.world_of(c.get("transform") or {}, t, W, H, [(p.x() - W / 2.0, p.y() - H / 2.0) for p in flat]))
            casting.append((n + 1, world, [(x / lay.w, y / lay.h) for x, y in corners], lay.tex))
        try:
            if gl.shadows is None:
                gl.shadows = shadows.Maps(gl.mgl, gl.ctx)
            built = gl.shadows.build(rig["shadows"], [sd[1] for sd in solids if sd[1].cast and sd[1].opacity >= 0.5], casting)
        except Exception as exc:
            self.errors.append(tr("陰影：{exc}").format(exc=exc))
            return None
        return gl.shadows if built else None

    def shadowed_plane(self, maps, lay, inv_base, c, t, W, H, number):
        """A new layer: the plane's layer lay (clip c drawn flat) with the shadows that fall on it."""
        out = self.gl.layer(lay.w, lay.h)
        tf = c.get("transform") or {}
        origin, right, down = camera.world_of(tf, t, W, H, [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)])
        to_canvas = inv_base * QTransform.fromTranslate(-W / 2.0, -H / 2.0)
        try:
            maps.receive(out.fbo, lay.tex, lay.w, lay.h, mat3(to_canvas), origin, right - origin, down - origin, number)
        except Exception:
            self.gl.release(out)
            raise
        return out

    def level_lights(self, tracks, W, H, fps, t_us):
        """What the 燈光 objects playing in the level light it with (lights.rig), or None for none."""
        found = []
        for track in reversed(tracks):
            if track["kind"] == "audio" or not project.visible(track, self.level):
                continue
            now = [propexpr.at(c, t_us - c["start_us"], self.names) for c in render.clips_at(track["clips"], t_us, fps) if lights.is_clip(c)]
            found += [lights.read(c, project.stepped(c, t_us - c["start_us"]), W, H) for c in now]
        return lights.rig(found, H)

    def solid_part(self, c, t, W, H, fps):
        """The mesh3d.Part of a solid of a scene at clip time t (mesh.py): the letters of a 立體 text or a shape pushed out, or a basic
        solid - or None when there is nothing of it to see. Its mask and effects, and the flat picture's outline, shadow and background,
        are not drawn."""
        tf = c.get("transform") or {}
        opacity = min(1.0, max(0.0, curves.value(tf.get("opacity", 1.0), t)))
        if opacity <= 0:
            return None
        k = H / 1080.0
        skins, unmapped = None, set()
        depth, bevel = mesh3d.setting(c, "depth", t) * k, mesh3d.setting(c, "bevel", t) * k
        grown = 1.0
        if c["type"] == "text":
            tx = c["text"]
            size = tx.get("size", 5.0)
            if curves.is_animated(size) and not any(curves.is_animated(tx.get(f)) for f in TEXT_FIELDS if f != "size"):
                ref = curves.max_abs(size) or 1.0                  # (a growing text is one mesh made bigger, not a mesh a frame)
                spec = textvars.clip_spec(c, t, TEXT_FIELDS, fps)
                spec["size"] = ref
                grown = curves.value(size, t) / ref
            else:
                spec = textvars.clip_spec(c, t, TEXT_FIELDS, fps)
            data = mesh.text_mesh(spec, H, depth, bevel)
        else:                                                       # (an asset's sizes are canvas px, as its picture's)
            q = assets.at(c["asset"], t)
            kind = mesh3d.primitive(c)
            if kind:
                rgba = assets.to_rgba(q.get("color"))
                opacity *= rgba[3]
                if kind == mesh3d.MODEL:
                    try:
                        data, ranges = models.mesh((c.get("solid") or {}).get("model") or "", q["w"], q["h"], max(depth, 1.0), rgba)
                    except models.ModelError as exc:
                        raise upright.NotRead((c.get("solid") or {}).get("model") or "", str(exc)) from exc
                    skins = [mesh3d.Skin(first, count, self.still_texture(p["texture"]), mesh3d.OWN_UV if p["texture"] is not None else 0,
                                         cutoff=p["cutoff"], metallic=p["metallic"], roughness=p["roughness"])
                             for first, count, p in ranges]
                    unmapped = {first for first, _count, p in ranges if not p.get("uv")}    # (no UVs: a picture goes on as on a box)
                else:
                    data = mesh.primitive_mesh(kind, q["w"], q["h"], depth, bevel, rgba)
            else:
                data = mesh.shape_mesh(q, depth, bevel)
        if not len(data) or opacity <= 0:
            return None
        put = self.surface_picture(c, t)
        if put is not None:                                       # 表面圖片: on the whole solid, in place of a model's textures
            texture, shape = put
            wrap = mesh3d.WRAPS.get(mesh3d.primitive(c), mesh3d.FRONT)
            skins = [mesh3d.Skin(0, len(data), texture, wrap, over=True, shape=shape)] if skins is None else \
                [mesh3d.Skin(s.first, s.count, texture, mesh3d.WRAPS["cube"] if s.first in unmapped else wrap, over=True, shape=shape,
                             metallic=s.metallic, roughness=s.roughness) for s in skins]
        part = mesh3d.Part(data, tf, t, W, H, grown, curves.on((c.get("solid") or {}).get("advanced"), t),
                           min(1.0, max(0.0, mesh3d.setting(c, "metallic", t))), min(1.0, max(0.0, mesh3d.setting(c, "roughness", t))),
                           opacity, BLEND_INDEX.get(curves.value(c.get("blend", "normal"), t), 0), skins)
        part.cast, part.receive = lights.shaded(c, "cast", t), lights.shaded(c, "receive", t)
        return part

    def still_texture(self, img):
        """What gives a mesh3d.Skin the texture of QImage img (None: no picture)."""
        return None if img is None else lambda: self.gl.picture(img, mipmap=True)

    def surface_picture(self, c, t):
        """(what gives its texture, width / height) of the picture or video on the surface of solid clip c at clip time t (a video
        starts with the clip and comes round again), or None."""
        held = c.get("solid") or {}
        path, info = held.get("surface"), held.get("surface_info") or {}
        if not path:
            return None
        w, h = max(info.get("width") or 1, 1), max(info.get("height") or 1, 1)
        k = min(1.0, SURFACE_PX / max(w, h))
        size = (max(2, round(w * k)), max(2, round(h * k)))
        if info.get("kind") == "video":
            long_ = info.get("duration_us") or 0
            pic = self.video_frame(upright.picture(held, path), int(t % long_) if long_ > 0 else int(t), *size) if self.video_frame else None
            if pic is None or pic.isNull():
                return None
            if isinstance(pic, videoreader.YuvImage):          # (its colours are made now: the solid asks for the texture in the middle of drawing)
                held = self.gl.frame_texture(pic)
                return (lambda: held), pic.width() / max(pic.height(), 1)
            return (lambda: self.gl.frame_texture(pic)), pic.width() / max(pic.height(), 1)
        try:
            pic = self.image(upright.picture(held, path), *size)
        except upright.NotRead:
            raise
        except Exception as exc:
            self.errors.append(tr("表面圖片：{exc}").format(exc=exc))
            return None
        if pic is None or pic.isNull():
            self.errors.append(tr("表面圖片讀不到：{v}").format(v=os.path.basename(path)))
            return None
        return self.still_texture(pic), pic.width() / max(pic.height(), 1)

    def gl_solids(self, tgt, base, cam, parts, W, H, t_us, surfaces, current, rig=None, maps=None, own=None, fps=30.0, ppu=1.0):
        """One pass of mesh3d.Drawer.draw over parts, put on tgt (parts sharing a pass are put on it as the first is). own: a solid that
        has a pass of its own for its 動態模糊 (drawn at each of own["times"] and averaged) or 景深 (the pass blurred by own["dof"] px) -
        still cut by the planes as the others are."""
        gl = self.gl
        if gl.solids is None:
            gl.solids = mesh3d.Drawer(gl.mgl, gl.ctx)
        if own is None:
            lay = gl.layer(tgt.w, tgt.h)
            gl.solids.draw(lay.fbo, lay.w, lay.h, parts, cam, W, H, base, t_us, surfaces, current, rig, maps)
        else:
            lay = self.solid_layer(tgt, base, cam, own["c"], parts[0], own["times"], W, H, fps, t_us, surfaces, current, rig, maps)
        try:
            if own is not None and own["dof"] >= 0.25:
                lay = self._swap(lay, self.gl_effects([self.dof_effect(own["dof"])], lay, 0, own["c"]["duration_us"], fps, base, (W, H), ppu))
            gl.draw_layer(tgt, lay, opacity=parts[0].opacity, blend=parts[0].blend)
        finally:
            gl.release(lay)

    def _swap(self, lay, out):
        """out (what effects made of lay) in place of lay, which is given back when it is not out."""
        if out is not lay:
            self.gl.release(lay)
        return out

    @staticmethod
    def dof_effect(r):
        e = fx.new_effect("builtin:blur", "~dof")
        e["params"].update(radius=r, link_xy=True)
        return e

    @staticmethod
    def solid_dof(cam, c, t, W, H, tc):
        """景深 of a solid: the blur radius (picture px) its distance from the focus gives it - as camera.blur's, on the picture itself."""
        tf = c.get("transform") or {}
        d = camera.depth(cam, tf, t, W, H, tc)
        if d <= camera.NEAR:
            return 0.0
        f = camera._pose(cam, tc, W, H)[0]
        return camera.blur(cam, tf, t, W, H, tc) * (f / (H / 2.0) / d)

    def solid_layer(self, tgt, base, cam, c, part, times, W, H, fps, t_us, surfaces=(), current=0, rig=None, maps=None):
        """A layer the size of tgt with solid c drawn on it (part: as it is now), cut by surfaces as mesh3d.Drawer.draw does; with times
        (動態模糊) drawn as it is at each and averaged in 16-bit floats."""
        gl = self.gl
        if gl.solids is None:
            gl.solids = mesh3d.Drawer(gl.mgl, gl.ctx)
        if not times:
            lay = gl.layer(tgt.w, tgt.h)
            gl.solids.draw(lay.fbo, lay.w, lay.h, [part], cam, W, H, base, t_us, surfaces, current, rig, maps)
            return lay
        acc = gl.layer(tgt.w, tgt.h, dtype="f2")
        one = gl.layer(tgt.w, tgt.h)
        try:
            for u in times:
                at = propexpr.at(c, u - c["start_us"], self.names)
                got = self.solid_part(at, project.stepped(at, u - c["start_us"]), W, H, fps)
                if got is None:
                    continue
                one.fbo.clear(0.0, 0.0, 0.0, 0.0)
                gl.solids.draw(one.fbo, one.w, one.h, [got], cam, W, H, base, t_us, surfaces, current, rig, maps)
                gl.draw_layer(acc, one, 1.0 / len(times), add=True)
        finally:
            gl.release(one)
        return acc

    def gl_flat_solid(self, tgt, base, cam, c, t, q, W, H, fps, t_us, ppu, rig=None, maps=None):
        """A solid with effects or a mask: drawn whole on a layer of its own (averaged over its shutter for 動態模糊), its effects (and the
        景深 blur last) worked on that picture, and put on tgt through its mask - as one layer at its depth, not cut by the planes by the pixel.
        Its effects and mask see the clip as the plane through its middle puts it (q: camera.plane's), straightened out round its middle."""
        gl = self.gl
        part = self.solid_part(c, t, W, H, fps)
        if part is None:
            return
        tf = c.get("transform") or {}
        sx = curves.value(tf.get("scale", 1.0), t)
        sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
        m = QTransform().scale(sx * (-1 if curves.on(tf.get("flip_h"), t) else 1), sy * (-1 if curves.on(tf.get("flip_v"), t) else 1)) \
            * QTransform().translate(W / 2.0, H / 2.0) * q
        o, ax, ay = m.map(QPointF(0, 0)), m.map(QPointF(1, 0)), m.map(QPointF(0, 1))
        world = QTransform(ax.x() - o.x(), ax.y() - o.y(), ay.x() - o.x(), ay.y() - o.y(), o.x(), o.y()) * base
        inv, ok = world.inverted()
        if not ok:
            return
        if c["type"] == "text":
            disp = textlayout.frame_size(textvars.clip_spec(c, t, TEXT_FIELDS, fps), H)
        else:
            disp = project.picture_size(c, W, H, t=t)
        effects = project.visual_effects(c, True)
        r = self.solid_dof(cam, c, t, W, H, t_us)
        if r >= 0.25:
            effects = effects + [self.dof_effect(r)]
        lay = self.solid_layer(tgt, base, cam, c, part, project.shutter_times(c, t_us, fps), W, H, fps, t_us, rig=rig, maps=maps)
        mask = self.clip_mask(c, t)
        matte = self.gl_matte(mask, t, disp, world, fps)
        try:
            if effects:
                lay = self._swap(lay, self.gl_effects(effects, lay, t, c["duration_us"], fps, world, disp, ppu, start=c["start_us"]))
            gl.matte = matte and matte[0].tex
            gl.draw_layer(tgt, lay, part.opacity, mask, t, disp, inv, part.blend)
        finally:
            gl.matte = None
            if matte and matte[1]:
                gl.release(matte[0])
            gl.release(lay)

    def gl_blurred(self, tgt, base, c, times, W, H, fps, ppu):
        """動態模糊 (as render.draw_blurred): clip c drawn as it is at each of times on a clear
        layer, added up at 1 / n each in 16-bit floats, and that put on tgt in its blend mode."""
        gl = self.gl
        plain = dict(c, blend="normal")
        acc = gl.layer(tgt.w, tgt.h, dtype="f2")
        one = gl.layer(tgt.w, tgt.h)
        try:
            for u in times:
                one.fbo.clear(0.0, 0.0, 0.0, 0.0)
                self.gl_clip(one, base, propexpr.at(plain, u - c["start_us"], self.names), W, H, fps, u, ppu)
                gl.draw_layer(acc, one, 1.0 / len(times), add=True)
            t = project.stepped(c, times[len(times) // 2] - c["start_us"])
            gl.draw_layer(tgt, acc, blend=BLEND_INDEX.get(curves.value(c.get("blend", "normal"), t), 0))
        finally:
            gl.release(one)
            gl.release(acc)

    def gl_ghosts(self, tgt, base, c, g, W, H, fps, t_us, ppu):
        """殘影 / 軌跡 (as render.draw_ghosts): clip c drawn at each of the plan g's times on a clear layer - faded, tinted by
        filters/_ghost_tint.glsl, grown - put together on one layer (ghosts.order), and that put on tgt in its blend mode."""
        gl = self.gl
        plain = dict(c, blend="normal")
        acc = gl.layer(tgt.w, tgt.h)
        one = gl.layer(tgt.w, tgt.h)
        tinted = None
        try:
            for u, alpha, tint, k, blend in ghosts.order(g):
                u = t_us if u is None else u
                one.fbo.clear(0.0, 0.0, 0.0, 0.0)
                q = propexpr.at(plain, u - c["start_us"], self.names)
                self.gl_clip(one, base, ghosts.scaled(q, u - c["start_us"], k), W, H, fps, u, ppu)
                src = one
                if tint > 0:
                    if tinted is None:
                        tinted = gl.layer(tgt.w, tgt.h)
                    d = fx.get(ghosts.TINT)
                    vals = {"tint": tuple(float(x) for x in g["tint"]), "amount": float(tint)}
                    gl.fx.run_tex(d, vals, one.tex, tgt.w, tgt.h, dest=(tinted.tex, tinted.fbo))
                    src = tinted
                gl.draw_layer(acc, src, alpha, blend=BLEND_INDEX.get(blend, 0))
            t = project.stepped(c, t_us - c["start_us"])
            gl.draw_layer(tgt, acc, blend=BLEND_INDEX.get(curves.value(c.get("blend", "normal"), t), 0))
        finally:
            for lay in (one, acc, tinted):
                if lay is not None:
                    gl.release(lay)

    def gl_denoised(self, tgt, base, c, times, strength, W, H, fps, ppu):
        """時間降噪 (as render.draw_denoised): clip c drawn at each of times (this frame first) on a clear layer, merged by
        filters/_temporal_merge.glsl and put on tgt in its blend mode."""
        gl = self.gl
        plain = dict(c, blend="normal")

        def draw(u):
            one = gl.layer(tgt.w, tgt.h)
            try:
                self.gl_clip(one, base, propexpr.at(plain, u - c["start_us"], self.names), W, H, fps, u, ppu)
            except BaseException:
                gl.release(one)
                raise
            return one
        place = ("gl", id(gl), tgt.w, tgt.h, base.m11(), base.m12(), base.m21(), base.m22(), base.dx(), base.dy(), W, H, ppu)
        layers = self.quiet_layers(c, times[:7], place, draw, gl.release)        # (kept for the next frame: not given back here)
        out = gl.layer(tgt.w, tgt.h)
        try:
            d = fx.get("builtin:_temporal_merge")
            vals = {q.name: fx.uniform_value(q, strength if q.name == "strength" else None, 0) for q in d.params}
            out.fbo.clear(0.0, 0.0, 0.0, 0.0)
            gl.fx.run_tex(d, vals, layers[0].tex, tgt.w, tgt.h, inputs={f"f{k}": lay.tex for k, lay in enumerate(layers[1:], 1)},
                          dest=(out.tex, out.fbo))
            t = project.stepped(c, times[0] - c["start_us"])
            gl.draw_layer(tgt, out, blend=BLEND_INDEX.get(curves.value(c.get("blend", "normal"), t), 0))
        finally:
            gl.release(out)

    def file_texture(self, path, w, h, once):
        """(texture, straight alpha, what picture it is) of picture file path for w x h px. It is known by its name and level, not by the
        decoded picture: that is let go when the pictures' memory is full, and the texture was not found again then - a frame of
        sixty photos decoded and sent every one of them anew, every frame, and the ones sent before stayed too. once: textures
        that do not fit on the card (TEX_MOST_BYTES) are added there, for the caller to let go of when it has drawn.
        (A JPEG's smaller level read from the file and one made from a bigger level differ by a few shades, and have the same key:
        which of them is drawn depended on what was in memory before too.)"""
        gl = self.gl
        key, mips = self.file_key(path, w, h), self.images.get(path)
        if key in gl.textures and mips is None and gl.tex_frame[key][0] < gl.frame_no - 1 \
                and upright.stamp(upright.path_of(path)) != key[3]:
            del self.file_sizes[path]                    # (not drawn for a while, and replaced by another file since: read again)
            key = None
        hit = gl.kept(key) if key is not None else None
        if hit is not None:
            if mips is not None:
                if key[2] in mips.levels:                # (the level drawn is in use as well: another size is quickly made from it)
                    self.images[path] = self.images.pop(path)
                    self.images_now.add(path)
                    mips.used[key[2]] = self.images_frame
                if self.images_bytes[0] > render.IMAGE_CACHE_BYTES:
                    self.fit_images()
            return (*hit, key)
        pic = self.image(path, w, h)
        levels, key = self.images.get(path), self.file_key(path, w, h)
        if key is None or (levels is not None and levels.levels.get(levels.level_for(w, h)) is not pic):
            return (*gl.picture(pic, mipmap=True), pic.cacheKey())       # (it cannot be read, or is a smaller level for now: by the picture itself)
        hit = gl.picture(pic, mipmap=True, key=key)
        if self.images_bytes[0] > render.IMAGE_CACHE_BYTES * render.IMAGES_OVER:
            self.let_go(path)                            # (the card has it. Not sooner: fit_images keeps what a frame draws up to there)
        if gl.tex_bytes > TEX_MOST_BYTES:
            once.append(key)
        return (*hit, key)

    def file_key(self, path, w, h):
        """What the texture of picture file path for w x h px is kept under, or None (not read yet, or not to be read)."""
        got = self.file_sizes.get(path)
        return None if got is None else ("file", path, render.level_for(got[0], w, h), got[1])

    def has_picture(self, path, w, h):
        return path in self.images or self.file_key(path, w, h) in self.gl.textures

    def gl_clip(self, tgt, base, c, W, H, fps, t_us, ppu):
        once = []                                       # (file_texture)
        try:
            self._gl_clip(tgt, base, c, W, H, fps, t_us, ppu, once)
        finally:
            for key in once:
                self.gl.let_go(key)

    def _gl_clip(self, tgt, base, c, W, H, fps, t_us, ppu, once):
        gl = self.gl
        tf = c.get("transform") or {}
        t = project.stepped(c, t_us - c["start_us"])           # (降低幀數: in steps)
        v = lambda k, d: curves.value(tf.get(k, d), t)
        opacity = min(1.0, max(0.0, v("opacity", 1.0)))
        backdrop, hide = project.backdrop_of(c)
        if opacity <= 0 and not (backdrop and c.get("asset")):    # (a shape's 套用至背景: not faded by it)
            return
        sx = v("scale", 1.0)
        sy = curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t)
        local = QTransform()
        local.translate(*project.centre_px(project.placed_tf(c, t, W, H), t, W, H))   # (中心點: about its pivot)
        local.rotate(v("rotation", 0.0))
        local.scale(sx * (-1 if curves.on(tf.get("flip_h"), t) else 1), sy * (-1 if curves.on(tf.get("flip_v"), t) else 1))
        world = local * base
        inv, ok = world.inverted()
        if not ok:
            return
        kind = c["type"]
        held = None                                     # a layer to give back when done
        shape = None                                    # (texture, straight) 套用至背景 covers, when not tex's
        made_of = None                                  # the cacheKey of the picture tex was made from, when it is one that stays (see looks_of)
        tint = None                                     # (fill, outline) colours a coverage picture is drawn in (Renderer.tint_of)
        if kind == "text":
            tx = c["text"]
            size = tx.get("size", 5.0)
            animated = any(curves.is_animated(tx.get(k)) for k in TEXT_FIELDS if k != "size") or textvars.animated(tx) or (
                textlayout.boxed(tx) and curves.is_animated(size))      # (a 文字框 does not grow with the words)
            if animated:
                spec, k_size = textvars.clip_spec(c, t, TEXT_FIELDS, fps), 1.0
            else:
                ref = curves.max_abs(size) or 1.0
                spec = textvars.clip_spec(c, t, TEXT_FIELDS, fps)
                spec["size"] = ref
                k_size = curves.value(size, t) / ref
            em_unit = (curves.value(spec.get("size", 5.0), 0) or 1.0) * textlayout.PX_PER_FONT_UNIT * H / 1080
            rs = quantize(max(max(abs(sx), abs(sy)) * k_size * ppu, 1.0 / em_unit))
            pic, bw, bh, rect = self.text_rects(spec, rs, H, k_size)
            got = self.pathfx_text(c, spec, k_size, bw, bh, bw * abs(sx) * ppu, t, fps, (W, H, ppu))
            if got:
                pic, rect = got
            tex, straight = gl.picture(pic)
            made_of = pic.cacheKey()
            disp = self.text_disp(spec, H, (bw, bh), k_size)
        elif kind in ("image", "video"):
            m = c["media"]
            bw, bh = project.picture_size(c, W, H, t=t)
            tw, th = bw * abs(sx) * ppu, bh * abs(sy) * ppu
            rect = QRectF(-bw / 2, -bh / 2, bw, bh)
            tinted = self.tint_of(c, t) if TINT and self.trust and c.get("asset") and not backdrop else None
            if tinted:                               # a shape whose colours alone have keyframes: one picture of it, coloured here
                q, fill, line = tinted
                pic = self.tint_picture(q, tw, th)
                rect = render.asset_rect(q, bw, bh)
                tex, straight = gl.picture(pic, mipmap=True)[0], False
                tint = (self.tint_colour(fill), self.tint_colour(line or "#000000", True))
                made_of = (pic.cacheKey(), fill, line)
            elif c.get("asset"):                     # drawn from its parameters at t
                q = self.asset_at(c["asset"], t)
                if q.get("family") == "empty" and not backdrop and not (self.editing and c["id"] in self.selected):
                    return                           # 空物體: nothing to see (see render.py)
                pic = self.asset(q, tw, th, flat=True)
                rect = render.asset_rect(q, bw, bh)
                got = self.pathfx_asset(c, q, bw, bh, tw, th, t, fps, (W, H, ppu))
                if got:
                    pic, rect = got
                tex, straight = gl.picture(pic, mipmap=True)
                made_of = pic.cacheKey()
                if backdrop:                             # where it is, not its colours' alpha
                    shape = gl.picture(self.asset(assets.cover(q), tw, th, flat=True), mipmap=True)
            elif c.get("viz"):                       # drawn from the sound at t (viz.py)
                tex, straight = gl.picture(self.viz_picture(c, t, tw, th))
            elif c.get("obs"):                       # what OBS shows now (livepicture.py)
                tex, straight, pic = gl.live_texture(c, tw)
                rect = livepicture.fitted(rect, pic)
            elif self.lost(m):                       # (its file is not there)
                pic = self.lost_picture(tw, th)
                tex, straight = gl.picture(pic, mipmap=True)
                made_of = pic.cacheKey()
            elif kind == "image":
                pl = c.get("place") or {}
                size = tw * pl.get("w", 1.0), th * pl.get("h", 1.0)
                if render.svgimage.is_svg(m["path"]):
                    pic = self.image(upright.picture(m, m["path"]), *size)
                    got = self.pathfx_svg(c, m["path"], bw, bh, tw, t, fps, (W, H, ppu))
                    if got:
                        pic, rect = got
                    tex, straight = gl.picture(pic, mipmap=True)
                    made_of = pic.cacheKey()
                else:
                    tex, straight, made_of = self.file_texture(upright.picture(m, m["path"]), *size, once)
            else:
                pic = self.clip_video(c, upright.picture(m, m["path"]), t, max(1, round(tw)), max(1, round(th)))
                if pic is None:
                    return
                tex, straight = gl.frame_texture(pic)
            rect = render.placed(rect, c.get("place"), bw, bh)
        elif kind in ("compound", "group"):
            dur = self.clip_dur or c.get("duration_us")        # (the outermost clip: its LFOs fade out at its end)
            comp = components.content(c, t, dur, names=self.names) if kind == "compound" else render.group_content(c, W, H, project.source_time(c, t), fps, self.names)
            if kind == "compound" and camera.on(c.get("camera"), project.source_time(c, t)):          # 攝影機 (camera.py): the clip's own
                comp = dict(comp, camera=c["camera"])
            cw, ch = comp["width"], comp["height"]
            fw0, fh0 = comp.get("fit_as") or (cw, ch)     # (a component an auto layout made bigger: at the scale of its own size)
            fit = min(W / fw0, H / fh0)
            bw, bh = cw * fit, ch * fit
            room = None if backdrop else render.room_round(c, project.visual_effects(c, True), t, world, (bw, bh), tgt.w, tgt.h, ppu, self.frame)
            k = fit * max(abs(sx), abs(sy), 0.01) * ppu       # layer px per compound unit
            straight = False
            if kind == "group" and curves.value(c.get("blend", "normal"), t) == "pass_through" \
                    and not project.visual_effects(c, True):    # (effects need a layer of its own)
                to_clip = QTransform(fit, 0, 0, fit, -bw / 2, -bh / 2)
                self.gl_through(tgt, c, comp, to_clip * world, t, fps, k, opacity, (bw, bh), world, inv)
                return
            if FLAT and self.trust and opacity >= 1 and not backdrop and c.get("blend", "normal") == "normal" and not c.get("effects") \
                    and not camera.on(c.get("camera")) and not comp.get("static") and not project.static_live(c) \
                    and self.clip_mask(c, t) is None and not project.corner_radii(c, t, (bw, bh), H) and not self.matte_preview:
                # (Only in the preview - a view never written into: where see-through clips overlap, one rounding less is a level
                #  of 255 here and there, and an export stays what it was to the last bit.)
                # A plain compound or group whose content only lies over what is under it, landing on the target's own px
                # and (a compound, which cuts at its canvas) covering all of it: its clips are drawn straight on the target.
                # Over is over, on a layer of its own first or not - and the layer was one more picture of the target's
                # size to clear, draw into and lay down (a mask made of ten such compounds: ten of them for each mask).
                to_dev = QTransform(fit, 0, 0, fit, -bw / 2, -bh / 2) * world
                inner_t = project.source_time(c, t)
                if aligned(to_dev) and (kind == "group" or to_dev.mapRect(QRectF(0, 0, cw, ch)).contains(QRectF(0, 0, tgt.w, tgt.h))) \
                        and self.flat_content(comp, inner_t, fps):
                    outer_dur, self.clip_dur = self.clip_dur, dur
                    try:
                        self.gl_content(tgt, to_dev, comp, cw, ch, fps, inner_t, k, through=True)
                    finally:
                        self.clip_dur = outer_dur
                    return
            through = kind == "compound" and project.passes_through(c)    # (效果穿透, as render.py)
            live = project.static_live(c)                     # (static_live: drawn afresh at its own time, as a compound)
            if comp.get("static") and not through and not live and not camera.on(comp.get("camera")) and not camera.has_clips(comp["tracks"]):
                tex = self.gl_still(comp, k, fps).tex
                rect = QRectF(-bw / 2, -bh / 2, bw, bh)
            else:
                # only the part that lands on the target (as render.py)
                full = QRectF(-bw / 2, -bh / 2, bw, bh)
                pad = 2 * fit / k
                vis = inv.mapRect(QRectF(-room[0], -room[1], tgt.w + room[0] + room[2], tgt.h + room[1] + room[3]) if room else
                                  QRectF(0, 0, tgt.w, tgt.h)).adjusted(-pad, -pad, pad, pad)
                if kind != "group":                      # (a group does not cut its clips at the canvas: render.py)
                    vis = vis.intersected(full)
                if vis.isEmpty():
                    return
                shown = vis
                whole = False
                if live and not through:                 # 讀取時間: the whole picture is drawn (a 滾動 loops over all of it), the effects only work out the part that shows
                    vis = full
                elif not through and project.visual_effects(c, True):    # its own effects (a blur, a distortion...) work on the whole object: its edge is the object's, not the canvas's
                    vis = full.united(vis)
                    whole = True
                lw, lh = vis.width() / fit * k, vis.height() / fit * k
                cap = MAX_LAYER
                if vis is full or whole:
                    try:
                        cap = max(MAX_LAYER, int(gl.ctx.info["GL_MAX_TEXTURE_SIZE"]))
                    except Exception:
                        pass
                if max(lw, lh) > cap:
                    k *= cap / max(lw, lh)
                    lw, lh = vis.width() / fit * k, vis.height() / fit * k
                held = gl.layer(max(1, math.ceil(lw)), max(1, math.ceil(lh)))
                inside = project.source_time(c, t) if kind == "group" else 0 if comp.get("static") and not live else project.source_time(c, t)
                if INK and not through and not self.matte_preview and self.inked_content(comp, inside, fps):
                    held.ink = NO_INK                    # (where its clips are drawn is kept count of: only that much of the layer is drawn down)
                inner = QTransform()
                inner.scale(k, k)
                inner.translate(-(vis.left() + bw / 2) / fit, -(vis.top() + bh / 2) / fit)
                outer, under, outer_dur = self.outer, None, self.clip_dur
                self.clip_dur = dur
                if through:                              # what is under it now, mapped into the layer
                    snap = gl.layer(tgt.w, tgt.h)
                    gl.ctx.copy_framebuffer(snap.tex, tgt.fbo)
                    seen = self.gl_seen(tgt, snap)
                    under = gl.layer(held.w, held.h)
                    gl.draw(under, seen.tex, False, QRectF(0, 0, tgt.w, tgt.h),
                            inv * QTransform.fromTranslate(-vis.left(), -vis.top()) * QTransform.fromScale(k / fit, k / fit))
                    if seen is not snap:
                        gl.release(seen)
                    gl.release(snap)
                    self.outer = (held, under)
                window, self.window = self.window, None

                def reach(rect):                         # (vis, were only rect of tgt drawn)
                    own = inv.mapRect(rect).adjusted(-pad, -pad, pad, pad)
                    if kind != "group":
                        own = own.intersected(full)
                    return own if own.isEmpty() else full if vis is full else full.united(own) if whole else own
                frame, self.frame = self.frame, render.frame_in(((tgt.w, tgt.h), QRectF(0, 0, tgt.w, tgt.h)) if room and self.frame is None else self.frame,
                                                                tgt.w, tgt.h, reach, vis, k / fit)
                # (only when nothing reads the layer from further off afterwards: no effect of the clip's own, no 效果片段 in it)
                if vis is full and not project.visual_effects(c, True) and not any(q["type"] == "filter" for tr_ in comp["tracks"] for q in tr_["clips"]):
                    sx, sy = k / fit, k / fit
                    px = 0.05 * max(shown.width(), shown.height()) * sx + 64
                    self.window = (held.w, held.h, ((shown.left() - vis.left()) * sx - px, (shown.top() - vis.top()) * sy - px,
                                                    (shown.right() - vis.left()) * sx + px, (shown.bottom() - vis.top()) * sy + px))
                try:
                    self.gl_content(held, inner, comp, cw, ch, fps, inside, k)
                except BaseException:
                    gl.release(held)
                    raise
                finally:
                    self.window = window
                    self.outer, self.clip_dur, self.frame = outer, outer_dur, frame
                    if under is not None:
                        gl.release(under)
                tex = held.tex
                rect = QRectF(vis.left(), vis.top(), held.w / k * fit, held.h / k * fit)
        else:
            return
        disp = disp if kind == "text" else (bw, bh)
        radii = project.corner_radii(c, t, disp, H)
        corners = (disp, radii) if radii else None      # 圓角: cut where the picture is drawn, before its effects
        mask = self.clip_mask(c, t)
        blend = BLEND_INDEX.get(curves.value(c.get("blend", "normal"), t), 0)
        effects = project.visual_effects(c, not backdrop)           # (with the 陰影, drawn last; 套用至背景 works on what is under it)
        box = rect if kind in ("text", "image", "video") else QRectF(-disp[0] / 2, -disp[1] / 2, disp[0], disp[1])   # (套用至背景 reads in it)
        matte = None
        try:
            matte = self.gl_matte(mask, t, disp, world, fps)
            edges = render.edge_box(world, box, tgt.w, tgt.h) if backdrop else None
            if edges:                                    # 套用至背景: the effects work on what is under it, in its box
                gl.matte = matte and matte[0].tex
                cover = gl.layer(tgt.w, tgt.h)
                snap = gl.layer(tgt.w, tgt.h)
                edged = seen = None
                try:
                    gl.draw(cover, *(shape or (tex, straight)), rect, world, 1.0 if shape else opacity, mask, t, disp,
                            corners=corners)
                    gl.ctx.copy_framebuffer(snap.tex, tgt.fbo)
                    seen = self.gl_seen(tgt, snap)
                    if tuple(edges) != (0, 0, tgt.w - 1, tgt.h - 1):
                        edged = gl.layer(tgt.w, tgt.h)
                        gl.repeat_edges(edged, seen.tex, edges)
                    out = self.gl_effects(effects, edged if edged is not None else seen, t, c["duration_us"], fps, world, disp, ppu, start=c["start_us"])
                    gl.mix_cover(tgt, snap.tex, out.tex, cover.tex)
                    if out is not seen and out is not edged:
                        gl.release(out)
                finally:
                    if seen is not None and seen is not snap:
                        gl.release(seen)
                    gl.release(cover)
                    gl.release(snap)
                    if edged is not None:
                        gl.release(edged)
                if not hide and opacity > 0:
                    gl.draw(tgt, tex, straight, rect, world, opacity, mask, t, disp, blend, corners)
            elif backdrop:                               # (its box is off the picture: only its body, as it shows)
                if not hide and opacity > 0:
                    gl.matte = matte and matte[0].tex
                    gl.draw(tgt, tex, straight, rect, world, opacity, mask, t, disp, blend, corners)
            elif effects and (room := render.room_round(c, effects, t, world, disp, tgt.w, tgt.h, ppu, self.frame)):
                # (an effect that moves the picture: it is given what lies off the picture too)
                at = render.canvas_in(self.frame, tgt.w, tgt.h)
                frame, self.frame = self.frame, render.framed_in(self.frame, tgt.w, tgt.h, room)
                left, self.margins = self.margins, fxreach.margins_left(effects, tgt.w, tgt.h, room, (at.width(), at.height()))
                lay = out = cut = None
                try:
                    lay = gl.layer(*self.frame[0])
                    moved = world * QTransform.fromTranslate(room[0], room[1])
                    gl.draw(lay, tex, straight, rect, moved, corners=corners, tint=tint)
                    out = self.gl_effects(effects, lay, t, c["duration_us"], fps, moved, disp, ppu,
                                          looks_of(kind, made_of, rect, moved, corners), c["start_us"])
                    cut = gl.layer(tgt.w, tgt.h)
                    gl.draw(cut, out.tex, False, QRectF(-room[0], -room[1], out.w, out.h), QTransform())
                    gl.matte = matte and matte[0].tex
                    gl.draw_layer(tgt, cut, opacity, mask, t, disp, inv, blend)
                finally:
                    self.frame, self.margins = frame, left
                    for one in (cut, out if out is not lay else None, lay):
                        if one is not None:
                            gl.release(one)
            elif effects:
                left, self.margins = self.margins, {}
                lay = gl.layer(tgt.w, tgt.h)
                if tgt.ink is not None:
                    lay.ink = NO_INK                     # (kept count of here too: an effect of one px at a time works where the clip is)
                try:
                    gl.draw(lay, tex, straight, rect, world, corners=corners, tint=tint)
                    out = self.gl_effects(effects, lay, t, c["duration_us"], fps, world, disp, ppu,
                                          looks_of(kind, made_of, rect, world, corners), c["start_us"])
                    gl.matte = matte and matte[0].tex
                    gl.draw_layer(tgt, out, opacity, mask, t, disp, inv, blend)
                    if out is not lay:
                        gl.release(out)
                finally:
                    self.margins = left
                    gl.release(lay)
            else:
                part = None
                ink = held.ink if held is not None and tex is held.tex and not blend else None
                if ink is not None:
                    # a group / compound on a layer of its own (it has a mask) with one small thing in it - a row of 170 tiles, each
                    # a group cut by the same mask: every one was a whole screen drawn down through the mask. Only the part of
                    # the layer that was drawn on (and 2 px round it, which the smoothing reads) is drawn: the rest is nothing.
                    x0, y0, x1, y1 = max(0, ink[0] - 2), max(0, ink[1] - 2), min(held.w, ink[2] + 2), min(held.h, ink[3] + 2)
                    if ink[2] > ink[0] and ink[3] > ink[1]:
                        part = QRectF(rect.left() + x0 / held.w * rect.width(), rect.top() + y0 / held.h * rect.height(),
                                      (x1 - x0) / held.w * rect.width(), (y1 - y0) / held.h * rect.height())
                if ink is None or part is not None:        # (nothing drawn on it: nothing to draw)
                    gl.matte = matte and matte[0].tex
                    gl.draw(tgt, tex, straight, rect, world, opacity, mask, t, disp, blend, corners, tint, part)
        finally:
            gl.matte = None
            if matte and matte[1]:
                gl.release(matte[0])
            if held is not None:
                gl.release(held)
        if self.matte_preview and self.matte_preview.get("clip") == c["id"]:
            self.gl_matte_ghost(tgt, c.get("mask"), t, disp, world, fps, self.matte_preview.get("opacity", 0.4))

    def close(self):
        """A renderer made for one job (an export, a still, a thumbnail) is done with: its context goes, and with it every
        texture and layer it kept. (moderngl lets none of that go when the object is merely forgotten: each export left
        ~1.7 GB behind.) Not for the preview's shared one, whose pictures the window may still show."""
        super().close()
        ctx = getattr(getattr(self, "gl", None), "ctx", None)
        if ctx is not None:
            try:
                if self.gl.live_share is not None:
                    with ctx:
                        self.gl.live_share.close()
                ctx.release()
            except Exception:
                pass

    def gl_matte(self, mask, t, disp, world, fps):
        window, self.window = self.window, None                 # (placed by its own mask: drawn whole)
        frame, self.frame = self.frame, None
        try:
            return self._gl_matte(mask, t, disp, world, fps)
        finally:
            self.window, self.frame = window, frame

    def _gl_matte(self, mask, t, disp, world, fps):
        """(layer, give it back after) with a compound mask's picture (see render.matte_image),
        or None for other masks."""
        comp = self.matte_compound(mask, t)
        if comp is None:
            return None
        k = self.matte_k(mask, t, disp, comp, world)
        if comp.get("image"):                            # an image mask: its picture as a texture
            tex, _straight = self.gl.picture(self.image(comp["image"], comp["width"] * k, comp["height"] * k),
                                             mipmap=True)
            return Picture(tex), False
        if comp.get("video") or comp.get("path") is not None:     # a video mask's frame, a path mask's picture: a texture used once
            tex, _straight = self.gl.frame_texture(self.matte_image(mask, comp, t, k, fps))
            return Picture(tex), False
        if comp.get("level_t") is not None:              # 軌道: the track drawn alone, at the level's moment
            key = "track:" + str(comp["track_id"])
            self._matting.add(key)
            ok, self._matte_ok = self._matte_ok, render.matte_ids(comp["tracks"])
            try:
                cw, ch = comp["width"], comp["height"]
                k = min(k, self.MATTE_MAX_PX / max(cw, ch))
                lay = self.gl.layer(max(1, math.ceil(cw * k)), max(1, math.ceil(ch * k)))
                try:
                    self.gl_tracks(lay, QTransform.fromScale(k, k), comp["tracks"], cw, ch, fps, comp["level_t"], k)
                except BaseException:
                    self.gl.release(lay)
                    raise
                return lay, True
            finally:
                self._matting.discard(key)
                self._matte_ok = ok
        kid = mask.get("compound_id")
        self._matting.add(kid)
        try:
            if comp.get("static"):
                return self.gl_still(comp, k, fps), False
            cw, ch = comp["width"], comp["height"]
            k = min(k, self.MATTE_MAX_PX / max(cw, ch))
            at = render.matte_time(comp, t + mask.get("t_off", 0), fps)
            key = None
            if self.trust and self.gl.fx.scene is None:
                # The same compound at the same moment and size cuts several clips of a frame (the tiles of one row, each
                # with the row's mask): its picture is drawn once for the frame and kept until the frame is done. What is
                # being drawn as a mask further out is part of what it is (a compound cannot cut itself).
                key = (id(comp), k, at, fps, self.clip_dur, frozenset(self._matting), self._matte_ok)
                kept = self.frame_mattes.get(key)
                if kept is not None and kept[0] is comp:
                    return kept[1], False
            lay = self.gl.layer(max(1, math.ceil(cw * k)), max(1, math.ceil(ch * k)))
            try:
                self.gl_tracks(lay, QTransform.fromScale(k, k), comp["tracks"], cw, ch, fps, at, k)
            except BaseException:
                self.gl.release(lay)
                raise
            if key is not None and self.frame_matte_bytes + lay.bytes <= FRAME_MATTE_BYTES:
                self.frame_mattes[key] = (comp, lay)           # (comp is held: its id is not another's while this is kept)
                self.frame_matte_bytes += lay.bytes
                return lay, False
            return lay, True
        finally:
            self._matting.discard(kid)

    def drop_frame_mattes(self):
        """The mask pictures kept for the frame (_gl_matte) go back to the layers to draw on."""
        for _comp, lay in self.frame_mattes.values():
            self.gl.release(lay)
        self.frame_mattes, self.frame_matte_bytes = {}, 0

    def gl_matte_ghost(self, tgt, mask, t, disp, world, fps, opacity):
        """A compound mask's picture over the clip, to place it (as render.draw_matte_ghost)."""
        matte = self.gl_matte(mask, t, disp, world, fps)
        if matte is None:
            return
        v = lambda k, d: curves.value(mask.get(k, d), t)
        w, h = v("w", 1.0) * disp[0], v("h", 1.0) * disp[1]
        local = QTransform().translate(v("cx", 0.0) * disp[0] / 2, -v("cy", 0.0) * disp[1] / 2).rotate(v("rotation", 0.0))
        try:
            if w > 1e-6 and h > 1e-6:
                self.gl.draw(tgt, matte[0].tex, False, QRectF(-w / 2, -h / 2, w, h), local * world, opacity)
        finally:
            if matte[1]:
                self.gl.release(matte[0])

    def gl_still(self, comp, k, fps):
        """A static compound's picture as a layer (drawn once, kept while unchanged)."""
        cw, ch = comp["width"], comp["height"]
        try:
            side = max(self.STILL_MAX_PX, int(self.gl.ctx.info["GL_MAX_TEXTURE_SIZE"]))
        except Exception:
            side = self.STILL_MAX_PX
        # (the long side up to what the card's textures take - a strip 15360 px wide was drawn at 4096 and blown up again - but no more
        # pixels than a 4096 x 4096 picture and a half: a long strip of a normal height, not a huge one)
        k = min(quantize(k), side / max(cw, ch), math.sqrt(1.5 * self.STILL_MAX_PX ** 2 / (cw * ch)))
        key = self.still_key(comp, k)
        lay = self.gl_stills.pop(key, None)
        if lay is None:
            lay = self.gl.layer(max(1, math.ceil(cw * k)), max(1, math.ceil(ch * k)))
            window, self.window = self.window, None             # (kept and read from anywhere: drawn whole)
            frame, self.frame = self.frame, None
            try:
                self.gl_tracks(lay, QTransform.fromScale(k, k), comp["tracks"], cw, ch, fps, 0, k)
            except BaseException:
                self.gl.release(lay)
                raise
            finally:
                self.window, self.frame = window, frame
            while self.gl_stills and (len(self.gl_stills) >= 24 or sum(v.bytes for v in self.gl_stills.values()) + lay.bytes > TEX_CACHE_BYTES):
                self.gl_stills.pop(next(iter(self.gl_stills))).release()
        self.gl_stills[key] = lay
        return lay

    def gl_effects(self, effects, lay, t, duration, fps, world, disp, ppu, look=None, start=0):
        """Run a chain of effects over layer lay (ppu of its px per canvas px); returns the layer
        with the result (lay itself when nothing ran, else a new one the caller gives back).
        look: what lay's picture is (looks_of), when it can be told. start: where the clip begins on
        its level's timeline (what a node effect that follows a sound reads at start + t)."""
        # (self.window is for the last effect alone: what the others work out - and what is drawn for them, the
        # pictures and node sources they read - a later one may read from anywhere)
        window, self.window = self.window, None
        try:
            return self._gl_chain(window, list(effects), lay, t, duration, fps, world, disp, ppu, look, start)
        finally:
            self.window = window

    def _gl_chain(self, window, effects, lay, t, duration, fps, world, disp, ppu, look, start):
        cur = [lay]                                          # (what the effects so far made: given back when one cannot be drawn)
        try:
            return self._gl_run_chain(cur, window, effects, lay, t, duration, fps, world, disp, ppu, look, start)
        except BaseException:
            if cur[0] is not lay:
                self.gl.release(cur[0])
            raise

    def _gl_run_chain(self, held, window, effects, lay, t, duration, fps, world, disp, ppu, look, start):
        gl = self.gl
        inv, _ = world.inverted()
        cur = lay
        for e in effects:
            held[0] = cur
            amount = fx.mix_at(e, t)
            if amount <= 0:
                continue
            d = fx.get(e["filter"])
            if d.error:
                upright.got(d.ref, d.ref.startswith(fx.BUILTIN))
            if e["filter"] == fx.GRAPH:                                  # a node graph (nodegraph.py)
                with self.clip_lasting(duration), self.framed(gl.fx, nodegraph.takes_frame(e["graph"]), cur.w, cur.h, t, disp, world, ppu) as space:
                    res = self.gl_graph(e, cur, t, duration, fps, world, disp, ppu, look if cur is lay else None, start, space)    # (after another effect it is not lay's picture any more)
                if res is None:
                    continue
                nxt = gl.layer(cur.w, cur.h)
                gl.mix(nxt, cur.tex, res[0], amount, e.get("mask"), t, disp, inv)
                res[1]()
                if cur is not lay:
                    gl.release(cur)
                cur = nxt
                continue
            if e["filter"] == project.AI_DENOISE_FILTER:                  # (on the CPU: read back, worked out, sent up again)
                h_, w_ = cur.h, cur.w
                arr = np.frombuffer(gpusync.read(cur.tex), np.uint8).reshape(h_, w_, 4) if cur.tex.dtype == "f1" else \
                    nodegraph.read_rgba8(cur.tex)
                got = self.ai_denoised(e, arr, t)
                if got is None:
                    continue
                done = gl.layer(cur.w, cur.h)
                done.tex.write(np.ascontiguousarray(got).tobytes())
                nxt = gl.layer(cur.w, cur.h)
                gl.mix(nxt, cur.tex, done.tex, amount, e.get("mask"), t, disp, inv)
                gl.release(done)
                if cur is not lay:
                    gl.release(cur)
                cur = nxt
                continue
            # (a layer with one small thing on it, and an effect that makes each px from that px alone: only where the thing is)
            ink = cur.ink if INK and d.pixelwise and not e.get("sources") and not window else None
            if ink is not None and (ink[2] <= ink[0] or ink[3] <= ink[1]):
                continue                                                 # (nothing on it: nothing comes of it)
            vals = {p.name: fx.uniform_value(p, e["params"].get(p.name), t) for p in d.params}
            pics, read = [], []
            for name, src in (e.get("sources") or {}).items():           # colours read from a picture
                try:
                    pic = self.gl_matte(src, t, disp, world, fps)
                except BaseException:
                    for was, give_back in pics:
                        if give_back:
                            gl.release(was)
                    raise
                if pic is not None:
                    pics.append(pic)
                    read.append((name, src, pic[0].tex))
                    if any(q.name == name and q.type == "float" for q in d.params):
                        vals[name + fx.RANGE_MIN], vals[name + fx.RANGE_MAX] = fx.source_range(src, vals.get(name, 0.0), t)
            gl.fx.window = ink or (window[2] if window and e is effects[-1] and window[:2] == (cur.w, cur.h) else None)     # (a picture that is more than shows: only the part that shows is worked out)
            try:
                with self.framed(gl.fx, not fx.by_place(d), cur.w, cur.h, t, disp, world, ppu) as space:
                    out = gl.fx.run_tex(d, vals, cur.tex, cur.w, cur.h, time=t / US,
                                        progress=min(1.0, max(0.0, t / max(1, duration))), frame=max(0, round(t * fps / US)),
                                        unit=ppu, sources={name: (tex, render.source_map(src, t, disp, *space)) for name, src, tex in read})
            except fx.FilterError as exc:
                self.errors.append(tr("效果「{name}」：{exc}").format(name=d.name, exc=exc))
                continue
            finally:
                gl.fx.window = None
                for pic, give_back in pics:
                    if give_back:
                        gl.release(pic)
            nxt = gl.layer(cur.w, cur.h)
            gl.mix(nxt, cur.tex, out, amount, e.get("mask"), t, disp, inv, ink)    # its own mask and 混合程度 limit it
            nxt.ink = ink
            if cur is not lay:
                gl.release(cur)
            cur = nxt
        return cur

    def gl_graph(self, e, cur, t, duration, fps, world, disp, ppu, look=None, start=0, space=None):
        """Effect e (a node graph) over layer cur (space: framed()'s): (the result's texture, a function that gives it back), or
        None when it cannot run. look: what cur's picture is (looks_of), when it can be told: the nodes that read
        it are kept between frames while it is the same."""
        if self.graph_broken(e):
            return None
        self.level_start = start
        gl = self.gl
        sources = e.get("sources") or {}
        space = space or (world, cur.w, cur.h)

        def picture(nid, paint=None, linked=()):
            src = sources.get(nid)
            if self.draws_outlines(e, nid, src):
                pic, placed = self.vector_source(e, nid, src, t, disp, ppu, fps)
                tex, _straight = gl.picture(pic)
                return tex, render.source_map(placed, t, disp, *space), None
            if src and src.get("kind") in nodegraph.SOUND_PICTURES:
                pic, placed = self.sound_source(e, nid, src, t, disp, ppu, start + t)
                tex, _straight = gl.picture(pic)
                return tex, render.source_map(placed, t, disp, *space), None
            if src and src.get("kind") in ("shape", "text"):
                got = self.shape_source(e, nid, src, t, disp, paint, linked, ppu, fps)
                if got is None and paint:
                    return None
                pic, placed = got or (nodegraph.shape_image(src), self.centred_source(src, disp, t))
                tex, _straight = gl.picture(pic)
                return tex, render.source_map(placed, t, disp, *space), None
            pic = self.gl_matte(src, t, disp, world, fps) if src else None
            if pic is None:
                return None
            give = (lambda: gl.release(pic[0])) if pic[1] else None
            return pic[0].tex, render.source_map(self.centred_source(src, disp, t), t, disp, *space), give
        def stamp(nid, paint=None, linked=()):
            """What picture(nid, ...) gives, as something that is the same while the picture is (None: not known)."""
            src = sources.get(nid)
            if self.draws_outlines(e, nid, src):
                pic, placed = self.vector_source(e, nid, src, t, disp, ppu, fps)
                return pic.cacheKey(), render.source_map(placed, t, disp, *space)
            if src and src.get("kind") in nodegraph.SOUND_PICTURES:
                pic, placed = self.sound_source(e, nid, src, t, disp, ppu, start + t)
                return pic.cacheKey(), render.source_map(placed, t, disp, *space)
            if src and src.get("kind") == "image":          # (an image file: the picture GL.picture keeps by the same key)
                comp = self.matte_compound(src, t)
                if comp is None or not comp.get("image"):
                    return None
                k = self.matte_k(src, t, disp, comp, world)
                return ("image", self.image(comp["image"], comp["width"] * k, comp["height"] * k).cacheKey(),
                        render.source_map(self.centred_source(src, disp, t), t, disp, *space))
            if not (src and src.get("kind") in ("shape", "text")):
                return None
            got = self.shape_source(e, nid, src, t, disp, paint, linked, ppu, fps)
            if got is None and paint:
                return ("none",)
            pic, placed = got or (nodegraph.shape_image(src), self.centred_source(src, disp, t))
            return pic.cacheKey(), render.source_map(placed, t, disp, *space)
        errors = []
        memo, self.source_memo = self.source_memo, {}          # (a source node is asked for its stamp, then its picture: worked out once)
        try:
            tex, owner = nodegraph.evaluate(gl.fx, e["graph"], e["params"], cur.tex, cur.w, cur.h, lambda w, h, dtype="f2": gl.layer(w, h, dtype=dtype), gl.release,
                                            t=t, duration=duration, fps=fps, unit=ppu, picture=picture, errors=errors,
                                            viewer=self.editing, tap=self.thumb_tap(e), stamp=stamp, cache=self.graph_cache, scope=e["id"],
                                            input_stamp=look, overscan=self.margins.get(id(e), e.get("overscan", "auto")), linear=bool(e.get("linear")),
                                            heard=self.hearing(e, t, disp, fps, start),
                                            sound=lambda value: self.sound_now(e, value, t), sources=e.get("sources"), start=start,
                                            world=lambda what, arg: self.world_size(e, what, arg, t), outlines=render.PicturesTaken(self, e, t, disp, ppu, space))
        except nodegraph.GraphError as exc:
            self.errors.append(tr("節點效果：{exc}").format(exc=exc))
            return None
        finally:
            self.source_memo = memo
            self.drop_pictures(e)
        self.errors += errors
        if tex is None:
            return None
        return tex, (lambda: owner is not None and gl.release(owner))

    def gl_filter_clip(self, tgt, base, c, W, H, fps, t_us, ppu, below=None):
        """A filter clip: what has been drawn so far goes through its effects, inside its mask
        and at its opacity; 凍結 / 降低幀數 draw the tracks below again at the held moment (as
        render.draw_filter_clip)."""
        gl = self.gl
        tf = c.get("transform") or {}
        t = t_us - c["start_us"]
        v = lambda k, d: curves.value(tf.get(k, d), t)
        strength = min(1.0, max(0.0, v("opacity", 1.0)))
        effects = project.visual_effects(c)
        held = project.stepped(c, t)
        timed = below is not None and held != t
        if strength <= 0 or not (effects or timed):
            return
        local = QTransform()
        local.translate(*project.centre_px(project.placed_tf(c, t, W, H), t, W, H))   # (中心點: about its pivot)
        local.rotate(v("rotation", 0.0))
        local.scale(v("scale", 1.0), curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t))
        wt = local * base
        inv, ok = wt.inverted()
        if not ok:
            return
        snap = gl.layer(tgt.w, tgt.h)
        mask = self.clip_mask(c, t)
        matte = None
        under = seen = out = None
        try:
            gl.ctx.copy_framebuffer(snap.tex, tgt.fbo)
            if timed:                                    # what is under it as it was at the held moment
                under = gl.layer(tgt.w, tgt.h)
                self.gl_tracks(under, base, below, W, H, fps, c["start_us"] + held, ppu)
                seen = under
            else:
                seen = self.gl_seen(tgt, snap)
            out = self.gl_effects(effects, seen, held, c["duration_us"], fps, wt, (W, H), ppu,
                                  start=c["start_us"]) if effects else seen
            matte = self.gl_matte(mask, t, (W, H), wt, fps)
            gl.matte = matte and matte[0].tex
            gl.mix(tgt, snap.tex, out.tex, strength, mask, t, (W, H), inv)
        finally:
            if out is not None and out is not seen:
                gl.release(out)
            if seen is not None and seen is not snap and seen is not under:
                gl.release(seen)
            gl.matte = None
            if matte and matte[1]:
                gl.release(matte[0])
            if under is not None:
                gl.release(under)
            gl.release(snap)


def gpu_rank(name):
    """How strong a graphics card's GL_RENDERER name says it is, roughly: 3 NVIDIA, 2 AMD, 1 any other card
    (Intel's, Apple's...), 0 drawn by the CPU (llvmpipe and the like)."""
    n = (name or "").lower()
    if any(k in n for k in ("llvmpipe", "softpipe", "swrast", "software", "basic render", "gdi generic")):
        return 0
    if any(k in n for k in ("nvidia", "geforce", "quadro", "tesla")):
        return 3
    if any(k in n for k in ("amd", "radeon")):
        return 2
    return 1


def alone_card():
    """The GL_RENDERER of a context of its own (fx.make_context), or None. (Asked before this thread has a context of Qt's
    current: with one, EGL gave the card Qt's is on.)"""
    try:
        mgl, ctx = fx.make_context()
    except Exception:
        return None
    try:
        return ctx.info.get("GL_RENDERER", "")
    finally:
        ctx.release()


def draws_yuv(renderer):
    """Whether the renderer draws video pictures sent as they were decoded (videoreader.YuvImage) without turning them into
    QImages first: the GL one on desktop OpenGL."""
    return isinstance(renderer, GLRenderer) and renderer.gl.yuv is not None


def make(video_frame=None, shared=False):
    """A GPU renderer, or the CPU one when this computer has no OpenGL 3.3 (or moderngl). shared: in Qt's share group
    (sharedgl.py; render_gpu) - an ordinary one when that cannot be made, or when a context of its own gets a stronger card
    than Qt's, which are on the card the screen is on: on a laptop with two, the weak one built in (an Intel UHD 770 took
    ~290 ms a frame where the same laptop's NVIDIA RTX A3000 takes 28). Its frames are read back then (~1.3 ms at 1080p)."""
    if shared:
        alone = alone_card()
        try:
            r = GLRenderer(video_frame, shared=True)
        except Exception:
            r = None
        if r is not None:
            try:
                mine = r.gl.ctx.info.get("GL_RENDERER", "")
            except Exception:
                mine = ""
            if not (alone and alone != mine and gpu_rank(alone) > gpu_rank(mine)):
                return r
    try:
        return GLRenderer(video_frame)
    except Exception:
        return render.Renderer(video_frame)
