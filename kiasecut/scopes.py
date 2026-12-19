"""調色示波器 (colour scopes): what the 示波器 panel (ui/scopes_panel.py) draws, worked out from the preview's picture. No Qt here.

Four kinds, as in the grading programs:
  luma      亮度波形: across is the picture left to right, up is how bright (Rec. 709 luma of the gamma values, 0-100 %); every
            pixel adds a little light where it lands, so a level many pixels share glows.
  parade    RGB 分量: the same for red, green and blue, side by side (the picture three times, narrower).
  vector    向量示波器: every pixel at its colour difference (Cb across, Cr up, Rec. 709): how far from the centre is how
            saturated, which way is the hue. Each dot is drawn in the colour of the pixels that land there.
  histogram 直方圖: how many pixels have each level, for luma and for red, green and blue.

The picture is read smaller first (the panel asks for at most READ_W across): a scope shows where most pixels are, not each one.
Every function takes an RGBA (or RGB) uint8 array H x W x 4 and gives arrays; the panel paints them.
"""
import math

import numpy as np

READ_W = 480                    # the picture is read this wide (at most)
LEVELS = 256                    # rows of a waveform, bins of a histogram, cells across the vectorscope
KR, KB = 0.2126, 0.0722         # Rec. 709
KG = 1.0 - KR - KB
SKIN_DEG = 123.0                # the skin tone line (the I line): its angle from the +Cb axis, counter-clockwise
TARGETS = (("R", (0.75, 0.0, 0.0)), ("Mg", (0.75, 0.0, 0.75)), ("B", (0.0, 0.0, 0.75)),
           ("Cy", (0.0, 0.75, 0.75)), ("G", (0.0, 0.75, 0.0)), ("Yl", (0.75, 0.75, 0.0)))   # 75 % colour bars


def luma(rgb):
    """Luma (float32 0-255) of an H x W x 3+ uint8 array."""
    r, g, b = (rgb[..., i].astype(np.float32) for i in range(3))
    return KR * r + KG * g + KB * b


def _glow(counts, pixels_per_column):
    """Counts -> brightness 0-1: a level a fifth of a column's pixels share is full, one pixel is still seen."""
    if pixels_per_column <= 0:
        return np.zeros(counts.shape, np.float32)
    full = max(pixels_per_column * 0.2, 1.0)
    return np.clip(np.sqrt(counts.astype(np.float32) / full), 0.0, 1.0)


def waveform(values, columns):
    """values: H x W levels 0-255 (uint8 or float). -> LEVELS x columns brightness 0-1, row 0 the top (level 255)."""
    h, w = values.shape
    columns = max(1, min(int(columns), w))
    col = (np.arange(w) * columns // w).astype(np.int64)
    lev = np.clip(np.rint(values), 0, LEVELS - 1).astype(np.int64)
    idx = (LEVELS - 1 - lev) * columns + col[None, :]
    counts = np.bincount(idx.ravel(), minlength=LEVELS * columns).reshape(LEVELS, columns).astype(np.float32)
    per = np.bincount(col, minlength=columns).astype(np.float32)        # picture columns in each (not all the same: 480 into 256)
    return _glow(counts * (per.mean() / np.maximum(per, 1.0))[None, :], h * w / columns)


def luma_wave(rgba, columns=LEVELS):
    return waveform(luma(rgba), columns)


def parade(rgba, columns=LEVELS):
    """[red, green, blue] waveforms, each `columns` wide."""
    return [waveform(rgba[..., i], columns) for i in range(3)]


def chroma(r, g, b):
    """(Cb, Cr) of colours 0-1 (scalars or arrays), each -0.5 - 0.5 (Rec. 709)."""
    y = KR * r + KG * g + KB * b
    return (b - y) / (2 * (1 - KB)), (r - y) / (2 * (1 - KR))


def vectorscope(rgba, size=LEVELS):
    """-> (brightness size x size 0-1, colour size x size x 3 uint8): x is Cb (left -0.5, right 0.5), row 0 is Cr 0.5 (top)."""
    rgb = rgba[..., :3].reshape(-1, 3)
    f = rgb.astype(np.float32) / 255.0
    cb, cr = chroma(f[:, 0], f[:, 1], f[:, 2])
    x = np.clip(((cb + 0.5) * size).astype(np.int64), 0, size - 1)
    y = np.clip(((0.5 - cr) * size).astype(np.int64), 0, size - 1)
    idx = y * size + x
    n = size * size
    counts = np.bincount(idx, minlength=n)
    colour = np.empty((n, 3), np.float32)
    for i in range(3):
        colour[:, i] = np.bincount(idx, weights=f[:, i], minlength=n)
    seen = counts > 0
    colour[seen] /= counts[seen, None]
    top = colour.max(axis=1, keepdims=True)          # each dot's own hue, as bright as it can be: the brightness is the count's
    colour = np.where(top > 1e-6, colour / np.maximum(top, 1e-6), 1.0)
    colour = (0.35 + 0.65 * colour) * 255.0          # (a little white in: a dark blue dot is still seen)
    glow = _glow(counts.reshape(size, size), len(idx) / 40.0)
    return glow, colour.reshape(size, size, 3).astype(np.uint8)


def target_points():
    """[(name, cb, cr)] of the 75 % colour bars, where the vectorscope's boxes are drawn."""
    return [(name, *chroma(*c)) for name, c in TARGETS]


def skin_line():
    """(cb, cr) of the skin tone line's end at the scope's rim (0.5 from the centre)."""
    a = math.radians(SKIN_DEG)
    return 0.5 * math.cos(a), 0.5 * math.sin(a)


def histogram(rgba):
    """{"y" / "r" / "g" / "b": LEVELS counts, scaled 0-1 together (the tallest bar of any is 1; the two ends, often piled up
    by clipping, do not set the scale)}."""
    out = {"y": np.bincount(np.clip(np.rint(luma(rgba)), 0, 255).astype(np.int64).ravel(), minlength=LEVELS)}
    for i, k in enumerate("rgb"):
        out[k] = np.bincount(rgba[..., i].ravel(), minlength=LEVELS)
    top = max(float(v[1:-1].max()) for v in out.values()) or 1.0
    return {k: np.clip(v.astype(np.float32) / top, 0.0, 1.0) for k, v in out.items()}

