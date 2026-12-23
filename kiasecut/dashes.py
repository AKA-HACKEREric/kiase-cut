"""虛線外框: where the marks of a dashed outline go, for shapes (assets.py, vector.py, mesh.py) and texts
(textlayout.py).

A style is "solid", "dash" (虛線), "dot" (點線) or "dashdot" (點劃線); length and gap are what is seen:
a round cap stays inside its mark's length, and a dot is as long as the outline is wide. The marks
run along the outline moved to the middle of where the line is drawn (so a dot inside or outside the
edge is a whole dot); a closed outline takes a whole number of repeats, so it has no seam. offset
moves them forward along the outline: keyframed, the line flows.
"""
import math

import numpy as np
from PIL import Image, ImageDraw

STYLES = (("實線", "solid"), ("虛線", "dash"), ("點線", "dot"), ("點劃線", "dashdot"))
CAPS = (("圓頭", "round"), ("平頭", "butt"))
LINE_CAPS = (("平頭", "butt"), ("圓頭", "round"), ("方頭", "square"))      # the ends of a solid line (線條端點)
MARKERS = (("無", "none"), ("三角", "triangle"), ("箭頭", "arrow"), ("細箭頭", "thin"), ("燕尾", "swallow"), ("半箭頭", "harpoon"),
           ("圓點", "dot"), ("空心圓", "ring"), ("方塊", "square"), ("空心方塊", "box"), ("菱形", "diamond"), ("空心菱形", "hollow_diamond"),
           ("橫線", "bar"), ("斜槓", "slash"))           # the end marks of a line (箭頭端點: vector.ends_of draws them)
MAX_REPEATS = 4000                  # of the pattern on one outline
MITER = 4.0                         # how far a moved corner goes at most, in times the distance


class Dash:
    """The dashes of one outline; width, length, gap and offset in the outline's px."""
    __slots__ = ("style", "length", "gap", "offset", "cap")

    def __init__(self, style, length, gap, offset=0.0, cap="round"):
        self.style, self.length, self.gap = style, max(0.0, float(length)), max(0.0, float(gap))
        self.offset, self.cap = float(offset), cap

    def scaled(self, k):
        return Dash(self.style, self.length * k, self.gap * k, self.offset * k, self.cap)

    def key(self):
        return (self.style, round(self.length, 3), round(self.gap, 3), round(self.offset, 3), self.cap)


def of(q):
    """The Dash of shape parameters or a text spec q (its stroke_dash... fields), or None: a solid line."""
    style = q.get("stroke_dash", "solid")
    if style not in ("dash", "dot", "dashdot"):
        return None
    return Dash(style, q.get("stroke_dash_len", 24.0), q.get("stroke_dash_gap", 16.0), q.get("stroke_dash_offset", 0.0),
                q.get("stroke_cap", "round"))


def pattern(dash, width):
    """([(start, length) of every mark as it is drawn, caps not counted], the length of one repeat)."""
    seen = {"dash": (dash.length,), "dot": (width,), "dashdot": (dash.length, width)}[dash.style]
    marks, at = [], 0.0
    for n in seen:
        if dash.cap == "round":
            n = max(n, width)
            marks.append((at + width / 2, n - width))
        else:
            marks.append((at, n))
        at += n + dash.gap
    return marks, at


