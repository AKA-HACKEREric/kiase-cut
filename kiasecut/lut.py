"""LUT (look-up tables): .cube files read and written, a table applied on the CPU (export, tests), and the textures the shaders
sample (a filter parameter of type "lut": fx.py binds the file's table as a 3D texture).

A .cube (Adobe / Resolve) holds TITLE, LUT_1D_SIZE n or LUT_3D_SIZE n, DOMAIN_MIN / DOMAIN_MAX r g b (0 0 0 / 1 1 1 when absent),
then the rows "r g b": for a 3D table red changes fastest, then green, then blue. A 1D table is a curve per channel; for the shader
it is made a 3D one (ONE_D_AS_3D a side), which applies it the same between its points up to the trilinear blend.

table(path) -> Table(size, data float32 (n, n, n, 3) indexed [b, g, r], lo, hi), cached by the file's path and time of change.
"""
import os

import numpy as np

from .i18n import tr

ONE_D_AS_3D = 65
MAX_SIZE = 256


class LutError(ValueError):
    pass


class Table:
    __slots__ = ("size", "data", "lo", "hi", "title")

    def __init__(self, size, data, lo=(0.0, 0.0, 0.0), hi=(1.0, 1.0, 1.0), title=""):
        self.size, self.data, self.title = int(size), np.ascontiguousarray(data, np.float32), title
        self.lo, self.hi = tuple(float(x) for x in lo), tuple(float(x) for x in hi)


def parse_cube(text):
    """Table of a .cube file's text (a 1D one already made 3D), or LutError."""
    size1 = size3 = None
    lo, hi, title = [0.0] * 3, [1.0] * 3, ""
    rows = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        word = line.split(None, 1)[0].upper()
        rest = line[len(word):].strip()
        try:
            if word == "TITLE":
                title = rest.strip().strip('"')
            elif word == "LUT_1D_SIZE":
                size1 = int(rest)
            elif word == "LUT_3D_SIZE":
                size3 = int(rest)
            elif word == "DOMAIN_MIN":
                lo = [float(x) for x in rest.split()[:3]]
            elif word == "DOMAIN_MAX":
                hi = [float(x) for x in rest.split()[:3]]
            elif word in ("LUT_1D_INPUT_RANGE", "LUT_3D_INPUT_RANGE"):      # (Resolve's older spelling of the domain: one min, one max)
                a, b = (float(x) for x in rest.split()[:2])
                lo, hi = [a] * 3, [b] * 3
            elif word[0].isdigit() or word[0] in "+-.":
                rows.append([float(x) for x in line.split()[:3]])
        except (ValueError, IndexError) as exc:
            raise LutError(tr("看不懂這一行：{line}").format(line=line)) from exc
    if any(len(r) != 3 for r in rows):
        raise LutError(tr("每一行要有三個數字（紅 綠 藍）"))
    if size3:
        if not 2 <= size3 <= MAX_SIZE or len(rows) != size3 ** 3:
            raise LutError(tr("3D LUT 的大小是 {n}，應該有 {want} 行，卻有 {got} 行").format(n=size3, want=size3 ** 3, got=len(rows)))
        data = np.array(rows, np.float32).reshape(size3, size3, size3, 3)          # (rows: red fastest -> [b, g, r])
        return Table(size3, data, lo, hi, title)
    if size1:
        if not 2 <= size1 <= 65536 or len(rows) != size1:
            raise LutError(tr("1D LUT 的大小是 {n}，卻有 {got} 行").format(n=size1, got=len(rows)))
        curve = np.array(rows, np.float32)
        n = ONE_D_AS_3D
        x = np.linspace(0.0, 1.0, n, dtype=np.float32)
        pos = np.linspace(0.0, 1.0, size1, dtype=np.float32)
        r, g, b = (np.interp(x, pos, curve[:, i]).astype(np.float32) for i in range(3))
        data = np.empty((n, n, n, 3), np.float32)
        data[..., 0] = r[None, None, :]
        data[..., 1] = g[None, :, None]
        data[..., 2] = b[:, None, None]
        return Table(n, data, lo, hi, title)
    raise LutError(tr("不是 .cube 檔：沒有 LUT_3D_SIZE 或 LUT_1D_SIZE"))


_cache = {}


def table(path):
    """Table of a .cube file (cached while the file is unchanged), or LutError."""
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError as exc:
        raise LutError(tr("找不到 LUT 檔：{path}").format(path=path)) from exc
    got = _cache.get(path)
    if got is not None and got[0] == stamp:
        return got[1]
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            t = parse_cube(fh.read())
    except OSError as exc:
        raise LutError(tr("讀不到 LUT 檔：{path}").format(path=path)) from exc
    if len(_cache) > 16:
        _cache.clear()
    _cache[path] = (stamp, t)
    return t


