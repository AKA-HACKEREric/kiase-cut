"""時間線用 GPU 繪圖: the clips' bodies (fill, outline, selection) of the whole timeline in one instanced draw.

The timeline (timeline.py) is a QOpenGLWidget when this is on: its QPainter draws on the GPU, and the bars of the clips -
the most of what it draws, a hundred thousand of them on a long timeline - are not painted one by one from Python but
handed over as arrays (Bodies: one row of numbers a clip) to the shader here, which draws them all at once. What a clip
shows besides its bar (its name, waveform, volume line, beat ticks, keyframes) only shows on a clip wide enough, and is
still painted by the timeline over the bars.

Tracks keep their clips' times and colours as numpy arrays (TrackArrays, made when first painted and again when the
project changes: Timeline.content_changed), so finding the clips in view and working out where they go on screen is
done on whole arrays too.
"""
import numpy as np

# instance flags
SEL, LIT, CUT_L, CUT_R, SLIVER = 1, 2, 4, 8, 16
SOUND, BEAT, GROUP, MATTE = 1, 2, 4, 8                       # TrackArrays.kind_flags: what makes a narrow clip worth painting by hand

VERT = """#version 330
in vec2 corner;
in vec4 rect;            // x0 y0 x1 y1, widget px
in vec4 fill;            // premultiplied below
in vec4 edge;
in float flags;
uniform vec2 view;       // widget size, px
uniform float pad;
out vec2 p;
flat out vec4 r;
flat out vec4 f;
flat out vec4 e;
flat out int fl;
void main() {
    vec2 a = rect.xy - pad, b = rect.zw + pad;
    p = mix(a, b, corner);
    r = rect; f = fill; e = edge; fl = int(flags + 0.5);
    gl_Position = vec4(p.x / view.x * 2.0 - 1.0, 1.0 - p.y / view.y * 2.0, 0.0, 1.0);
}"""

FRAG = """#version 330
in vec2 p;
flat in vec4 r;
flat in vec4 f;
flat in vec4 e;
flat in int fl;
uniform float aa;        // a device pixel, in widget px
out vec4 o;

float cover(float d) { return clamp(d / aa + 0.5, 0.0, 1.0); }
// how much of the pixel lies at distance d from an edge between a and b
float band(float d, float a, float b) { return min(cover(d - a), cover(b - d)); }

vec4 over(vec4 top, vec4 under) { return top + under * (1.0 - top.a); }

// the outline of r as QPainter strokes drawRect(r.adjusted(1, 1, -1, -1)) with a pen w wide: lines from a to b
// inside each edge (a side cut off by the view has none: only the top and bottom go on to it)
float outline(float dl, float dr, float dt, float db, float a, float b, bool cl, bool cr) {
    float along_x = min(cover(dl - a), cover(dr - a));
    float along_y = min(cover(dt - a), cover(db - a));
    float k = max(band(dt, a, b), band(db, a, b)) * along_x;
    if (!cl) k = max(k, band(dl, a, b) * along_y);
    if (!cr) k = max(k, band(dr, a, b) * along_y);
    return k;
}

void main() {
    float dl = p.x - r.x, dr = r.z - p.x, dt = p.y - r.y, db = r.w - p.y;
    float inside = min(min(cover(dl), cover(dr)), min(cover(dt), cover(db)));
    vec4 fp = vec4(f.rgb * f.a, f.a), ep = vec4(e.rgb * e.a, e.a);
    if ((fl & 16) != 0) { o = ep * inside; return; }               // a sliver: its colour, nothing more
    bool sel = (fl & 1) != 0, cl = (fl & 4) != 0, cr = (fl & 8) != 0;
    vec4 c = fp * inside;
    float k = sel ? outline(dl, dr, dt, db, -1.0, 3.0, cl, cr) : outline(dl, dr, dt, db, 0.0, 2.0, cl, cr);
    c = over(ep * k, c);
    if (sel) c = over(vec4(1.0) * outline(dl, dr, dt, db, 0.25, 1.75, cl, cr), c);
    if ((fl & 2) != 0) {                                           // held by a finger: white
        c = over(vec4(120.0 / 255.0) * inside, c);
        c = over(vec4(1.0) * outline(dl, dr, dt, db, 0.0, 2.0, false, false), c);
    }
    o = c;
}"""

STRIDE = 13                                          # floats an instance: rect 4, fill 4, edge 4, flags 1


def rgba(qcolor):
    return (qcolor.redF(), qcolor.greenF(), qcolor.blueF(), qcolor.alphaF())


