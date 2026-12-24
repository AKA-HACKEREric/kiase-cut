"""Every number of a clip that is not an effect's, a shape's (assets.FIELD_INFO) or a component's own: what it is called, how far
its field drags, how it is shown and what it is when nothing is stored. One table for the property fields and the curve
editor (PARAMS) and for what expressions, 映射, LFOs, global and component parameters can set (DRIVEN, driven()) - a number
added here is known to all of them (tests/test_numbers.py finds one that can have keyframes and is not here).

A number is called "group.key" (a prop): group and key as edit.set_param takes them.
"""
import re

from . import textanim
from .i18n import tr

# group, key, label, min, max, step, decimals, display factor, default
PARAMS = {
    "text": (("size", "字號", 0.0, 200.0, 0.1, 2, 1, 5.0),
             ("letter_spacing", "字距", -0.5, 5.0, 0.01, 2, 1, 0.0),
             ("line_spacing", "行距", -0.5, 5.0, 0.01, 2, 1, 0.0),
             ("word_spacing", "詞距", -0.5, 5.0, 0.01, 2, 1, 0.0),
             ("italic_deg", "斜體角度", 0.0, 45.0, 1.0, 0, 1, 0.0),
             ("baseline", "基線位移 px", -500.0, 500.0, 0.5, 1, 1, 0.0),
             ("scale_h", "字寬 %", 1.0, 1000.0, 1.0, 0, 100, 1.0),
             ("scale_v", "字高 %", 0.0, 1000.0, 1.0, 0, 100, 1.0),
             ("indent", "首行縮排 px", -500.0, 2000.0, 1.0, 0, 1, 0.0),
             ("space_before", "段前間距 px", 0.0, 1000.0, 1.0, 0, 1, 0.0),
             ("space_after", "段後間距 px", 0.0, 1000.0, 1.0, 0, 1, 0.0),
             ("reveal", "逐字顯示 %", 0.0, 100.0, 1.0, 0, 100, 1.0),
             ("max_chars", "最多字數（0＝不限）", 0.0, 10000.0, 1.0, 0, 1, 0.0),
             ("max_lines", "最多行數（0＝不限）", 0.0, 1000.0, 1.0, 0, 1, 0.0),
             ("stroke", "邊框粗細 px", 0.0, 100.0, 0.1, 1, 1, 2.0),
             ("stroke_feather", "外框柔邊 px", 0.0, 50.0, 0.1, 1, 1, 0.0),
             ("stroke_dash_len", "虛線長度 px", 0.0, 200.0, 0.5, 1, 1, 12.0),
             ("stroke_dash_gap", "虛線間隔 px", 0.0, 200.0, 0.5, 1, 1, 8.0),
             ("stroke_dash_offset", "虛線偏移 px", -500.0, 500.0, 1.0, 1, 1, 0.0),
             ("box_w", "寬", 0.0, 4000.0, 1.0, 1, 1, 0.0),             # 文字框 (0: 自動)
             ("box_h", "高", 0.0, 4000.0, 1.0, 1, 1, 0.0),
             ("path_offset", "文字起點 %", -300.0, 400.0, 0.5, 1, 100, 0.0),          # 路徑文字 (textlayout path_pts): stored 0 - 1 of the line
             ("path_angle", "字的角度 °", -360.0, 360.0, 1.0, 1, 1, 0.0),
             ("path_shift", "離路徑距離 px", -2000.0, 2000.0, 1.0, 1, 1, 0.0),
             ("path_margin_a", "起點留白 %", 0.0, 100.0, 0.5, 1, 100, 0.0),
             ("path_margin_b", "終點留白 %", 0.0, 100.0, 0.5, 1, 100, 0.0),
             ("shadow_x", "陰影 X px", -500.0, 500.0, 0.5, 1, 1, 4.0),     # 陰影 / 背景 (textlayout.DECOR)
             ("shadow_y", "陰影 Y px", -500.0, 500.0, 0.5, 1, 1, 4.0),
             ("shadow_blur", "陰影模糊 px", 0.0, 200.0, 0.5, 1, 1, 6.0),
             ("bg_pad_t", "背景間隔 上", -500.0, 500.0, 0.5, 1, 1, 12.0),
             ("bg_pad_b", "背景間隔 下", -500.0, 500.0, 0.5, 1, 1, 12.0),
             ("bg_pad_l", "背景間隔 左", -500.0, 500.0, 0.5, 1, 1, 12.0),
             ("bg_pad_r", "背景間隔 右", -500.0, 500.0, 0.5, 1, 1, 12.0),
             ("bg_radius", "背景圓角 px", 0.0, 500.0, 0.5, 1, 1, 0.0),
             ("fill_angle", "漸變角度 °", -360.0, 360.0, 1.0, 1, 1, 0.0),          # 漸變 (textlayout.DECOR fill_* / stroke_*)
             ("stroke_angle", "漸變角度 °", -360.0, 360.0, 1.0, 1, 1, 0.0)),
    "transform": (("x", "位置 X", -10.0, 10.0, 0.01, 3, 1, 0.0),
                  ("y", "位置 Y", -10.0, 10.0, 0.01, 3, 1, 0.0),
                  ("lay_x", "相對位置 X", -10.0, 10.0, 0.01, 3, 1, 0.0),   # in an 自動排版 in place of x / y: from where it has the
                  ("lay_y", "相對位置 Y", -10.0, 10.0, 0.01, 3, 1, 0.0),   # layer (layoutrun.py)
                  ("z", "位置 Z", -20.0, 20.0, 0.01, 3, 1, 0.0),            # 攝影機 (camera.py): only in a scene
                  ("scale", "縮放 X", 0.0, 50.0, 0.01, 3, 1, 1.0),
                  ("scale_y", "縮放 Y", 0.0, 50.0, 0.01, 3, 1, 1.0),
                  ("rot_x", "旋轉 X °", -3600.0, 3600.0, 0.5, 1, 1, 0.0),    # (in a scene the three turns are together: 旋轉 X, Y, Z)
                  ("rot_y", "旋轉 Y °", -3600.0, 3600.0, 0.5, 1, 1, 0.0),
                  ("rotation", "旋轉 °", -3600.0, 3600.0, 0.5, 1, 1, 0.0),
                  ("anchor_x", "錨點 X", -1.0, 1.0, 0.01, 3, 1, 0.0),       # 錨點: the point 位置 places (object widths / heights too)
                  ("anchor_y", "錨點 Y", -1.0, 1.0, 0.01, 3, 1, 0.0),
                  ("pivot_x", "中心點 X", -1.0, 1.0, 0.01, 3, 1, 0.0),       # 中心點: turns / scales about it (shown in
                  ("pivot_y", "中心點 Y", -1.0, 1.0, 0.01, 3, 1, 0.0),       # object widths / heights, see pivot_units)
                  ("opacity", "不透明度 %", 0.0, 100.0, 1.0, 0, 100, 1.0),
                  ("path_progress", "路徑進度 %", -300.0, 400.0, 0.5, 1, 100, 0.0),     # 路徑跟隨 (pathfollow.py): stored 0 - 1
                  ("path_shift", "離路徑距離 px", -2000.0, 2000.0, 1.0, 1, 1, 0.0),
                  ("radius_tl", "圓角 左上", 0.0, 4000.0, 1.0, 1, 1, 0.0),       # 圓角 (project.CORNERS): px of a
                  ("radius_tr", "圓角 右上", 0.0, 4000.0, 1.0, 1, 1, 0.0),       # 1080-high canvas, the clip at scale 1
                  ("radius_bl", "圓角 左下", 0.0, 4000.0, 1.0, 1, 1, 0.0),
                  ("radius_br", "圓角 右下", 0.0, 4000.0, 1.0, 1, 1, 0.0),
                  ("shadow_opacity", "陰影不透明度 %", 0.0, 100.0, 1.0, 0, 100, 0.5),       # 陰影 (project.shadow_effect): px of a 1080-high canvas
                  ("shadow_x", "陰影 X px", -500.0, 500.0, 0.5, 1, 1, 6.0),
                  ("shadow_y", "陰影 Y px", -500.0, 500.0, 0.5, 1, 1, 6.0),
                  ("shadow_blur", "陰影模糊 px", 0.0, 200.0, 0.5, 1, 1, 8.0),
                  ("shadow_spread", "陰影擴張 px", 0.0, 64.0, 0.5, 1, 1, 0.0)),
    "mask": (("cx", "中心 X", -5.0, 5.0, 0.01, 3, 1, 0.0),
             ("cy", "中心 Y", -5.0, 5.0, 0.01, 3, 1, 0.0),
             ("w", "寬", 0.0, 10.0, 0.01, 3, 1, 1.0),
             ("h", "高", 0.0, 10.0, 0.01, 3, 1, 1.0),
             ("rotation", "旋轉 °", -3600.0, 3600.0, 0.5, 1, 1, 0.0),
             ("feather", "羽化", 0.0, 1.0, 0.01, 2, 1, 0.0)),
    "clip": (("volume", "音量 %", 0.0, 1000.0, 1.0, 0, 100, 1.0),),
    "light": (("power", "強度 %", 0.0, 1000.0, 5.0, 0, 1, 100.0),                 # 燈光 objects (lights.py)
              ("darkness", "陰影濃度 %", 0.0, 100.0, 1.0, 0, 1, 70.0),
              ("softness", "陰影柔和 px", 0.0, 200.0, 0.5, 1, 1, 6.0)),
    "solid": (("depth", "厚度 px", 0.0, 1000.0, 1.0, 1, 1, 40.0),                # 立體 (mesh3d.DEFAULTS)
              ("bevel", "倒角 px", 0.0, 200.0, 0.5, 1, 1, 3.0),
              ("metallic", "金屬度 %", 0.0, 100.0, 1.0, 0, 100, 0.0),
              ("roughness", "粗糙度 %", 0.0, 100.0, 1.0, 0, 100, 0.4)),
    "camera": (("fov", "視角 °", 5.0, 150.0, 0.5, 1, 1, 40.0),                  # 攝影機 of a group / compound (camera.py)
               ("x", "位置 X", -20.0, 20.0, 0.01, 3, 1, 0.0),
               ("y", "位置 Y", -20.0, 20.0, 0.01, 3, 1, 0.0),
               ("z", "位置 Z", -50.0, 50.0, 0.01, 3, 1, -2.747),                 # (-1 / tan(fov / 2) for 40°: the z = 0 plane fills the picture)
               ("tx", "目標 X", -20.0, 20.0, 0.01, 3, 1, 0.0),
               ("ty", "目標 Y", -20.0, 20.0, 0.01, 3, 1, 0.0),
               ("tz", "目標 Z", -20.0, 20.0, 0.01, 3, 1, 0.0),
               ("aperture", "光圈（景深，0 關）", 0.0, 20.0, 0.1, 1, 1, 0.0),       # 景深 (camera.blur)
               ("focus", "對焦距離", 0.01, 50.0, 0.01, 3, 1, 2.747)),
}
PLACE_ROWS = (("cx", "中心 X", -5.0, 5.0, 0.01, 3, 1, 0.0), ("cy", "中心 Y", -5.0, 5.0, 0.01, 3, 1, 0.0),
              ("w", "寬", 0.01, 10.0, 0.01, 3, 1, 1.0), ("h", "高", 0.01, 10.0, 0.01, 3, 1, 1.0))   # (components.PLACE)
