"""Camera Log formats: their published curves (code value -> scene linear) and gamuts, as the Log 轉換 effect
(filters/log_convert.glsl) applies them - this is the same on the CPU, for the tests and for making .cube files. Code values are
0 - 1 (full range: what a decoded video gives); linear is scene light (0.18: an 18 % grey card).

Sources: Sony S-Log3 / S-Gamut3.Cine (technical summary, 2016); Panasonic V-Log / V-Gamut (reference manual, 2014); Canon Log 3
(white paper, v1.2); ARRI LogC3 EI 800 and LogC4 (white papers); Fujifilm F-Log / F-Log2 (data sheets); Nikon N-Log (white paper);
Apple Log (profile white paper, 2023); DJI D-Log (D-Log / D-Gamut white paper). The matrices to Rec.709 are worked out from each
gamut's primaries and D65 (colour_matrix): S-Gamut3.Cine's matches Sony's published one.
"""
import math

import numpy as np

CAMERAS = (  # (menu label, curve key, gamut key)
    ("Sony S-Log3 / S-Gamut3.Cine", "slog3", "sgamut3cine"),
    ("Panasonic V-Log", "vlog", "vgamut"),
    ("Canon Log 3", "clog3", "cinema"),
    ("ARRI LogC3 (EI 800)", "logc3", "awg3"),
    ("ARRI LogC4", "logc4", "awg4"),
    ("Fujifilm F-Log", "flog", "rec2020"),
    ("Fujifilm F-Log2", "flog2", "rec2020"),
    ("Nikon N-Log", "nlog", "rec2020"),
    ("DJI D-Log", "dlog", "dgamut"),
    ("Apple Log", "applelog", "rec2020"),
)
PRIMARIES = {
    "rec709": ((0.64, 0.33), (0.30, 0.60), (0.15, 0.06)),
    "sgamut3cine": ((0.766, 0.275), (0.225, 0.800), (0.089, -0.087)),
    "vgamut": ((0.730, 0.280), (0.165, 0.840), (0.100, -0.030)),
    "cinema": ((0.740, 0.270), (0.170, 1.140), (0.080, -0.100)),
    "awg3": ((0.6840, 0.3130), (0.2210, 0.8480), (0.0861, -0.1020)),
    "awg4": ((0.7347, 0.2653), (0.1424, 0.8576), (0.0991, -0.0308)),
    "rec2020": ((0.708, 0.292), (0.170, 0.797), (0.131, 0.046)),
    "dgamut": ((0.71, 0.31), (0.21, 0.88), (0.09, -0.08)),
}
D65 = (0.3127, 0.3290)


def _to_xyz(prim, white=D65):
    xyz = np.array([[x / y, 1.0, (1 - x - y) / y] for x, y in prim]).T
    w = np.array([white[0] / white[1], 1.0, (1 - white[0] - white[1]) / white[1]])
    return xyz * np.linalg.solve(xyz, w)


def colour_matrix(gamut):
    """3x3: linear RGB of `gamut` -> linear Rec.709 (both D65)."""
    return np.linalg.inv(_to_xyz(PRIMARIES["rec709"])) @ _to_xyz(PRIMARIES[gamut])


# ----- curves: code value (0 - 1) -> scene linear ----------------------------------------------------------------------------
def slog3(x):
    c = x * 1023.0
    return np.where(c >= 171.2102946929, np.power(10.0, (c - 420.0) / 261.5) * (0.18 + 0.01) - 0.01,
                    (c - 95.0) * 0.01125 / (171.2102946929 - 95.0))


def vlog(x):
    return np.where(x < 0.181, (x - 0.125) / 5.6, np.power(10.0, (x - 0.598206) / 0.241514) - 0.00873)


def clog3(x):
    return 0.9 * np.where(x < 0.097465473, -(np.power(10.0, (0.12783901 - x) / 0.36726845) - 1.0) / 14.98325,
                          np.where(x <= 0.15277891, (x - 0.12512219) / 1.9754798,
                                   (np.power(10.0, (x - 0.12240537) / 0.36726845) - 1.0) / 14.98325))


def logc3(x):
    a, b, c, d, e, f, cut = 5.555556, 0.052272, 0.247190, 0.385537, 5.367655, 0.092809, 0.010591
    return np.where(x > e * cut + f, (np.power(10.0, (x - d) / c) - b) / a, (x - f) / e)


_LC4_A = (2.0 ** 18 - 16.0) / 117.45
_LC4_B = (1023.0 - 95.0) / 1023.0
_LC4_C = 95.0 / 1023.0
_LC4_S = (7.0 * math.log(2.0) * 2.0 ** (7.0 - 14.0 * _LC4_C / _LC4_B)) / (_LC4_A * _LC4_B)
_LC4_T = (2.0 ** (14.0 * (-_LC4_C / _LC4_B) + 6.0) - 64.0) / _LC4_A


def logc4(x):
    return np.where(x >= 0.0, (np.power(2.0, 14.0 * (x - _LC4_C) / _LC4_B + 6.0) - 64.0) / _LC4_A, x * _LC4_S + _LC4_T)


def flog(x):
    a, b, c, d, e, f, cut = 0.555556, 0.009468, 0.344676, 0.790453, 8.735631, 0.092864, 0.100537775223865
    return np.where(x >= cut, (np.power(10.0, (x - d) / c) - b) / a, (x - f) / e)