def apply(t, rgb):
    """rgb (... x 3 float, 0 - 1 or the table's domain) through table t, trilinear (as the GPU samples it)."""
    rgb = np.asarray(rgb, np.float32)
    lo, hi = np.array(t.lo, np.float32), np.array(t.hi, np.float32)
    n = t.size
    x = np.clip((rgb - lo) / np.maximum(hi - lo, 1e-9), 0.0, 1.0) * (n - 1)
    i0 = np.clip(np.floor(x).astype(np.int64), 0, n - 2)
    f = x - i0
    r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]
    fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]
    d = t.data

    def at(db, dg, dr):
        return d[b0 + db, g0 + dg, r0 + dr]
    c00 = at(0, 0, 0) * (1 - fr) + at(0, 0, 1) * fr
    c01 = at(0, 1, 0) * (1 - fr) + at(0, 1, 1) * fr
    c10 = at(1, 0, 0) * (1 - fr) + at(1, 0, 1) * fr
    c11 = at(1, 1, 0) * (1 - fr) + at(1, 1, 1) * fr
    c0 = c00 * (1 - fg) + c01 * fg
    c1 = c10 * (1 - fg) + c11 * fg
    return c0 * (1 - fb) + c1 * fb


def grid(n):
    """The n^3 input colours of a 3D table, in .cube row order (red fastest): (n^3, 3) float32."""
    x = np.linspace(0.0, 1.0, n, dtype=np.float32)
    b, g, r = np.meshgrid(x, x, x, indexing="ij")
    return np.stack([r, g, b], -1).reshape(-1, 3)


def cube_text(rows, n, title="KiaseCut"):
    """A .cube file's text of n^3 output colours (rows in grid(n)'s order)."""
    out = [f'TITLE "{title}"', "# made by KiaseCut", f"LUT_3D_SIZE {n}", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    out += [f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in np.asarray(rows, np.float64).reshape(-1, 3)]
    return "\n".join(out) + "\n"


def write_cube(path, rows, n, title="KiaseCut"):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(cube_text(rows, n, title))
    os.replace(tmp, path)
    return path


# ----- a clip's grade as a .cube ----------------------------------------------------------------------------------------------
EXPORT_SIZE = 33


def pointwise(e):
    """Whether effect e only changes each pixel's colour by itself (a colour grade): what a LUT can hold. A blur, a glow, a
    picture moved... spread the colours of one place to others: those are left out of a LUT."""
    from . import fuse, fx
    from . import nodegraph as ng
    if e.get("disabled") or e.get("enabled") is False:
        return None
    if e.get("filter") == fx.GRAPH:
        g = e.get("graph") or {}
        for node in (g.get("nodes") or {}).values():
            if node.get("type") == ng.FILTER:
                d = fx.for_node(node)
                if not (getattr(d, "cpu_only", False) or fuse.can_fuse(d) or any(p.type == "lut" for p in d.params)):
                    return False
            elif node.get("type") not in (ng.INPUT, ng.OUTPUT, ng.REROUTE, ng.FRAME, ng.PARAMS, ng.VIEWER):
                return False
        return not e.get("sources")
    d = fx.get(e.get("filter", ""))
    if d is None or d.error:
        return False
    if e.get("sources"):
        return False
    return any(p.type == "lut" for p in d.params) or fuse.can_fuse(d) or e.get("filter") == "builtin:log_convert"


def grade_rows(renderer, effects, t, n=EXPORT_SIZE):
    """(rows: n^3 colours, the grid through the effects; names of the effects left out). renderer: render.Renderer."""
    import copy
    from PySide6.QtGui import QTransform
    from . import fx
    from .render import array_to_image, image_to_array
    used, left = [], []
    for e in effects:
        ok = pointwise(e)
        if ok is None:
            continue
        if ok:
            e = copy.deepcopy(e)
            e.pop("mask", None)                           # (a mask is a place: a LUT has none)
            used.append(e)
        else:
            d = fx.get(e.get("filter", ""))
            left.append(d.name if d is not None else str(e.get("filter")))
    g = grid(n)
    side = int(np.ceil(np.sqrt(len(g))))
    arr = np.zeros((side * side, 4), np.uint8)
    arr[:len(g), :3] = np.round(g * 255)
    arr[:, 3] = 255
    img = array_to_image(arr.reshape(side, side, 4))
    out = renderer.run_effects(used, img, t, 1, 30.0, QTransform(), (side, side), 1.0)
    got = image_to_array(out).reshape(-1, 4)[:len(g), :3] / 255.0
    return got, left