# 文字動畫器 (textanim.py): the number rows of every animator, key an<slot>_<name> (shown in a section each, so no number in the label)
ANIM_ROWS = (("start", "起點 %", -100.0, 200.0, 1.0, 0, 100, 0.0), ("end", "終點 %", -100.0, 200.0, 1.0, 0, 100, 1.0),
             ("offset", "偏移 %", -200.0, 200.0, 1.0, 0, 100, 0.0), ("smooth", "平滑度 %", 0.0, 1000.0, 5.0, 0, 100, 1.0),
             ("seed", "隨機種子", 0.0, 9999.0, 1.0, 0, 1, 0.0), ("amount", "數量 %", 0.0, 200.0, 1.0, 0, 100, 1.0),
             ("pos_x", "字的位置 X px", -2000.0, 2000.0, 1.0, 1, 1, 0.0), ("pos_y", "字的位置 Y px", -2000.0, 2000.0, 1.0, 1, 1, 0.0),
             ("scale", "字的縮放 %", 0.0, 1000.0, 1.0, 0, 100, 1.0), ("rotation", "字的旋轉 °", -3600.0, 3600.0, 1.0, 1, 1, 0.0),
             ("opacity", "字的不透明度 %", 0.0, 100.0, 1.0, 0, 100, 1.0), ("tracking", "字的字距", -2.0, 5.0, 0.01, 2, 1, 0.0),
             ("blur", "字的模糊 px", 0.0, 200.0, 0.5, 1, 1, 0.0))
