"""示範圖 for the 說明 Wiki: what a node does, shown by running the real filter on a sample picture. wikibuild draws them (the program
starts it by itself when they are missing or out of date) into DIR, a folder in the user's cache (one folder per node, a PNG per tile, the
sample inputs in _in/); the wiki shows the ones that exist (wiki.demo).

DEMOS says what to show for a node: {"in": sample picture the node's main input gets ("none": a generator, there is no input to show),
"inputs": {@input name: sample}, "tiles": [(caption, {parameter: value}, output name or None)]}. A node not in it is shown at its defaults on
the "scene" picture, one tile for each output. A menu parameter's value is the choice's name."""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import fx

W, H = 400, 224                    # a tile is drawn this big and kept at half of it
TILE = (W // 2, H // 2)


def cache_dir():
    """Where the demo pictures are kept: the user's cache folder (KIASECUT_WIKI_CACHE sets another one)."""
    own = os.environ.get("KIASECUT_WIKI_CACHE")
    if own:
        return own
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Caches")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "KiaseCut", "wikiimg")


DIR = cache_dir()


def slug(ref):
    return ref.replace("builtin:", "").replace("/", "_").replace(":", "_")


# -- the sample pictures --------------------------------------------------------------------------------------------------------------
def _lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def scene():
    """A sunset: sky, sun, mountains, a hill with trees, two balloons - colour, detail and a bright spot for the nodes to work on."""
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        d.line([(0, y), (W, y)], fill=_lerp((38, 52, 110), (255, 178, 112), min(1.0, y / (H * 0.62))))
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse((262, 70, 342, 150), fill=255)
    img.paste((255, 236, 170), (0, 0), glow.filter(ImageFilter.GaussianBlur(26)).point(lambda v: v * 0.6))
    d = ImageDraw.Draw(img)
    d.ellipse((282, 90, 322, 130), fill=(255, 248, 215))
    d.polygon([(0, 150), (70, 96), (130, 140), (190, 84), (270, 150), (270, 224), (0, 224)], fill=(92, 62, 112))
    d.polygon([(150, 160), (240, 110), (330, 156), (400, 118), (400, 224), (150, 224)], fill=(64, 44, 92))
    d.polygon([(0, 190), (90, 168), (200, 182), (300, 164), (400, 184), (400, 224), (0, 224)], fill=(46, 124, 84))
    for x, y, s in ((40, 186, 16), (70, 192, 12), (330, 182, 15), (360, 190, 11)):
        d.polygon([(x, y - s * 2), (x - s // 2, y), (x + s // 2, y)], fill=(24, 74, 52))
    d.ellipse((92, 52, 132, 96), fill=(226, 52, 60))
    d.line([(112, 96), (112, 116)], fill=(255, 255, 255), width=1)
    d.ellipse((150, 28, 180, 62), fill=(250, 208, 50))
    d.line([(165, 62), (165, 78)], fill=(255, 255, 255), width=1)
    for x, y in ((196, 40), (214, 34), (230, 44)):
        d.arc((x, y, x + 12, y + 8), 200, 340, fill=(255, 255, 255), width=1)
    for x in range(0, W, 20):                                    # a row of small marks along the bottom: fine detail
        d.rectangle((x + 4, 208, x + 8, 216), fill=_lerp((255, 255, 255), (255, 120, 140), (x // 20) / 20))
    return img


def scene2():
    img = Image.new("RGB", (W, H), (20, 120, 130))
    d = ImageDraw.Draw(img)
    for i in range(-H, W, 36):
        d.polygon([(i, 0), (i + 18, 0), (i + 18 + H, H), (i + H, H)], fill=(214, 70, 150))
    for cx, cy in ((80, 70), (200, 120), (320, 60), (300, 170)):
        d.ellipse((cx - 28, cy - 28, cx + 28, cy + 28), fill=(255, 226, 120), outline=(40, 40, 70), width=3)
    return img


def mask():
    img = Image.new("L", (W, H), 0)
    ImageDraw.Draw(img).rounded_rectangle((70, 40, 330, 184), radius=44, fill=255)
    return img.filter(ImageFilter.GaussianBlur(2)).convert("RGB")


def ramp():
    """A smooth ramp on top, five steps under it."""
    a = np.zeros((H, W, 3), np.uint8)
    a[: H // 2] = (np.linspace(0, 255, W)[None, :, None]).astype(np.uint8)
    a[H // 2:] = (np.floor(np.linspace(0, 5, W, endpoint=False))[None, :, None] / 4 * 255).clip(0, 255).astype(np.uint8)
    return Image.fromarray(a)


def uvmap():
    """A UV picture (red = x, green = y) with a ripple in it: what Map UV bends the picture by."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = x / (W - 1), 1 - y / (H - 1)
    u2 = u + 0.03 * np.sin(v * math.pi * 6)
    v2 = v + 0.03 * np.sin(u * math.pi * 6)
    a = np.stack([u2, v2, np.ones_like(u)], -1).clip(0, 1)
    return Image.fromarray((a * 255).astype(np.uint8))


def badge():
    """A picture with transparency: a ring and a dot on nothing."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((120, 40, 280, 184), fill=(230, 60, 80, 200), outline=(255, 255, 255, 255), width=8)
    d.ellipse((176, 84, 224, 140), fill=(255, 255, 255, 230))
    return img


DRAWN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "images")      # (the pictures drawn by hand: images/example-wiki-<name>.png)


def sample_of(name, draw):
    """The sample picture `name`: the one drawn by hand (images/example-wiki-<name>.png, any size of 16:9) when there is one, else the one
    the program draws."""
    def make():
        path = os.path.join(DRAWN, f"example-wiki-{name}.png")
        if os.path.exists(path):
            with Image.open(path) as img:
                return img.convert("RGBA").resize((W, H), Image.LANCZOS)
        return draw()
    return make


SAMPLES = {name: sample_of(name, draw) for name, draw in (("scene", scene), ("scene2", scene2), ("mask", mask), ("ramp", ramp), ("uvmap", uvmap),
                                                           ("badge", badge))}
CAPTIONS = {"scene": "輸入", "scene2": "B", "mask": "遮罩", "ramp": "輸入", "uvmap": "UV 圖", "badge": "前景"}


def premultiplied(img):
    a = np.asarray(img.convert("RGBA"), np.float32)
    a[..., :3] *= a[..., 3:] / 255.0
    return np.ascontiguousarray(a.round().astype(np.uint8))


def checker(w=W, h=H, size=16):
    y, x = np.mgrid[0:h, 0:w]
    c = np.where(((x // size) + (y // size)) % 2 == 0, 200, 150).astype(np.uint8)
    return np.stack([c, c, c], -1)


def shown(premult):
    """A premultiplied RGBA array as a picture to show: over a checkerboard where it is see-through."""
    p = premult.astype(np.float32)
    a = p[..., 3:] / 255.0
    rgb = p[..., :3] + (1 - a) * checker(premult.shape[1], premult.shape[0]).astype(np.float32)
    return Image.fromarray(rgb.clip(0, 255).astype(np.uint8))


def tile(img):
    return img.resize(TILE, Image.LANCZOS)


# -- what to show ----------------------------------------------------------------------------------------------------------------------
def _t(caption, **over):
    return (caption, over, None)


def _o(caption, output, **over):
    """A tile of output `output`."""
    return (caption, over, output)


NO_DEMO = ("boolean", "integer", "integer_vector", "menu", "curve", "value", "vector", "image_info", "time")      # (a number or a vector is no picture to look at)
DEMOS = {
    "blur": {"tiles": [_t("大小 4", radius=4, radius_y=4), _t("大小 12", radius=12, radius_y=12), _t("大小 32", radius=32, radius_y=32)]},
    "motion_blur": {"tiles": [_t("距離 15", amount=15, angle=0), _t("距離 40", amount=40, angle=0), _t("距離 80，角度 30", amount=80, angle=30)]},
    "lens_blur": {"tiles": [_t("半徑 6", radius=6), _t("半徑 14", radius=14), _t("半徑 28", radius=28)]},
    "posterize": {"tiles": [_t("色階 8", levels=8), _t("色階 4", levels=4), _t("色階 2", levels=2)]},
    "pixelate": {"tiles": [_t("方塊 6", size=6), _t("方塊 12", size=12), _t("方塊 28", size=28)]},
    "nodes/mix": {"inputs": {"b": "scene2"}, "tiles": [_t("係數 0.3", fac=0.3), _t("係數 0.7", fac=0.7), _t("相乘", blend="相乘")]},
    "nodes/alpha_over": {"inputs": {"b": "badge"}, "tiles": [_t("疊上去")]},
    "nodes/set_alpha": {"inputs": {"alpha_img": "mask"}, "tiles": [_t("透明度接遮罩")]},
    "nodes/split": {"inputs": {"b": "scene2"}, "tiles": [_t("位置在中間")]},
    "nodes/switch": {"inputs": {"yes": "scene2"}, "tiles": [_t("開關關：假", use_true=False), _t("開關開：真", use_true=True)]},
    "nodes/index_switch": {"inputs": {"i2": "scene2"}, "tiles": [_t("索引 0", index=0), _t("索引 1", index=1)]},
    "nodes/menu_switch": {"inputs": {"i2": "scene2"}, "tiles": [_t("選項 1", choice="選項 1"), _t("選項 2", choice="選項 2")]},
    "nodes/map_uv": {"inputs": {"uv": "uvmap"}, "tiles": [_t("用 UV 圖取色")]},
    "nodes/dilate_erode": {"in": "mask", "tiles": [_t("擴張 10", size=10), _t("擴張 30", size=30), _t("侵蝕 30", size=-30)]},
    "nodes/clamp": {"in": "ramp", "tiles": [_t("0.3 ~ 0.7", lo=0.3, hi=0.7), _t("0.2 ~ 0.5", lo=0.2, hi=0.5), _t("0.5 ~ 0.8", lo=0.5, hi=0.8)]},
    "nodes/map_range": {"in": "ramp", "tiles": [_t("對應到 0.25 ~ 0.75", to_min=0.25, to_max=0.75), _t("對應到 0.5 ~ 1", to_min=0.5, to_max=1.0), _t("對應到 1 ~ 0（反過來）", to_min=1.0, to_max=0.0)]},
    "nodes/float_curve": {"in": "ramp"},
    "nodes/math": {"in": "ramp", "tiles": [_t("相乘，B = 0.5", op="相乘", value=0.5), _t("相加，B = 0.4", op="相加", value=0.4),
                                          _t("次方，B = 2", op="次方", value=2.0)]},
    "nodes/filter": {"tiles": [_t("柔化", kind="柔化"), _t("方塊銳利化", kind="方塊銳利化"), _t("索伯（邊緣）", kind="索伯")]},
    "nodes/flip": {"tiles": [_t("水平翻轉", flip_x=True, flip_y=False), _t("垂直翻轉", flip_x=False, flip_y=True), _t("兩個都開", flip_x=True, flip_y=True)]},
    "nodes/rotate": {"tiles": [_t("15°", angle=15), _t("45°", angle=45), _t("90°", angle=90)]},
    "nodes/blackbody": {"in": "none", "tiles": [_t("1800 K", temperature=1800), _t("5000 K", temperature=5000), _t("12000 K", temperature=12000)]},
    "nodes/rgb": {"in": "none", "tiles": [_t("紅", color=[0.9, 0.2, 0.25, 1.0]), _t("綠", color=[0.2, 0.7, 0.35, 1.0]), _t("藍", color=[0.2, 0.4, 0.9, 1.0])]},
    "nodes/rounded_square_mask": {"tiles": [_t("圓角 0", size=[0.6, 0.5], roundness=0.0), _t("圓角 0.4", size=[0.6, 0.5], roundness=0.4), _t("圓角 0.8，羽化", size=[0.6, 0.5], roundness=0.8, feather=0.3)]},
    "nodes/normalize": {"in": "ramp"},
    "nodes/rgb_to_bw": {"in": "scene"},
    "blender_glare": {"tiles": [("Bloom", {"type": "Bloom", "threshold": 0.6}, "image"), ("Streaks", {"type": "Streaks", "threshold": 0.6}, "image"),
                                ("Fog Glow", {"type": "Fog Glow", "threshold": 0.6}, "image")]},
    "nodes/exposure": {"tiles": [_t("-1 檔", exposure=-1), _t("+1 檔", exposure=1), _t("+2 檔", exposure=2)]},
    "nodes/gamma": {"tiles": [_t("0.5", gamma=0.5), _t("1.5", gamma=1.5), _t("2.5", gamma=2.5)]},
    "nodes/hue_sat_value": {"tiles": [_t("色相 0.25", hue=0.25), _t("色相 0.75", hue=0.75), _t("飽和度 2", sat=2.0)]},
    # -- noise textures: a few settings each, side by side (the 雜訊總覽 page shows the first tile of each)
    "nodes/tex_noise": {"tiles": [_o("fBM", "fac", ntype="fBM"), _o("細節 8", "fac", ntype="fBM", detail=8), _o("脊狀多重分形", "fac", ntype="脊狀多重分形", detail=6, gain=2.5),
                                  _o("扭曲 2", "fac", ntype="fBM", distortion=2), _o("顏色", "color")]},
    "nodes/tex_fractal_noise": {"tiles": [_o("Simplex fBM", "fac"), _o("Value", "fac", basis="Value"), _o("湍流", "fac", ntype="湍流"),
                                          _o("山脊", "fac", ntype="山脊"), _o("顏色", "color")]},
    "nodes/tex_white_noise": {"tiles": [_o("數值", "value"), _o("顏色", "color")]},
    "nodes/tex_voronoi": {"tiles": [_o("F1", "distance"), _o("F2", "distance", feature="F2"), _o("到邊緣距離", "distance", feature="到邊緣距離"),
                                    _o("曼哈頓", "distance", metric="曼哈頓"), _o("顏色", "color")]},
    "nodes/tex_voronoi_edge": {"tiles": [_o("數值", "value"), _o("隨機度 0", "value", randomness=0.0), _o("顏色", "color")]},
    "nodes/tex_gabor": {"tiles": [_o("數值", "value"), _o("異向性 0.3", "value", anisotropy=0.3), _o("頻率 6", "value", frequency=6.0), _o("強度", "intensity")]},
    "nodes/tex_curl": {"tiles": [_o("流線", "flow"), _o("流線，層數 3", "flow", detail=3), _o("速度", "velocity")]},
    "nodes/tex_points": {"tiles": [_o("藍雜訊", "value", distribution="藍雜訊"), _o("白雜訊", "value", distribution="白雜訊"),
                                   _o("大小隨機", "value", distribution="藍雜訊", radius=0.3, size_random=1.0, softness=0.5), _o("顏色", "color")]},
    "nodes/tex_domain_warp": {"tiles": [_o("扭曲 2 次", "fac"), _o("扭曲 1 次", "fac", passes=1), _o("扭曲強度 2", "fac", warp=2.0), _o("顏色", "color"),
                                        _o("不扭曲", "fac", passes=0)]},
    "nodes/tex_ae_fractal": {"tiles": [_t("柔和線性"), _t("區塊", noise_type="區塊"), _t("曲線", noise_type="曲線"), _t("湍流平滑", fractal_type="湍流平滑"),
                                       _t("湍流銳利", fractal_type="湍流銳利"), _t("子旋轉 30°、子縮放 70%", sub_rotation=30, sub_scale=70),
                                       _t("對比度 200、折回", contrast=200, overflow="折回")]},
    "nodes/tex_loop_noise": {"tiles": [_o("時間 0", "fac"), _o("時間 0.5", "fac", t=0.5), _o("時間 2（＝時間 0）", "fac", t=2.0),
                                       _o("畫面無縫", "fac", mode="畫面無縫"), _o("顏色", "color")]},
    "nodes/tex_wavelet": {"tiles": [_o("小波", "fac"), _o("小波，層數 0", "fac", detail=0), _o("稀疏卷積", "fac", method="稀疏卷積"), _o("顏色", "color")]},
    "nodes/tex_cells": {"tiles": [_o("顏色", "color"), _o("係數", "fac"), _o("寬 4、高 1，錯位 0.5", "color", size=[4.0, 1.0], stagger=0.5),
                                  _o("間隙 0.1 的遮罩", "mask", gap=0.1), _o("格內座標", "cell_uv")]},
    "nodes/tex_hex": {"tiles": [_o("六角形", "color"), _o("三角形", "color", shape="三角形"), _o("邊緣距離", "edge"), _o("格內座標", "cell_uv")]},
    "nodes/tex_worley": {"tiles": [_t("F2−F1"), _t("F1", combine="F1"), _t("F3", combine="F3"), _t("F1×F2", combine="F1×F2"), _t("碎裂", combine="碎裂"),
                                   _t("F1，層數 3", combine="F1", detail=3), _t("曼哈頓", metric="曼哈頓"), _o("顏色", "color")]},
    "nodes/tex_truchet": {"tiles": [_o("弧線", "fac"), _o("斜線", "fac", style="斜線"), _o("三角", "fac", style="三角"), _o("距離", "dist")]},
    # (像素大小 is in canvas pixels: the demos are drawn as a 1080p picture made small, so these are large enough to see)
    "nodes/tex_blue_noise": {"tiles": [_o("像素大小 24", "fac", pixel=24), _o("顏色", "color", pixel=24)]},
    "nodes/tex_bayer": {"tiles": [_t("8×8，像素大小 20", pixel=20), _t("4×4，像素大小 30", size="4×4", pixel=30), _t("16×16，像素大小 10", size="16×16", pixel=10)]},
    "nodes/tex_ign": {"tiles": [_t("像素大小 24", pixel=24), _t("動畫 1", pixel=24, frame_no=1)]},
    "nodes/tex_colored_noise": {"tiles": [_o("白", "fac", kind="白"), _o("粉紅", "fac"), _o("布朗", "fac", kind="布朗"), _o("自訂 β 3", "fac", kind="自訂", beta=3.0),
                                          _o("顏色（布朗）", "color", kind="布朗")]},
}


CONSTANTS = ("boolean", "rgb", "curve", "integer", "integer_vector", "menu", "value", "vector", "image_info", "coordinate", "time", "blackbody")


def is_generator(ref, d):
    """A node that makes a picture from nothing - a texture (its main input is a vector), a constant, a "產生" effect: there is no input to show."""
    name = ref.replace("builtin:", "", 1)
    return (d.socket_type("in", "src") == "vector" or d.category == "產生"
            or (name.startswith("nodes/") and name.split("/", 1)[1] in CONSTANTS))


def spec(ref, d):
    got = DEMOS.get(ref.replace("builtin:", "", 1), {})
    out = {"in": "scene", "inputs": {}, "tiles": None}
    out.update(got)
    if not out["tiles"]:
        names = [(n, l) for n, l in d.outputs][:4]
        out["tiles"] = [(l, {}, n) for n, l in names] if names else [("結果", {}, None)]
    if "in" not in got and is_generator(ref, d):
        out["in"] = "none"
    for name, _label in d.inputs:                         # (a picture is given only to a socket that takes one - not a number's or a colour's)
        if name not in d.input_param and d.socket_type("in", name) == "image" and not name.startswith("fac"):
            out["inputs"].setdefault(name, "scene2")
    return out


def values_for(d, over):
    vals = {p.name: fx.uniform_value(p, None, 0) for p in d.params}
    by = {p.name: p for p in d.params}
    for k, v in over.items():
        p = by[k]
        vals[k] = fx.menu_index(p, v) if p.type == "menu" and isinstance(v, str) else v
    return vals


def run(eng, d, vals, src, inputs, output, src_on=True):
    """One draw of filter d: src and the inputs are premultiplied RGBA arrays of the same size; returns the result as an array."""
    h, w = src.shape[:2]
    with eng.ctx:
        (ta, _), _, _ = eng._targets(w, h)
        ta.write(np.ascontiguousarray(src).tobytes())
        texs = {}
        try:
            for name, pic in inputs.items():
                t = eng.ctx.texture((w, h), 4, np.ascontiguousarray(pic).tobytes())
                t.filter = (eng.mgl.LINEAR, eng.mgl.LINEAR)
                texs[name] = t
            outs = eng.run_tex(d, vals, ta, w, h, 1.0, 0.5, 30, h / 1080, None, texs, None, output, src_on)
            data = outs.read()
        finally:
            for t in texs.values():
                t.release()
    return np.frombuffer(data, np.uint8).reshape(h, w, 4)


def got_tiles(ref):
    return bool(DEMOS.get(ref.replace("builtin:", "", 1), {}).get("tiles"))


def difference(a, b):
    return float(np.abs(a[..., :3].astype(np.int16) - b[..., :3].astype(np.int16)).mean())


def visible_variant(eng, d, src, inputs):
    """Three tiles, low / middle / high, of the number parameter whose raising changes the picture most (two steps are hard to tell apart;
    three show which way it goes); none when no parameter does."""
    best = None
    for p in d.params:
        if p.type != "float" or not p.lo < p.hi <= 1000 or p.panel:
            continue
        v = p.lo + (p.hi - p.lo) * 0.6
        try:
            out = run(eng, d, values_for(d, {p.name: v}), src, inputs, 0)
        except Exception:
            continue
        gain = difference(out, src)
        if gain > 4 and (best is None or gain > best[0]) and difference(out, np.zeros_like(out)) > 8:
            best = (gain, p)
    if best is None:
        return []
    p = best[1]
    return [(f"{p.label} = {v:g}", {p.name: v}, None) for v in (p.lo + (p.hi - p.lo) * k for k in (0.2, 0.45, 0.7))]


def make(eng, ref):
    """[(caption, picture, "in" or "out")] of the demo of filter `ref`: the input(s) it was given first, then each result."""
    d = fx.get(ref)
    if d.error or getattr(d, "cpu_only", False) or ref.replace("builtin:", "", 1).replace("nodes/", "", 1) in NO_DEMO and ref.startswith("builtin:nodes/"):
        return []                                         # (a value node - words, a list - draws no picture: none to show)
    s = spec(ref, d)
    cache = {}

    def sample(name):
        if name not in cache:
            cache[name] = SAMPLES[name]()
        return cache[name]
    src_name = s["in"]
    blank = np.zeros((H, W, 4), np.uint8)
    src = blank if src_name == "none" else premultiplied(sample(src_name))
    inputs = {n: premultiplied(sample(sn)) for n, sn in s["inputs"].items()}
    tiles = []
    if src_name != "none":
        tiles.append((CAPTIONS.get(src_name, "輸入"), shown(src), "in"))
    for n, sn in s["inputs"].items():
        label = next((l for k, l in d.inputs if k == n), n)
        tiles.append((label, shown(inputs[n]), "in"))
    names = [n for n, _ in d.outputs]
    tiles_spec = list(s["tiles"])
    if not got_tiles(ref) and s["in"] != "none" and not names:
        tiles_spec = visible_variant(eng, d, src, inputs) or tiles_spec
    for caption, over, out in tiles_spec:
        vals = values_for(d, over)
        index = names.index(out) if out in names else 0
        tiles.append((caption, shown(run(eng, d, vals, src, inputs, index, src_name != "none")), "out"))
    return tiles


def sources():
    """The files the pictures are made from: the pictures drawn by hand, the filters, and the code that runs them."""
    here = os.path.dirname(os.path.abspath(__file__))
    out = [os.path.join(DRAWN, f"example-wiki-{n}.png") for n in sorted(SAMPLES)]
    for root in (os.path.join(here, "filters"), os.path.join(here, "filters", "nodes")):
        if os.path.isdir(root):
            out += [os.path.join(root, f) for f in sorted(os.listdir(root))]
    return out + [os.path.join(here, f) for f in ("wikidemo.py", "wikibuild.py", "fx.py")]


def stamp():
    """What the pictures would be made from now (names, sizes, times): when it differs from the stamp they were drawn with they are out of date."""
    parts = []
    for path in sources():
        try:
            st = os.stat(path)
            parts.append(f"{os.path.basename(path)}:{st.st_size}:{int(st.st_mtime)}")
        except OSError:
            pass
    return "\n".join(parts)


def current():
    """True when the pictures in DIR were drawn from what is here now, and are all there."""
    try:
        with open(os.path.join(DIR, "stamp.txt"), encoding="utf-8") as fh:
            if fh.read() != stamp():
                return False
        named = index()
        return bool(named) and all(set(os.listdir(os.path.join(DIR, slug))) >= {f"{i}.png" for i in range(len(tiles))} for slug, tiles in named.items())
    except OSError:
        return False


def index():
    """{slug: [[caption, "in" | "out"], ...]} of the demos that are drawn (DIR/index.json)."""
    import json
    try:
        with open(os.path.join(DIR, "index.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}
