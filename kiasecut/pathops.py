"""路徑運算 (boolean operations on outlines) that stay quick on any path.

Qt's QPainterPath.united / subtracted / intersected grow far faster than the points of a path that crosses itself: one of
800 points in a boolean group took ~30 s, 1500 points minutes, and the program stood still meanwhile (Qt keeps Python's
lock all that time, so not even another thread can go on). Here the outlines are flattened into polygons (curves to lines
finer than a pixel at the scale they are drawn at) and combined by Clipper (Angus Johnson's polygon clipper, Boost
licence, through the pyclipper package). Where pyclipper is not there (a build without it) Qt's operations are used as
before.

Results are kept (keyed by what went in: the outlines, their fill rules, the operation and the flattening), so a group
that does not change is not worked out again on every frame - dragging an operand works it out once per change.

    path = pathops.combine("subtract", [a, b, c], scale=2.0)     # a minus b minus c, for drawing at 2 px per unit
"""
import hashlib
import math
import threading
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QByteArray, QDataStream, QIODevice, Qt
from PySide6.QtGui import QPainterPath, QTransform

try:
    import pyclipper
except Exception:                                   # (not installed / not built for this platform: Qt's operations)
    pyclipper = None

OPS = ("union", "subtract", "intersect", "xor")
UNIT = 1024                     # Clipper works on whole numbers: 1/1024 of a unit (a canvas px)
FLAT = 4                        # curves flattened to within 0.5 / (FLAT * scale) units (Qt flattens to 0.5 at the scale given)
LIMIT = 2.0 ** 60 / UNIT        # outlines reaching further than this (units) go to Qt (Clipper's numbers end at 2^62)
KEEP = 64                       # results kept (at most)
KEEP_POINTS = 4_000_000         # and points in them all (~100 MB): a path crossing itself everywhere can give millions
_cache = OrderedDict()
_lock = threading.Lock()
stats = {"clipper": 0, "qt": 0, "kept": 0}          # (how results were got: for tests and tools/stress.py)

_ELEM = np.dtype([("type", ">i4"), ("x", ">f8"), ("y", ">f8")])


def available():
    """Whether the quick operations (Clipper) are there."""
    return pyclipper is not None


def flatness(scale):
    """The flattening factor for drawing at `scale` px per unit: a power of 2 at or above it (so zooming changes it - and
    works the result out again - only at each doubling), times FLAT."""
    s = scale if (scale and math.isfinite(scale) and scale > 0) else 1.0
    return FLAT * 2.0 ** max(0, math.ceil(math.log2(min(max(s, 1.0), 4096.0)) - 1e-9))


# -- QPainterPath <-> polygons -----------------------------------------------------------------------------------------------
def _bytes(obj):
    ba = QByteArray()
    s = QDataStream(ba, QIODevice.WriteOnly)
    s << obj
    return bytes(ba)


def polygons(path, flat=FLAT):
    """The subpaths of QPainterPath path as float64 arrays of points (n x 2), curves flattened to within 0.5 / flat units."""
    out = []
    if path.isEmpty():
        return out
    k = float(flat)
    ba = QByteArray()
    s = QDataStream(ba, QIODevice.WriteOnly)
    for poly in path.toSubpathPolygons(QTransform.fromScale(k, k)):
        s << poly
    data = bytes(ba)
    at = 0
    while at < len(data):
        n = int.from_bytes(data[at:at + 4], "big")
        pts = np.frombuffer(data, ">f8", 2 * n, at + 4).reshape(n, 2)
        at += 4 + 16 * n
        if n >= 3:
            out.append(pts.astype(np.float64) / k)
    return out


def path_of(polys, fill=Qt.OddEvenFill):
    """A QPainterPath of closed polygons (arrays or lists of n x 2 points), built in one go."""
    polys = [np.asarray(p, np.float64).reshape(-1, 2) for p in polys if len(p) >= 3]
    path = QPainterPath()
    path.setFillRule(fill)
    if not polys:
        return path
    total = sum(len(p) + 1 for p in polys)
    rec = np.empty(total, _ELEM)
    at = 0
    for p in polys:
        n = len(p)
        rec["type"][at] = 0                             # MoveToElement, LineToElement..., back to the start
        rec["type"][at + 1:at + n + 1] = 1
        rec["x"][at:at + n], rec["y"][at:at + n] = p[:, 0], p[:, 1]
        rec["x"][at + n], rec["y"][at + n] = p[0, 0], p[0, 1]
        at += n + 1
    last = total - len(polys[-1]) - 1
    data = (np.array([total], ">i4").tobytes() + rec.tobytes()
            + np.array([last, 0 if fill == Qt.OddEvenFill else 1], ">i4").tobytes())
    ba = QByteArray(data)                               # (kept while the stream reads it)
    s = QDataStream(ba, QIODevice.ReadOnly)
    s >> path
    return path