PARAMS["text"] += tuple((textanim.key(s, r[0]),) + r[1:] for s in range(1, textanim.SLOTS + 1) for r in ANIM_ROWS)
# hard limits (Blender's), in stored units: typing, or dragging with Alt, reaches them; plain
# dragging stays in PARAMS' min / max (the soft limits). None: no limit that way; not listed:
# none at all.
HARD = {("text", "size"): (0.0, None), ("text", "italic_deg"): (-89.0, 89.0),
        ("text", "stroke"): (0.0, None), ("text", "stroke_feather"): (0.0, None),
        ("text", "stroke_dash_len"): (0.0, None), ("text", "stroke_dash_gap"): (0.0, None),
        ("text", "stroke_dash_offset"): (None, None),
        ("text", "scale_h"): (0.01, None), ("text", "scale_v"): (0.0, None), ("text", "space_before"): (0.0, None), ("text", "space_after"): (0.0, None),
        ("text", "box_w"): (0.0, None), ("text", "box_h"): (0.0, None),
        ("transform", "scale"): (0.0, None), ("transform", "scale_y"): (0.0, None),
        ("transform", "opacity"): (0.0, 1.0), ("transform", "shadow_opacity"): (0.0, 1.0), ("transform", "shadow_blur"): (0.0, None), ("transform", "shadow_spread"): (0.0, 64.0),
        ("mask", "w"): (0.0, None), ("mask", "h"): (0.0, None), ("mask", "feather"): (0.0, None),
        ("clip", "volume"): (0.0, None), ("fxmix", "mix"): (0.0, 1.0)}