def flog2(x):
    a, b, c, d, e, f, cut = 5.555556, 0.064829, 0.245281, 0.384316, 8.799461, 0.092864, 0.100686685370811
    return np.where(x >= cut, (np.power(10.0, (x - d) / c) - b) / a, (x - f) / e)


def nlog(x):
    c = x * 1023.0
    return np.where(c < 452.0, np.power(np.maximum(c, 0.0) / 650.0, 3.0) - 0.0075, np.exp((c - 619.0) / 150.0))


def dlog(x):
    return np.where(x <= 0.14, (x - 0.0929) / 6.025, (np.power(10.0, 3.89616 * x - 2.27752) - 0.0108) / 0.9892)


_AL = dict(R0=-0.05641088, Rt=0.01, c=47.28711236, b=0.00964052, g=0.08550479, d=0.69336945)
_AL_PT = _AL["c"] * (_AL["Rt"] - _AL["R0"]) ** 2


def applelog(x):
    a = _AL
    return np.where(x >= _AL_PT, np.power(2.0, (x - a["d"]) / a["g"]) - a["b"],
                    np.where(x >= 0.0, np.sqrt(np.maximum(x, 0.0) / a["c"]) + a["R0"], a["R0"]))


CURVES = {"slog3": slog3, "vlog": vlog, "clog3": clog3, "logc3": logc3, "logc4": logc4, "flog": flog, "flog2": flog2,
          "nlog": nlog, "dlog": dlog, "applelog": applelog}


# ----- out: scene linear Rec.709 -> a picture ------------------------------------------------------------------------------------
TONES = ("無（直接裁切）", "柔和肩部")
SHOULDER = 0.18                    # (the knee: an 18 % grey stays where it is; +5 stops reach about 0.9 - as Panasonic's V-709)
OUTS = ("Rec.709", "sRGB", "Gamma 2.4")


def tone(x, kind):
    """Scene linear -> display linear: 無 clips at 1; 柔和肩部 keeps everything up to SHOULDER (grey) as it is and rolls what is
    brighter off towards 1 (t / (1 + t) above the knee: as steep as the straight part there, white only far above - a highlight
    5 stops over grey still has room)."""
    if kind == TONES[1]:
        k = SHOULDER
        t = np.maximum(x - k, 0.0) / (1 - k)
        y = np.where(x <= k, x, k + (1 - k) * t / (1 + t))
        return np.clip(y, 0.0, 1.0)
    return np.clip(x, 0.0, 1.0)


# 色域壓縮: colours a Log camera saw that Rec.709 cannot show (negative there) are drawn in towards grey, gently, instead of being
# cut off (ACES' Reference Gamut Compression, 2021: its thresholds, limits and power). Grey and the colours well inside Rec.709
# do not change.
RGC_THRESHOLD = (0.815, 0.803, 0.880)            # (of cyan, magenta, yellow: how far out a colour starts to be drawn in)
RGC_LIMIT = (1.147, 1.264, 1.312)                # (what distance is drawn in to the edge of Rec.709)
RGC_POWER = 1.2


def _rgc_scale(thr, lim, p):
    return (lim - thr) / (((1 - thr) / (lim - thr)) ** -p - 1) ** (1 / p)


def compress_gamut(rgb):
    """rgb (... x 3, linear Rec.709) with what lies past the gamut drawn in (see the note above)."""
    rgb = np.asarray(rgb, np.float64)
    a = rgb.max(axis=-1, keepdims=True)
    safe = np.where(np.abs(a) > 1e-9, np.abs(a), 1.0)
    d = np.where(a != 0, (a - rgb) / safe, 0.0)
    out = np.empty_like(d)
    for i in range(3):
        thr, lim = RGC_THRESHOLD[i], RGC_LIMIT[i]
        s = _rgc_scale(thr, lim, RGC_POWER)
        x = d[..., i]
        over = (x - thr) / s
        out[..., i] = np.where(x < thr, x, thr + s * over / np.power(1 + np.power(np.maximum(over, 0.0), RGC_POWER), 1 / RGC_POWER))
    return a - out * safe


def encode(x, kind):
    """Display linear 0 - 1 -> the output's code values."""
    x = np.clip(x, 0.0, 1.0)
    if kind == OUTS[1]:
        return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)
    if kind == OUTS[2]:
        return np.power(x, 1 / 2.4)
    return np.where(x < 0.018, 4.5 * x, 1.099 * np.power(x, 0.45) - 0.099)


def convert(rgb, camera, exposure=0.0, tone_kind=TONES[1], out=OUTS[0], compress=True):
    """Code values of `camera` (an index of CAMERAS) -> the picture: rgb (... x 3)."""
    _label, curve, gamut = CAMERAS[camera]
    lin = CURVES[curve](np.asarray(rgb, np.float64))
    lin = lin @ colour_matrix(gamut).T * (2.0 ** exposure)
    if compress:
        lin = compress_gamut(lin)
    return encode(tone(lin, tone_kind), out)


def glsl_matrix(gamut):
    """colour_matrix as a GLSL mat3 (column by column)."""
    m = colour_matrix(gamut)
    return "mat3(" + ", ".join(f"{m[r, c]:.7f}" for c in range(3) for r in range(3)) + ")"