# -- combining -----------------------------------------------------------------------------------------------------------
# Two ways. Clipper as it is, for outlines as people draw them: a clean result (outer edges and holes, nothing
# overlapping - what 轉成路徑 turns into a path, and what anti-aliases right). And for heavy ones - a path crossing itself
# everywhere, or one of tens of thousands of points - _heavy_step: Clipper's differences and intersections only, a piece
# at a time. The clean inside of a path crossing itself everywhere is a checkerboard of a million points whose pieces
# touch at every crossing; Clipper's union and XOR of it took from seconds to minutes (and such a result as the next
# operand ten minutes and more: the hang of test_stress_boolean_paths on main), its difference and intersection a second.
HEAVY_POINTS = 20000            # an outline of more points than this is heavy
HEAVY_CROSSINGS = 5000          # and so is one whose edges cross each other more often than this (estimated)


def _rule(path):
    return pyclipper.PFT_EVENODD if path.fillRule() == Qt.OddEvenFill else pyclipper.PFT_NONZERO


def _ints(path, flat):
    return [np.rint(p * UNIT).astype(np.int64) for p in polygons(path, flat)]


def _execute(ct, subj, subj_rule, clip=(), clip_rule=None):
    c = pyclipper.Pyclipper()
    added = False
    for paths, kind in ((subj, pyclipper.PT_SUBJECT), (clip, pyclipper.PT_CLIP)):
        for p in paths:
            try:
                c.AddPath(p.tolist(), kind, True)
                added = True
            except pyclipper.ClipperException:          # (no area: all on one line / one point)
                pass
    if not added:
        return []
    got = c.Execute(ct, subj_rule, subj_rule if clip_rule is None else clip_rule)
    return [np.array(p, np.int64) for p in got]


def crossings(polys, pairs=50_000, rng=None):
    """About how many times the edges of polygons polys (arrays of points) cross each other: all pairs when there are
    few edges, else a sample of them."""
    if not polys:
        return 0
    a = np.concatenate([np.asarray(p, np.float64) for p in polys])
    b = np.concatenate([np.roll(np.asarray(p, np.float64), -1, 0) for p in polys])
    n = len(a)
    if n < 4:
        return 0
    rng = rng or np.random.default_rng(0)
    if n * (n - 1) // 2 <= pairs:
        i, j = np.triu_indices(n, 1)
        scale = 1.0
    else:
        i, j = rng.integers(0, n, pairs), rng.integers(0, n, pairs)
        scale = n * (n - 1) / 2 / pairs
    cr = lambda o, p, q: (p[:, 0] - o[:, 0]) * (q[:, 1] - o[:, 1]) - (p[:, 1] - o[:, 1]) * (q[:, 0] - o[:, 0])
    d1, d2 = cr(a[i], b[i], a[j]), cr(a[i], b[i], b[j])
    d3, d4 = cr(a[j], b[j], a[i]), cr(a[j], b[j], b[i])
    hit = (d1 * d2 < 0) & (d3 * d4 < 0)                 # (strictly: edges meeting at an end do not count)
    return float(hit.sum()) * scale


def _heavy(polys):
    return sum(len(p) for p in polys) > HEAVY_POINTS or crossings(polys) > HEAVY_CROSSINGS


CLEAN_HOLES = 50_000            # B − A of a heavy A: clean while A ∩ B has at most this many points
PIECE_POINTS = 4096             # points in one piece handed to Clipper (at most, where it can be)


def _boxes(polys):
    """(n, 4) array of each polygon's box: x0, y0, x1, y1."""
    if not polys:
        return np.zeros((0, 4), np.int64)
    pts = np.concatenate(polys)
    starts = np.concatenate([[0], np.cumsum([len(p) for p in polys])[:-1]])
    return np.concatenate([np.minimum.reduceat(pts, starts), np.maximum.reduceat(pts, starts)], 1)