def moved(pts, closed, d, span=1):
    """The polyline pts (N x 2) moved d along its normals (-ty, tx); corners stay sharp. span: the
    points to each side a point's direction is taken from (more for a noisy, traced one)."""
    if not d or len(pts) < 2:
        return pts
    n = len(pts)
    span = max(1, min(span, (n - 1) // 2))
    i = np.arange(n)
    before = (i - span) % n if closed else np.maximum(i - span, 0)
    after = (i + span) % n if closed else np.minimum(i + span, n - 1)

    def normal(v):
        v = v / np.maximum(np.hypot(v[:, 0], v[:, 1]), 1e-9)[:, None]
        return np.stack((-v[:, 1], v[:, 0]), 1)
    a, b = normal(pts - pts[before]), normal(pts[after] - pts)
    if not closed:                                  # (the ends have one side only)
        a[0], b[-1] = b[0], a[-1]
    m = a + b
    m /= np.maximum(np.hypot(m[:, 0], m[:, 1]), 1e-9)[:, None]
    c = np.clip(np.sum(m * a, 1), 1.0 / MITER, 1.0)
    return pts + m * (d / c)[:, None]


def cut(pts, closed, dash, width):
    """The marks of a dashed line of this width along the polyline pts (N x 2): a list of polylines
    (a mark of no length: two points a hair apart, which keep its direction for the caps)."""
    if closed:
        pts = np.vstack((pts, pts[:1]))
    if len(pts) < 2:
        return []
    step = np.hypot(*np.diff(pts, axis=0).T)
    keep = np.concatenate(([True], step > 1e-6))
    pts = pts[keep]
    if len(pts) < 2:
        return []
    along = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))))
    total = float(along[-1])
    marks, period = pattern(dash, width)
    if period <= 1e-6 or total <= 1e-6:
        return [pts]
    k = 1.0
    if closed:
        count = min(MAX_REPEATS, max(1, round(total / period)))
        k = total / (count * period)
    elif total / period > MAX_REPEATS:
        k = total / (MAX_REPEATS * period)
    period *= k
    shift = (dash.offset * k) % period

    def at(s):
        return np.array((np.interp(s, along, pts[:, 0]), np.interp(s, along, pts[:, 1])))

    def run(a, b):
        i, j = np.searchsorted(along, a, "right"), np.searchsorted(along, b, "left")
        return np.vstack((at(a), pts[i:j], at(b)))
    out = []
    first = -1 if not closed else 0
    last = int(math.ceil(total / period)) + (0 if closed else 1)
    for r in range(first, last):
        for start, length in marks:
            a = r * period + shift + start * k
            length = max(length * k, 0.02)
            if closed:
                a %= total
                b = a + length
                if b <= total:
                    out.append(run(a, b))
                else:                               # (over the seam: one mark, bent round it)
                    out.append(np.vstack((run(a, total), run(0.0, min(b - total, total))[1:])))
            else:
                b = min(a + length, total)
                a = max(a, 0.0)
                if b > a:
                    out.append(run(a, b))
    return out