class TrackArrays:
    """One track's clips as arrays: start / end us, own colour (or none), the colour of their kind, kind_flags, and
    where each id is. Made from the track as it is; ok() says whether it still is (as far as is cheap to tell)."""
    __slots__ = ("clips", "n", "first", "last", "start", "end", "own", "has_own", "kind_rgb", "kflags", "index")

    def __init__(self, clips, colour_of, kind_flags):
        from PySide6.QtGui import QColor
        self.clips, self.n = clips, len(clips)
        self.first, self.last = (clips[0], clips[-1]) if clips else (None, None)
        self.start = np.fromiter((c["start_us"] for c in clips), np.int64, self.n)
        self.end = self.start + np.fromiter((c["duration_us"] for c in clips), np.int64, self.n)
        self.own = np.zeros((self.n, 3), np.float32)
        self.has_own = np.zeros(self.n, bool)
        self.kind_rgb = np.zeros((self.n, 3), np.float32)
        self.kflags = np.zeros(self.n, np.int32)
        cache = {}
        for i, c in enumerate(clips):
            own = c.get("color")
            if own:
                q = cache.get(own) or cache.setdefault(own, QColor(own))
                self.own[i] = (q.redF(), q.greenF(), q.blueF())
                self.has_own[i] = True
            kind = colour_of(c)
            q = cache.get(kind) or cache.setdefault(kind, QColor(kind))
            self.kind_rgb[i] = (q.redF(), q.greenF(), q.blueF())
            self.kflags[i] = kind_flags(c)
        self.index = None

    def ok(self, clips):
        """Whether these arrays were made from clips as they still are: the same list, as long, the same first and last
        clip at the same times (a clip moved or added goes through an edit, which makes them again anyway)."""
        if clips is not self.clips or len(clips) != self.n:
            return False
        if not self.n:
            return True
        a, b = clips[0], clips[-1]
        return (a is self.first and b is self.last and a["start_us"] == self.start[0]
                and b["start_us"] + b["duration_us"] == self.end[-1])

    def where(self, cid):
        """The index of clip id cid, or None."""
        if self.index is None:
            self.index = {c["id"]: i for i, c in enumerate(self.clips)}
        return self.index.get(cid)

    def span(self, lo, hi):
        """(i, j): the clips reaching into lo .. hi us (ends and starts are in order: timeline.span)."""
        i = int(np.searchsorted(self.end, lo, "left"))
        return i, max(i, int(np.searchsorted(self.start, hi, "right")))


class Bodies:
    """The clips' bars of one paint, gathered row by row, then drawn at once (draw)."""

    def __init__(self):
        self.parts = []

    def add(self, block):
        if len(block):
            self.parts.append(block)

    def array(self):
        return np.concatenate(self.parts) if self.parts else np.zeros((0, STRIDE), np.float32)


class Renderer:
    """The moderngl objects of one widget's GL context (made when first wanted, again for another context)."""

    def __init__(self):
        self._gl = None
        self.failed = False                          # the GPU could not draw here: the timeline paints the bars itself

    def _objects(self, widget):
        cur = widget.context()
        if self._gl is None or self._gl[0] is not cur:
            import moderngl
            from .. import sharedgl
            ctx = sharedgl.detect()
            prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
            quad = ctx.buffer(np.array([0, 0, 1, 0, 0, 1, 1, 1], "f4").tobytes())
            self._gl = [cur, ctx, prog, quad, None, 0, None, moderngl]
        return self._gl

    def draw(self, widget, painter, inst, clip):
        """Draw instances inst (N x STRIDE float32) under painter (native painting), inside clip (x, y, w, h widget px).
        False when the GPU cannot (no OpenGL context moderngl can use: failed is set, and it is not tried again)."""
        if not len(inst):
            return True
        if self.failed:
            return False
        painter.beginNativePainting()
        try:
            g = self._objects(widget)
            cur, ctx, prog, quad, buf, cap, vao, moderngl = g
            data = np.ascontiguousarray(inst, np.float32)
            if buf is None or data.nbytes > cap:
                cap = max(data.nbytes, cap * 2, 1 << 16)
                if buf is not None:
                    buf.release()
                    vao.release()
                buf = ctx.buffer(reserve=cap, dynamic=True)
                vao = ctx.vertex_array(prog, [(quad, "2f", "corner"),
                                              (buf, "4f 4f 4f 1f/i", "rect", "fill", "edge", "flags")])
                g[4], g[5], g[6] = buf, cap, vao
            buf.write(data.tobytes())
            dpr = widget.devicePixelRatioF()
            W, H = max(1, round(widget.width() * dpr)), max(1, round(widget.height() * dpr))
            fb = ctx.detect_framebuffer(widget.defaultFramebufferObject())
            fb.use()
            ctx.viewport = (0, 0, W, H)
            x, y, w, h = clip
            ctx.scissor = (round(x * dpr), H - round((y + h) * dpr), round(w * dpr), round(h * dpr))
            ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
            ctx.enable(moderngl.BLEND)
            ctx.blend_func = moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
            prog["view"].value = (widget.width(), widget.height())
            prog["aa"].value = 1.0 / dpr
            prog["pad"].value = 2.0
            vao.render(moderngl.TRIANGLE_STRIP, vertices=4, instances=len(data))
            ctx.scissor = None
        except Exception as exc:                     # (no usable context: drawn by the painter from now on)
            import sys
            print(f"timeline: GPU drawing off ({exc})", file=sys.stderr)
            self.failed = True
            return False
        finally:
            painter.endNativePainting()
        return True

    def finish(self, widget):
        """Wait for the GPU (a measurement's end)."""
        if self._gl is not None:
            widget.makeCurrent()
            try:
                self._gl[1].finish()
            finally:
                widget.doneCurrent()