def _loops(p, k, depth=0):
    """Polygon p (more than k points) as the loops it is made of, at most k points each where it can be: where p comes back
    to a point it has been at, the part between is a closed loop of its own, and filled odd-even the loops XOR back to p -
    no new edges. Clipper's results go round many small pieces touching at points as one polygon (a checkerboard: a
    million points), and Clipper takes minutes over such a polygon; its loops it takes in no time."""
    out = []
    for _ in range(64):
        n = len(p)
        if n <= k:
            break
        order = np.lexsort((np.arange(n), p[:, 1], p[:, 0]))
        sp = p[order]
        same = np.all(sp[1:] == sp[:-1], axis=1)
        i, j = order[:-1][same], order[1:][same]        # (one point's visits one after the other: i < j)
        if not len(i):
            break
        size = j - i
        for least in (k // 4, k // 32, 3, None):        # (big loops of at most k points first; then any)
            pick = (size >= least) & (size <= k) if least else size >= 3
            if pick.any():
                break
        i, j = i[pick], j[pick]
        if not len(i):
            break
        by_end = np.argsort(j, kind="stable")
        keep = np.ones(n, bool)
        last = -1
        for a, b in zip(i[by_end].tolist(), j[by_end].tolist()):
            if a >= last:                               # (loops that do not overlap: each one taken out leaves p closed)
                loop = p[a:b]
                out += _loops(loop, k, depth + 1) if len(loop) > k and depth < 8 else [loop]
                keep[a:b] = False
                last = b
        p = p[keep]
    if len(p) >= 3:
        out.append(p)
    return out


def _pieces(polys):
    """polys (a list) in pieces of nearby polygons, each at most PIECE_POINTS points (or one polygon)."""
    order = np.argsort(_boxes(polys)[:, 0], kind="stable")
    piece, n = [], 0
    for i in order:
        p = polys[i]
        if piece and n + len(p) > PIECE_POINTS:
            yield piece
            piece, n = [], 0
        piece.append(p)
        n += len(p)
    if piece:
        yield piece


def _where(parts, shape):
    """For each polygon of parts: 1 when it is all inside shape (polygons filled odd-even), -1 all outside, 0 when its box
    meets the box of one of shape's edges (it may cross shape's outline: Clipper's to say)."""
    pb = _boxes(parts)
    a = np.concatenate(shape).astype(np.float64)
    b = np.concatenate([np.roll(p, -1, 0) for p in shape]).astype(np.float64)
    elo, ehi = np.minimum(a, b), np.maximum(a, b)
    out = np.zeros(len(parts), np.int64)
    step = max(1, 2_000_000 // max(len(a), 1))
    for s0 in range(0, len(parts), step):
        q = pb[s0:s0 + step].astype(np.float64)
        meets = ((q[:, None, 0] <= ehi[None, :, 0]) & (q[:, None, 2] >= elo[None, :, 0])
                 & (q[:, None, 1] <= ehi[None, :, 1]) & (q[:, None, 3] >= elo[None, :, 1])).any(1)
        px = np.array([parts[i][0, 0] for i in range(s0, s0 + len(q))], np.float64)
        py = np.array([parts[i][0, 1] for i in range(s0, s0 + len(q))], np.float64)
        up = (a[None, :, 1] > py[:, None]) != (b[None, :, 1] > py[:, None])     # (a ray to the right: odd-even)
        dy = np.where(b[:, 1] == a[:, 1], 1.0, b[:, 1] - a[:, 1])
        xs = a[None, :, 0] + (py[:, None] - a[None, :, 1]) * (b[None, :, 0] - a[None, :, 0]) / dy[None, :]
        odd = (np.count_nonzero(up & (px[:, None] < xs), axis=1) % 2) == 1
        out[s0:s0 + len(q)] = np.where(meets, 0, np.where(odd, 1, -1))
    return out


def _heavy_step(op, a, a_rule, b, b_rule):
    """Polygons of a op b (each filled by its rule) for heavy outlines, made only of Clipper's differences and
    intersections - which stay quick where its union and XOR of a path crossing itself everywhere took up to minutes:
        A ∪ B = (A − B) + B,   A ⊕ B = (A − B) + B + (A ∩ B),   B − A = B − (A ∩ B)
    (the last two of the XOR overlap, filled odd-even; and B − A, where A ∩ B is a checkerboard of more than CLEAN_HOLES
    points, is B + (A ∩ B) the same way). Otherwise the parts do not overlap (they anti-alias as one outline). The operand of more points is taken apart into
    the loops it is made of (_loops); those away from the other operand are left as they are, the rest handed to Clipper
    a piece at a time."""
    eo = pyclipper.PFT_EVENODD
    first = sum(len(p) for p in a) >= sum(len(p) for p in b)
    big, big_rule, small, small_rule = (a, a_rule, b, b_rule) if first else (b, b_rule, a, a_rule)
    if big_rule != eo:
        big = _execute(pyclipper.CT_UNION, big, big_rule)
    small = _execute(pyclipper.CT_UNION, small, small_rule) if small else []        # (clean: its own outline)
    if not small:
        return [] if op == "intersect" or (op == "subtract" and not first) else list(big)
    parts = []
    for p in big:
        parts += _loops(p, PIECE_POINTS) if len(p) > PIECE_POINTS else [p]
    if not parts:
        return [] if op in ("intersect", "subtract") and first or op == "intersect" else list(small)
    where = _where(parts, small)                         # (-1 outside small, 1 inside, 0 across its edge)
    outside = [p for p, w in zip(parts, where) if w < 0]
    inside = [p for p, w in zip(parts, where) if w > 0]
    near = [p for p, w in zip(parts, where) if w == 0]  # (only these need Clipper)

    def big_minus_small():
        out = list(outside)
        for piece in _pieces(near) if near else ():
            out += _execute(pyclipper.CT_DIFFERENCE, piece, eo, small, eo)
        return out

    def both():
        out = list(inside)
        for piece in _pieces(near) if near else ():
            out += _execute(pyclipper.CT_INTERSECTION, piece, eo, small, eo)
        return out

    def small_minus_big():
        if not near and not inside:
            return list(small)
        cells = both()                                  # (clean, and only what of big is inside small)
        if sum(len(p) for p in cells) <= CLEAN_HOLES:
            return _execute(pyclipper.CT_DIFFERENCE, small, eo, cells, eo)
        # small with a checkerboard of touching holes in it took Clipper up to half a minute: small XOR the cells instead -
        # the same region, quick; the two overlap, so where small's edge runs over filled cells its anti-aliased edge
        # pixels are off
        return list(small) + cells

    if op == "intersect":
        return both()
    if op == "union":
        return big_minus_small() + list(small)
    if op == "xor":                                     # (B − A = B ⊕ (A ∩ B): overlapping only over filled parts, it
        return big_minus_small() + list(small) + both()  # anti-aliases right but where both outlines cross in a pixel)
    return big_minus_small() if first else small_minus_big()


def _clipper(op, qpaths, flat):
    ints = [_ints(q, flat) for q in qpaths]
    rules = [_rule(q) for q in qpaths]
    eo, nz = pyclipper.PFT_EVENODD, pyclipper.PFT_NONZERO
    ct = {"union": pyclipper.CT_UNION, "subtract": pyclipper.CT_DIFFERENCE, "intersect": pyclipper.CT_INTERSECTION,
          "xor": pyclipper.CT_XOR}[op]
    try:
        if any(_heavy(p) for p in ints):
            got, rule = ints[0], rules[0]
            for p, r in zip(ints[1:], rules[1:]):
                got = _heavy_step(op, got, rule, p, r)
                rule = eo
            return path_of([p / UNIT for p in got])
        if op == "union" and len(ints) > 4:
            # many outlines: each on its own (by its fill rule: outer edges one way round, holes the other), then all at once
            parts = []
            for p, r in zip(ints, rules):
                parts += _execute(pyclipper.CT_UNION, p, r) if p else []
            got = _execute(pyclipper.CT_UNION, parts, nz) if parts else []
        else:
            got, rule = ints[0], rules[0]
            for p, r in zip(ints[1:], rules[1:]):
                got = _execute(ct, got, rule, p, r)
                rule = eo
    except pyclipper.ClipperException:
        return None
    return path_of([p / UNIT for p in got])


def _qt(op, qpaths):
    path = qpaths[0]
    for other in qpaths[1:]:
        if op == "subtract":
            path = path.subtracted(other)
        elif op == "intersect":
            path = path.intersected(other)
        elif op == "xor":
            path = path.united(other).subtracted(path.intersected(other))
        else:
            path = path.united(other)
    return path


def _reach(qpaths):
    r = 0.0
    for q in qpaths:
        b = q.boundingRect()
        r = max(r, abs(b.left()), abs(b.right()), abs(b.top()), abs(b.bottom()))
    return r


def _apart(qpaths):
    """Whether no two of the outlines' bounding boxes meet: Qt then answers at once, with the outlines as they are (a
    union is both, a difference the first, an intersection nothing), however heavy each is."""
    boxes = [q.boundingRect() for q in qpaths]
    if len({q.fillRule() for q in qpaths}) > 1:         # (the result has one fill rule: outlines filled differently are worked out)
        return False
    return len(boxes) <= 16 and not any(a.intersects(b) or a.isEmpty() or b.isEmpty()
                                        for i, a in enumerate(boxes) for b in boxes[i + 1:])


def combine(op, qpaths, scale=1.0):
    """The QPainterPath of boolean operation op ("union", "subtract", "intersect", "xor") over qpaths, in order (the first
    minus / with / ... the next, then the next ...), each outline filled by its own fill rule. scale: px per unit where the
    result is drawn (curves are flattened finer for larger scales). Only one path: it as it is. The paths must be all
    numbers (vector.combine_paths sees to it)."""
    op = op if op in OPS else "union"
    qpaths = list(qpaths)
    if not qpaths:
        return QPainterPath()
    if len(qpaths) == 1:
        return qpaths[0]
    if _apart(qpaths):                                  # (nothing to work out, and nothing flattened: the outlines keep
        stats["qt"] += 1                                # their curves - 轉成路徑 of them gives handles, not hundreds of corners)
        return _qt(op, qpaths)
    flat = flatness(scale)
    quick = pyclipper is not None and _reach(qpaths) < LIMIT
    h = hashlib.sha1()
    for q in qpaths:
        b = _bytes(q)
        h.update(len(b).to_bytes(8, "little") + b)
    key = (op, flat if quick else 0.0, h.digest())
    with _lock:
        got = _cache.get(key)
        if got is not None:
            _cache.move_to_end(key)
            stats["kept"] += 1
            return QPainterPath(got)
    got = _clipper(op, qpaths, flat) if quick else None
    if got is None:
        got = _qt(op, qpaths)
        stats["qt"] += 1
    else:
        stats["clipper"] += 1
    with _lock:
        _cache[key] = got
        total = sum(p.elementCount() for p in _cache.values())
        while len(_cache) > 1 and (len(_cache) > KEEP or total > KEEP_POINTS):
            total -= _cache.popitem(last=False)[1].elementCount()
    return QPainterPath(got)


class Cutter:
    """One area that many small outlines are cut with (平鋪's tiles): it is flattened and looked over once, and each outline is worked
    out against only the loops of it that come near. cut(op, path): what combine(op, [path, area]) gives, op "intersect" or "subtract"."""

    def __init__(self, area):
        self.area, self.ints = area, None
        if pyclipper is not None and _reach([area]) < LIMIT:
            ints = _ints(area, flatness(1.0))
            if not _heavy(ints):
                self.ints, self.boxes, self.rule = ints, _boxes(ints), _rule(area)

    def cut(self, op, path):
        if self.ints is not None and _reach([path]) < LIMIT:
            mine = _ints(path, flatness(1.0))
            count = sum(len(p) for p in mine)
            if count * (count - 1) // 2 <= HEAVY_CROSSINGS or not _heavy(mine):
                if not mine:
                    return QPainterPath()
                own = _boxes(mine)
                lo, hi = own[:, :2].min(0), own[:, 2:].max(0)
                near = np.nonzero((self.boxes[:, 0] <= hi[0]) & (self.boxes[:, 2] >= lo[0]) & (self.boxes[:, 1] <= hi[1]) & (self.boxes[:, 3] >= lo[1]))[0]
                try:
                    got = _execute(pyclipper.CT_INTERSECTION if op == "intersect" else pyclipper.CT_DIFFERENCE, mine, _rule(path),
                                   [self.ints[i] for i in near], self.rule)
                    return path_of([p / UNIT for p in got])
                except pyclipper.ClipperException:
                    pass
        return combine(op, [path, self.area])


def forget():
    """Drop the kept results (tests; memory)."""
    with _lock:
        _cache.clear()