# what a prop is called where its section is not said with it (a menu, a parameter's list); the others: as in PARAMS
LABELS = {
    "text.size": "文字大小",
    "text.box_w": "文字框寬",
    "text.box_h": "文字框高",
    "text.bg_pad": "背景內間隔 px（四邊）",
    "text.bg_pad_l": "背景內間隔 左 px",
    "text.bg_pad_r": "背景內間隔 右 px",
    "text.bg_pad_t": "背景內間隔 上 px",
    "text.bg_pad_b": "背景內間隔 下 px",
    "mask.cx": "遮罩 中心 X",
    "mask.cy": "遮罩 中心 Y",
    "mask.w": "遮罩 寬",
    "mask.h": "遮罩 高",
    "mask.rotation": "遮罩 旋轉 °",
    "mask.feather": "遮罩 羽化",
}
LABELS.update({"transform.shadow_opacity": "片段陰影不透明度 %", "transform.shadow_x": "片段陰影 X px", "transform.shadow_y": "片段陰影 Y px",
               "transform.shadow_blur": "片段陰影模糊 px", "transform.shadow_spread": "片段陰影擴張 px",
               "text.fill_angle": "填充漸變角度 °", "text.stroke_angle": "外框漸變角度 °", "text.path_shift": "文字離路徑距離 px"})
# the numbers an expression, a 映射, an LFO or a parameter can set: these first, in the order menus list them, then every
# other row of PARAMS (in menus under SECTIONS)
FIRST = ("transform.x", "transform.y", "transform.scale", "transform.scale_y", "transform.rotation", "transform.opacity",
          "transform.anchor_x", "transform.anchor_y", "transform.radius_tl", "transform.radius_tr", "transform.radius_bl",
          "transform.radius_br", "text.size", "text.stroke", "text.stroke_dash_len", "text.stroke_dash_gap",
          "text.stroke_dash_offset", "text.letter_spacing", "text.line_spacing", "text.italic_deg", "text.box_w", "text.box_h",
          "text.shadow_x", "text.shadow_y", "text.shadow_blur", "text.bg_pad", "text.bg_pad_l", "text.bg_pad_r",
          "text.bg_pad_t", "text.bg_pad_b", "text.bg_radius", "mask.cx", "mask.cy", "mask.w", "mask.h", "mask.rotation",
          "mask.feather", "clip.volume")
