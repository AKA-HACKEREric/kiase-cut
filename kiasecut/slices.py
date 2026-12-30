"""隨機切片 and 沿線移動碎片 (path nodes): outlines cut into random pieces, and the pieces near a line - or where a picture is bright -
moved.

A piece is a vector.Layer that knows where it was cut (Layer.piece): its cell's middle, which everything cut by the same cell shares
(a shape's fill and outline move as one), and the whole it came from. Pieces that still lie together as they were cut are drawn as one
outline (together): no hairlines between them."""
import math
import random
import threading
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QImage, QPainterPath, QTransform

from . import pathops, vector

CUTS = ("直線亂切", "碎玻璃", "曲線亂切")
WAYS = ("沿著線", "單一方向", "往線的兩側推開", "被線吸過去")
MOST = 4000                             # pieces, at most: the smallest size is made bigger for more
KEEP = 12                               # cut results kept (a slicer whose input stands still is not worked out again each frame)
KEEP_POINTS = 600_000


class Whole:
    """What pieces were cut from: the layer, and how many pieces it became. name: the same whenever the same is cut the same way."""
    __slots__ = ("layer", "count", "name")

    def __init__(self, layer, count, name):
        self.layer, self.count, self.name = layer, count, name


class Piece:
    """Where a layer was cut out. cell: the number of its cell; centre: the middle of that, moved with the layer; whole: None once the
    outline is no longer the one that was cut; tf: what the layer has been moved by since."""
    __slots__ = ("cell", "centre", "whole", "tf")

    def __init__(self, cell, centre, whole, tf=None):
        self.cell, self.centre, self.whole, self.tf = cell, centre, whole, tf or QTransform()

    def mapped(self, tf):
        return Piece(self.cell, tf.map(self.centre), self.whole, self.tf * tf)

    def reshaped(self):
        return Piece(self.cell, self.centre, None, self.tf)

    def key(self):
        t = self.tf
        return (self.whole and self.whole.name, *(round(v, 6) for v in (t.m11(), t.m12(), t.m13(), t.m21(), t.m22(), t.m23(), t.m31(), t.m32(), t.m33())))


# -- the cells -----------------------------------------------------------------------------------------------------------------------------
def _area(p):
    x, y = p[:, 0], p[:, 1]
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2


def _middle(p):
    """The centre of gravity of polygon p."""
    x, y = p[:, 0] - p[0, 0], p[:, 1] - p[0, 1]
    c = x * np.roll(y, -1) - np.roll(x, -1) * y
    s = c.sum()
    if abs(s) < 1e-9:
        return p.mean(axis=0)
    return p[0] + np.array([((x + np.roll(x, -1)) * c).sum(), ((y + np.roll(y, -1)) * c).sum()]) / (3 * s)


def _halves(p, o, n):
    """Convex polygon p cut by the line through o with normal n: (the part n points to, the other)."""
    d = (p - o) @ n
    a, b = [], []
    for i in range(len(p)):
        j = (i + 1) % len(p)
        (a if d[i] >= 0 else b).append(p[i])
        if (d[i] >= 0) != (d[j] >= 0):
            q = p[i] + (p[j] - p[i]) * (d[i] / (d[i] - d[j]))
            a.append(q)
            b.append(q)
    return np.array(a), np.array(b)


def _slim(p):
    """How much longer than round polygon p is (a circle 1)."""
    around = float(np.hypot(*(p - np.roll(p, -1, axis=0)).T).sum())
    return around * around / (4 * math.pi * max(_area(p), 1e-9))


def _split(box, density, lo, hi, rng):
    """The box cut by lines at random, each part again, until every one is between lo and hi big (the side of a square of its area):
    density 0 leaves them as big as they may be, 1 goes on to the smallest."""
    out, todo = [], [box]
    while todo:
        p = todo.pop()
        size = math.sqrt(_area(p))
        if size <= hi and (size < lo * math.sqrt(2) or rng.random() >= density):
            out.append(p)
            continue
        c, best = _middle(p), None
        for i in range(12):
            a, reach = rng.random() * math.pi, 0.25 * size * (1 - i / 11)          # (the last ones through the middle: 4/9 of the area at the least)
            o = c + np.array([rng.random() - 0.5, rng.random() - 0.5]) * reach
            two = _halves(p, o, np.array([math.cos(a), math.sin(a)]))
            if min(len(q) for q in two) < 3 or min(_area(q) for q in two) < lo * lo:
                continue
            slim = max(_slim(q) for q in two)
            if best is None or slim < best[0]:
                best = slim, two
            if slim < 2.6:
                break
        if best is None:
            out.append(p)
        else:
            todo += best[1]
    return out