# -- shapes (QPainterPath) -------------------------------------------------------------------------
def of_path(path, dash, width, align):
    """The marks of a dashed outline of QPainterPath path, to be stroked `width` wide: align "center",
    "inside" or "outside" (the marks lie that side of the edge; the caller still cuts at the edge)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QTransform
    box = path.boundingRect()
    k = max(1.0, min(64.0, 800.0 / max(box.width(), box.height(), 1.0)))
    out = []
    for poly in path.toSubpathPolygons(QTransform.fromScale(k, k)):
        pts = np.array([(p.x(), p.y()) for p in poly], float).reshape(-1, 2) / k
        if len(pts) < 2:
            continue
        closed = len(pts) > 2 and bool(np.hypot(*(pts[0] - pts[-1])) < 0.05)
        near = np.concatenate(([False], np.hypot(*np.diff(pts, axis=0).T) < 0.05))   # (a rounded arc end leaves a
        pts = pts[~near]                                                             #  hair of a segment, pointing anywhere)
        if closed and len(pts) > 2 and np.hypot(*(pts[0] - pts[-1])) < 0.05:
            pts = pts[:-1]
        if len(pts) < 2:
            continue
        d = 0.0
        if align != "center":
            seg = np.diff(pts, axis=0)
            i = int(np.argmax(np.hypot(seg[:, 0], seg[:, 1])))          # (which side is inside: beside the longest edge)
            tx, ty = seg[i] / max(math.hypot(*seg[i]), 1e-9)
            mx, my = pts[i] + seg[i] / 2
            inward = 1.0 if path.contains(QPointF(mx - ty * 0.05, my + tx * 0.05)) else -1.0
            d = width / 2 * (inward if align == "inside" else -inward)
        out += cut(moved(pts, closed, d), closed, dash, width)
    return out


def svg_d(pieces):
    return " ".join("M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in p) for p in pieces)


def painter_path(pieces):
    from PySide6.QtGui import QPainterPath
    out = QPainterPath()
    for p in pieces:
        out.moveTo(float(p[0][0]), float(p[0][1]))
        for x, y in p[1:]:
            out.lineTo(float(x), float(y))
    return out


# -- texts (a coverage mask) -----------------------------------------------------------------------
# marching squares: the cell's corners inside (top left 8, top right 4, bottom right 2, bottom left 1)
# -> segments between its edges (0 top, 1 right, 2 bottom, 3 left), the inside at (-ty, tx)
_CASES = {8: ((0, 3),), 4: ((1, 0),), 2: ((2, 1),), 1: ((3, 2),), 7: ((3, 0),), 11: ((0, 1),), 13: ((1, 2),), 14: ((2, 3),),
          12: ((1, 3),), 3: ((3, 1),), 9: ((0, 2),), 6: ((2, 0),), 10: ((0, 3), (2, 1)), 5: ((1, 0), (3, 2))}


def contours(mask):
    """The closed outlines (N x 2 arrays of x, y px) of what is over half in the uint8 mask."""
    g = np.pad(np.asarray(mask, np.float32), 1) - 127.5
    on = g > 0
    h, w = g.shape
    case = on[:-1, :-1] * 8 + on[:-1, 1:] * 4 + on[1:, 1:] * 2 + on[1:, :-1] * 1
    ys, xs = np.nonzero((case > 0) & (case < 15))
    nxt = {}                                        # edge -> the next one; an edge: (y * w + x) * 2 + (1: it goes down)
    for y, x, c in zip(ys.tolist(), xs.tolist(), case[ys, xs].tolist()):
        edge = ((y * w + x) * 2, (y * w + x + 1) * 2 + 1, ((y + 1) * w + x) * 2, (y * w + x) * 2 + 1)
        for a, b in _CASES[c]:
            nxt[edge[a]] = edge[b]
    out = []
    while nxt:
        e, b = nxt.popitem()
        loop = [e, b]
        while b in nxt:
            b = nxt.pop(b)
            loop.append(b)
        loop = np.array(loop[:-1] if loop[-1] == loop[0] else loop)
        if len(loop) < 3:
            continue
        down = loop & 1
        y, x = np.divmod(loop >> 1, w)
        v0 = g[y, x]
        v1 = g[y + down, x + 1 - down]
        t = v0 / (v0 - v1)
        out.append(np.stack((x + t * (1 - down) - 1, y + t * down - 1), 1).astype(float))
    return out


def mask(glyphs, dash, width, align):
    """The coverage (uint8, the size of glyphs) of a dashed outline `width` px wide round what the
    uint8 mask glyphs covers."""
    g = np.asarray(glyphs)
    h, w = g.shape
    k = max(1, min(4, int(math.sqrt(24_000_000 / max(w * h, 1)))))        # (drawn larger and shrunk: smooth edges)
    big = Image.new("L", (w * k, h * k), 0)
    draw = ImageDraw.Draw(big)
    # a line inside or outside is drawn a px over the edge and cut there: its edge is the glyph's own
    line = width + (0.0 if align == "center" else 1.0)
    d = 0.0 if align == "center" else (width - 1.0) / 2 * (1 if align == "inside" else -1)
    wide = max(1, round(line * k))
    for loop in contours(g):
        if len(loop) >= 5:                          # (the steps of the pixels smoothed away)
            for _ in range(2):
                loop = (np.roll(loop, 1, 0) + 2 * loop + np.roll(loop, -1, 0)) / 4
        for piece in cut(moved(loop, True, d, 3), True, dash, width):
            pts = [(float(x), float(y)) for x, y in (piece + 0.5) * k]     # (contour px are pixel centres)
            draw.line(pts, fill=255, width=wide, joint="curve")
            if dash.cap == "round":
                r = wide / 2
                for x, y in (pts[0], pts[-1]):
                    draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
    got = np.asarray(big if k == 1 else big.resize((w, h), Image.BOX))
    if align == "center":
        return got.copy()
    side = g if align == "inside" else 255 - g
    return np.minimum(got, side).astype(np.uint8)