DRIVEN = FIRST + tuple(p for g in ("transform", "text", "camera", "light", "solid") for p in (f"{g}.{r[0]}" for r in PARAMS[g]) if p not in FIRST)
FOLLOWING = ("transform.path_progress", "transform.path_shift")      # (worked out before a component's own values are: pathfollow.py)
# lowest and highest value one of them is held to where HARD has none for its field (a field may hold what is drawn as 0)
HELD = {"transform.radius_tl": (0.0, None), "transform.radius_tr": (0.0, None), "transform.radius_bl": (0.0, None),
        "transform.radius_br": (0.0, None), "text.shadow_blur": (0.0, None), "text.bg_radius": (0.0, None),
        "camera.fov": (1.0, 170.0), "camera.aperture": (0.0, None), "camera.focus": (0.01, None), "light.power": (0.0, None),
        "light.darkness": (0.0, 100.0), "light.softness": (0.0, None), "solid.depth": (0.0, None), "solid.bevel": (0.0, None),
        "solid.metallic": (0.0, 1.0), "solid.roughness": (0.0, 1.0)}
ALL_SIDES = "text.bg_pad"                # (four stored numbers set as one: it has no row of its own in PARAMS)


def row(group, key):
    """The PARAMS row of a number, or None."""
    return _ROWS.get((group, key))


OBJECTS = {"camera": "攝影機", "light": "燈光", "solid": "立體"}      # (said before the names of their numbers)


def section(prop):
    """The part of a long list of numbers prop is in (its name), or "" for the ones that stand on their own."""
    if prop in FIRST or "." not in prop:
        return ""
    if prop.startswith(("fxmix:", "fxmask:", "fxsrc:")):
        return tr("效果的混合、遮罩和來源")
    group, key = prop.split(".", 1)
    n = animator(prop)
    if n:
        return tr("動畫器 {n}").format(n=n[0])
    if group == "transform":
        return tr("片段陰影") if key.startswith("shadow_") else tr("路徑跟隨") if key.startswith("path_") else "3D" if key in ("z", "rot_x", "rot_y") \
            else tr("中心點") if key.startswith("pivot_") else ""
    if group in OBJECTS:
        return tr(OBJECTS[group])
    if group == "text":
        return tr("路徑文字") if key.startswith("path_") else tr("文字進階")
    return ""


def effect_prop(prop):
    """(group, effect id, the source's parameter or node, key) of a number of an effect that is not one of its filter's own - 混合程度
    ("fxmix:<effect>.mix"), its mask ("fxmask:<effect>.cx") or where a source of it sits ("fxsrc:<effect>:<parameter>.cx") - or None."""
    head, _, rest = prop.partition(":")
    if head not in ("fxmix", "fxmask", "fxsrc"):
        return None
    where, _, key = rest.rpartition(".")
    eid, _, name = where.partition(":")
    return head, eid, name, key


def animator(prop):
    """(animator number, its field) of a 文字動畫器's number, or None."""
    m = re.match(r"^text\.an(\d+)_(\w+)$", prop)
    return (int(m.group(1)), m.group(2)) if m else None


def driven():
    """{prop: (label, default, shown units per stored unit, lowest stored value, highest)} of DRIVEN."""
    out = {}
    for prop in DRIVEN:
        group, key = prop.split(".", 1)
        r = row(group, key if prop != ALL_SIDES else "bg_pad_l")
        lo, hi = HELD.get(prop) or HARD.get((group, key), (None, None))
        out[prop] = (LABELS.get(prop, r[1]), r[7], r[6], lo, hi)
    return out


def placed(key):
    """driven()'s kind of entry for a number of a mask, or of where an effect's source sits (which has an anchor as well)."""
    if key in ("anchor_x", "anchor_y"):
        return tr("錨點 " + key[-1].upper(), "inspector"), 0.0, 1, None, None
    r = row("mask", key)
    return (tr(r[1], "mask"), r[7], r[6], *HARD.get(("mask", key), (None, None)))


_ROWS = {(g, r[0]): r for g, rows in PARAMS.items() for r in rows}