def _glass(box, density, lo, hi, rng):
    """The box broken as glass: each part is what lies nearest to its point. Parts too big get another point, too small ones lose theirs."""
    (x0, y0), (x1, y1) = box.min(0), box.max(0)
    w, h = x1 - x0, y1 - y0
    aim = hi + (lo - hi) * density
    aim = min(max(aim, lo * 1.25), max(hi * 0.8, lo * 1.1))
    want = max(1, round(w * h / (aim * aim)))
    pts = []
    cell = aim * 0.6
    near = {}

    def free(q):
        gx, gy = int(q[0] // cell), int(q[1] // cell)
        return all((q[0] - o[0]) ** 2 + (q[1] - o[1]) ** 2 >= cell * cell for i in (-1, 0, 1) for j in (-1, 0, 1) for o in near.get((gx + i, gy + j), ()))
    for _ in range(want * 12):
        if len(pts) >= want:
            break
        q = (x0 + rng.random() * w, y0 + rng.random() * h)
        if free(q):
            pts.append(q)
            near.setdefault((int(q[0] // cell), int(q[1] // cell)), []).append(q)
    cells = []
    for turn in range(8):
        cells = _nearest(np.array(pts), box)
        if turn == 7 or len(pts) == 1 and math.sqrt(_area(cells[0])) <= hi:
            break
        sizes = [math.sqrt(_area(c)) if len(c) > 2 else 0.0 for c in cells]
        small = {i for i, s in enumerate(sizes) if s < lo and len(pts) > 1}
        if small and len(small) == len(pts):
            small.pop()
        kept = [q for i, q in enumerate(pts) if i not in small]
        more = []
        for i, s in enumerate(sizes):
            if s > hi:                                          # (its point becomes two, on either side of its middle, across its long way)
                c = _middle(cells[i])
                far = cells[i][np.argmax(np.hypot(*(cells[i] - c).T))] - c
                kept[kept.index(pts[i])] = tuple(c + far * 0.4)
                more.append(tuple(c - far * 0.4))
        if not small and not more:
            break
        pts = kept + more
    return [c for c in cells if len(c) > 2]


def _nearest(pts, box):
    """For each point the convex polygon of box that is nearer to it than to any other."""
    n = len(pts)
    out = []
    for i in range(n):
        p = pts[i]
        d = ((pts - p) ** 2).sum(axis=1)
        d[i] = np.inf
        poly = box
        k = min(24, n - 1)
        order = np.argpartition(d, k - 1)[:k] if k else np.array([], int)
        order = order[np.argsort(d[order])]
        done = 0
        while done < len(order):
            j = order[done]
            reach = ((poly - p) ** 2).sum(axis=1).max() if len(poly) else 0.0
            if d[j] > 4 * reach:                                # (further off than twice its furthest corner: nor is any after it near)
                break
            poly = _halves(poly, (p + pts[j]) / 2, p - pts[j])[0]
            if len(poly) < 3:
                break
            done += 1
            if done == len(order) and len(order) < n - 1:
                order = np.argsort(d)[:n - 1]
        out.append(poly if len(poly) else np.zeros((0, 2)))
    return out


def _curved(p, size, amount, seed):
    """Polygon p with its edges bent: every point moved by a smooth field that is the same for all of them, so that what touched still does."""
    q = np.roll(p, -1, axis=0)
    n = np.maximum(1, np.ceil(np.hypot(*(q - p).T) / max(size / 24, 1.5))).astype(int)
    pts = np.concatenate([a + (b - a) * (np.arange(k) / k)[:, None] for a, b, k in zip(p, q, n)])
    x, y = pts[:, 0] / size, pts[:, 1] / size
    return pts + np.stack([vector._noise2(x, y, seed), vector._noise2(x + 31.7, y - 17.3, seed + 1)], axis=1) * size * 0.22 * amount


def cells(w, h, how, density, lo, hi, seed=0, curve=100.0):
    """[polygon (N x 2)] that cover a box w x h px (from 0, 0), how (CUTS): density 0 - 100, lo, hi: the least and the most a piece may
    be (px: the side of a square as big)."""
    lo = max(float(lo), 1.0, math.sqrt(max(w * h, 1.0) / MOST))
    hi = max(float(hi), lo * 1.5)                              # (any piece bigger than that can be cut into two that are not too small)
    density = min(max(density / 100.0, 0.0), 1.0)
    bent = curve / 100.0 if how == CUTS[2] else 0.0
    if bent:                                                   # (bending makes some a little bigger, some smaller)
        by = 1 + 0.15 * min(abs(bent), 2.0)
        lo, hi = lo * by, max(hi / by, lo * by * 1.5)
    pad = 0.25 * hi * abs(bent) + 1
    corners = np.array([(-pad, -pad), (w + pad, -pad), (w + pad, h + pad), (-pad, h + pad)], float)
    rng = random.Random(int(seed) * 7919 + 1)
    out = (_glass if how == CUTS[1] else _split)(corners, density, lo, hi, rng)
    if bent:
        size = hi + (lo - hi) * density
        out = [_curved(p, max(size, 4.0), bent, int(seed)) for p in out]
    return out


# -- cutting -------------------------------------------------------------------------------------------------------------------------------
_kept = OrderedDict()
_lock = threading.Lock()


def _polygon(p):
    path = QPainterPath()
    path.moveTo(QPointF(*p[0]))
    for q in p[1:]:
        path.lineTo(QPointF(*q))
    path.closeSubpath()
    return path


def sliced(layers, how=CUTS[0], density=50.0, lo=40.0, hi=160.0, seed=0, curve=100.0):
    """隨機切片: the layers cut into the cells of their box, a layer for each cell of each of them (an outline cut as the area it covers)."""
    layers = [l for l in layers if not vector._empty(l.path)]
    box = QRectF()
    for l in layers:
        r = l.path.boundingRect()
        if l.stroke is not None and l.width > 0:
            r = r.adjusted(-l.width, -l.width, l.width, l.width)
        box = box.united(r)
    if not layers or not all(math.isfinite(v) for v in (box.left(), box.top(), box.width(), box.height())) or box.width() <= 0 or box.height() <= 0:
        return list(layers)
    parts = []                                                  # (each layer as areas: its fill, then its outline)
    for l in layers:
        if l.fill is not None:
            parts.append((l, l.fill, False))
        if l.stroke is not None and l.width > 0:
            parts.append((l, l.stroke, True))
    look = (how, density, lo, hi, seed, curve)
    size = round(box.width(), 2), round(box.height(), 2)
    grid, middles = _keep(("cells", size, look), lambda: (g := cells(*size, *look), [_middle(c) for c in g]), lambda g: sum(map(len, g[0])))
    at = np.array([box.left(), box.top()])
    name = vector.signature([_plain(l) for l in layers])
    shapes = _keep(("cut", name, tuple(l.fill is not None for l in layers), look),
                   lambda: _cut(parts, [c + at for c in grid]), lambda g: sum(p.elementCount() for _a, got in g for _i, p in got))
    mids = [QPointF(*(m + at)) for m in middles]
    out = []                                                    # (in the order of what was cut: what lay on top still does)
    for order, ((lay, paint, _line), (area, got)) in enumerate(zip(parts, shapes)):
        whole = Whole(_plain(lay, area, paint), len(got), (name, order, look))
        for i, path in got:
            one = _plain(lay, path, paint)
            one.piece = Piece(i, mids[i], whole)
            out.append(one)
    return out


def _plain(lay, path=None, paint=None):
    """lay as an area filled with paint; without them: its outline alone, whatever it is painted with."""
    if path is None:
        one = lay.styled(lay.path)
        one.fill, one.stroke, one.alpha = None, (0.0, 0.0, 0.0, 1.0) if lay.stroke is not None else None, 1.0
        return one
    one = lay.styled(path)
    one.fill, one.stroke, one.width, one.dash = paint, None, 0.0, None
    return one


def _cut(parts, grid):
    """For each part (its layer, its paint, whether it is the outline) the area it covers and [(cell, what of it lies in that)]."""
    areas = [(p := QPainterPath(vector.stroke_area(l) if line else l.path), pathops.Cutter(p), p.boundingRect()) for l, _paint, line in parts]
    out = [(path, []) for path, _c, _r in areas]
    for i, c in enumerate(grid):
        cell = _polygon(c)
        near = cell.boundingRect()
        for (_path, cutter, r), (_a, got) in zip(areas, out):
            if r.intersects(near):
                path = cutter.cut("intersect", cell)
                if not vector._empty(path):
                    got.append((i, path))
    return out


def _keep(key, make, size):
    with _lock:
        if key in _kept:
            _kept.move_to_end(key)
            return _kept[key][0]
    got = make()
    with _lock:
        _kept[key] = got, size(got)
        while len(_kept) > 1 and (len(_kept) > KEEP or sum(n for _g, n in _kept.values()) > KEEP_POINTS):
            _kept.popitem(last=False)
    return got


def together(layers):
    """layers with the pieces that lie as they were cut (moved by the same since) made one outline again: drawn one by one, their edges
    let what is under them through. All of them: the very outline that was cut."""
    groups, out, times = {}, [], {}
    for l in layers:
        if l.piece is None or l.piece.whole is None or l.stroke is not None and l.width > 0:       # (an outline of its own is to be seen)
            out.append(l)
            continue
        key = (id(l.piece.whole), l.piece.key(), l.alpha, vector._paint_key(l.fill))
        times[key, l.piece.cell] = again = times.get((key, l.piece.cell), 0) + 1
        key = (*key, again)                                     # (the same piece twice in one place is there twice)
        if key in groups:
            groups[key].append(l)
        else:
            groups[key] = [l]
            out.append(groups[key])
    if not groups:
        return layers
    for i, g in enumerate(out):
        if not isinstance(g, list):
            continue
        one = g[0]
        if len(g) == one.piece.whole.count:
            path = one.piece.tf.map(one.piece.whole.layer.path)
        elif len(g) > 1:
            path = pathops.combine("union", [l.path for l in g], 2.0)
        else:
            path = one.path
        out[i] = one if path is one.path else one.styled(path)
    return out


# -- moving --------------------------------------------------------------------------------------------------------------------------------
def _bright(lay):
    """layer filled with a picture -> f(points N x 2) -> how bright it is there, 0 - 1 (nothing: 0); None when it is no picture."""
    if not isinstance(lay.fill, QBrush) or lay.fill.style() != Qt.TexturePattern:
        return None
    img = lay.fill.textureImage()
    inv, ok = lay.fill.transform().inverted()
    if img.isNull() or not ok:
        return None
    k = min(1.0, 512 / max(img.width(), img.height()))
    if k < 1:                                                   # (a piece is asked at its middle: not one grain of the picture)
        small = img.scaled(max(1, round(img.width() * k)), max(1, round(img.height() * k)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        inv = inv * QTransform.fromScale(small.width() / img.width(), small.height() / img.height())
        img = small
    img = img.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 4].reshape(img.height(), img.width(), 4)
    luma = (a[..., :3].astype(np.float32) @ np.array([0.2126, 0.7152, 0.0722], np.float32)) / 255.0

    def at(pts):
        x = inv.m11() * pts[:, 0] + inv.m21() * pts[:, 1] + inv.dx()
        y = inv.m12() * pts[:, 0] + inv.m22() * pts[:, 1] + inv.dy()
        inside = (x >= 0) & (y >= 0) & (x < luma.shape[1]) & (y < luma.shape[0])
        out = np.zeros(len(pts))
        out[inside] = luma[y[inside].astype(int), x[inside].astype(int)]
        return out
    return at


def _along(walk, d):
    """(the point d px along walk, its direction in degrees): past its ends straight on, a closed one round again."""
    if walk.closed:
        d %= walk.length
    a = walk.direction(d)
    p = walk.at(d)
    over = d - walk.length if d > walk.length else min(d, 0.0)
    return p + np.array([math.cos(math.radians(a)), math.sin(math.radians(a))]) * over, a


def moved(layers, where, way=WAYS[0], angle=90.0, distance=60.0, progress=100.0, width=200.0, soft=50.0, follow=True, turn=0.0, scale=100.0,
          opacity=100.0, uneven=0.0, seed=0):
    """沿線移動碎片: the pieces of layers whose middle lies within width px round the lines of `where` moved by distance px, way (WAYS):
    along the line, to angle, off it on both sides, or onto it. soft percent of the way to the edge they move less and less. where can be a
    picture instead (a layer filled with one): the brighter there, the further, only to angle. progress: how much of all this, 0: as they
    were; at 100 the furthest are turned, scaled and faded by turn, scale, opacity. uneven percent: how much less some move than others.
    Layers that were not cut move each by itself."""
    if not layers or not where or progress == 0:
        return list(layers)
    groups = OrderedDict()                                      # (what one cell cut moves as one)
    for i, l in enumerate(layers):
        k = l.piece
        groups.setdefault((id(k.whole) and k.cell, round(k.centre.x(), 3), round(k.centre.y(), 3)) if k is not None else ("", i), []).append(l)
    items = list(groups.values())
    mids = np.array([(c.x(), c.y()) for g in items for c in [g[0].piece.centre if g[0].piece is not None else g[0].path.boundingRect().center()]])
    pictures = [f for f in map(_bright, where) if f is not None]
    if pictures:
        weight = np.max([f(mids) for f in pictures], axis=0)
        way = WAYS[1]
        walks = []
    else:
        walks = [w for l in where for w in vector._walks(l.path) if w.length > 0]
        if not walks:
            return list(layers)
        a = np.concatenate([w.p[:-1] for w in walks])
        b = np.concatenate([w.p[1:] for w in walks])
        owner = np.concatenate([np.full(len(w.p) - 1, i) for i, w in enumerate(walks)])
        start = np.concatenate([w.cum[:-1] for w in walks])
        ab = b - a
        ll = np.maximum((ab ** 2).sum(axis=1), 1e-12)
        far, along, own, foot = np.empty(len(mids)), np.empty(len(mids)), np.empty(len(mids), int), np.empty((len(mids), 2))
        for i, m in enumerate(mids):                            # (one by one: 4000 pieces by 10 000 bits of line at once would be 600 MB)
            t = np.clip(((m - a) * ab).sum(axis=1) / ll, 0.0, 1.0)
            q = a + ab * t[:, None]
            d = ((m - q) ** 2).sum(axis=1)
            j = int(np.argmin(d))
            far[i], along[i], own[i], foot[i] = math.sqrt(d[j]), start[j] + t[j] * math.sqrt(ll[j]), owner[j], q[j]
        half = max(width, 0.0) / 2
        s = min(max(soft / 100.0, 0.0), 1.0)
        if half <= 0:
            weight = np.zeros(len(mids))
        elif s <= 0:
            weight = (far <= half).astype(float)
        else:
            weight = np.clip((1 - far / half) / s, 0.0, 1.0)
            weight = weight * weight * (3 - 2 * weight)
    stay, out = set(), []
    for i, g in enumerate(items):
        k = float(weight[i]) * progress / 100.0 * (1 - uneven / 100.0 * vector._hash01(i, seed))
        if abs(k) < 1e-6:
            stay.update(map(id, g))
            continue
        m, go, more = mids[i], distance * k, 0.0
        if way == WAYS[0]:
            walk = walks[own[i]]
            d0 = float(along[i])
            a0 = walk.direction(d0)
            p1, a1 = _along(walk, d0 + go)
            r = math.radians(a1 - a0)
            off = m - foot[i]
            to = p1 + np.array([off[0] * math.cos(r) - off[1] * math.sin(r), off[0] * math.sin(r) + off[1] * math.cos(r)])
            more = (a1 - a0 + 180.0) % 360.0 - 180.0 if follow else 0.0
        elif way == WAYS[1]:
            to = m + np.array([math.cos(math.radians(angle)), math.sin(math.radians(angle))]) * go
        else:
            off = m - foot[i]
            if far[i] > 1e-6:
                n = off / far[i]
            else:                                               # (right on the line: off it to one side)
                r = math.radians(walks[own[i]].direction(float(along[i])))
                n = np.array([-math.sin(r), math.cos(r)])
            to = m + n * (go if way == WAYS[2] else -min(go, far[i]))
        size = max(1 + (scale / 100.0 - 1) * k, 0.0)
        tf = QTransform().translate(*to).rotate(more + turn * k).scale(size, size).translate(-m[0], -m[1])
        if size <= 0:
            continue
        for l in g:
            one = l.mapped(tf)
            shows = min(max(1 - (1 - opacity / 100.0) * k, 0.0), 1.0)
            if shows <= 0:
                continue
            if isinstance(one.fill, QBrush) or isinstance(one.stroke, QBrush):
                one.alpha *= shows
            elif shows < 1:
                one.fill, one.stroke = vector._faded(one.fill, shows), vector._faded(one.stroke, shows)
            out.append(one)
    return [l for l in layers if id(l) in stay] + out                                           # (those that move over those that stay)
