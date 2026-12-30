"""The layout of the node editor's add menu, as Blender 5.2's compositor Add menu (scripts/startup/bl_ui/node_add_menu_compositor.py):
the same menus in the same order with the same separators, holding the nodes KiaseCut has (a node Blender has and KiaseCut has not
is left out). What Blender has no place for - KiaseCut's own effects - comes after them, grouped by their own categories.

An item is a filter name ("nodes/mix" is builtin:nodes/mix, "blur" builtin:blur), SEP, ("menu", label, [items]), ("node", label, node)
for the nodes that are not filters, or SHAPES (the built-in shapes, a submenu)."""
# Blender: https://github.com/blender/blender (the layout follows its node_add_menu_compositor.py)
# SPDX-FileCopyrightText: Blender Authors (original, GPL-2.0-or-later); KiaseCut
# SPDX-License-Identifier: GPL-3.0-or-later
from . import nodegraph as ng
from .i18n import N_

SEP = "-"
SHAPES = "@shapes"
PARTICLES = "@particles"                    # (the 粒子 settings, a submenu of 粒子系統 nodes that start with them)


def node(label, **kw):
    return ("node", label, kw)


def menu(label, items):
    return ("menu", label, items)


INPUT = [
    menu("常數", ["nodes/boolean", "nodes/rgb", node("字體", type=ng.FONT), "nodes/integer", "nodes/integer_vector", "nodes/menu", node("字串", type=ng.STRING), "nodes/value", "nodes/vector", "nodes/curve"]),
    SEP,
    node("輸入（片段的畫面）", type=ng.INPUT), node("參數輸入（效果自己的參數）", type=ng.PARAMS),
    node("圖片", type=ng.SOURCE, kind="image"), node("影片", type=ng.SOURCE, kind="video"),
    node("複合片段", type=ng.SOURCE, kind="compound"), node("時間線（軌道）", type=ng.SOURCE, kind="track"),
    node("文字", type=ng.SOURCE, kind="text"),
    "nodes/image_info", "nodes/source_resolution", "nodes/canvas_resolution", "nodes/coordinate", SHAPES, PARTICLES,
    SEP,
    menu("場景", ["nodes/time", "nodes/time_split", node("LFO", type=ng.LFO)]),
    "nodes/rack_value",                     # (全局參數; the editor lists the project's parameters after it, each a node named already)
]

VECTOR = [SHAPES, node("文字", type=ng.SOURCE, kind="text"), node("SVG 圖片", type=ng.SOURCE, kind="image", svg=True),
          SEP,
          node("路徑（用鋼筆、鉛筆畫）", type=ng.SOURCE, kind="shape", asset={"key": ng.DRAWN}),
          node("線", type=ng.SOURCE, kind="vector", op="line"),
          node("螺旋線", type=ng.SOURCE, kind="vector", op="spiral"),
          menu("組合", [node("相加（把多個矢量疊在一起）", type=ng.SOURCE, kind="vector", op="add"),
              node("布林運算（聯集、差集、交集、排除）", type=ng.SOURCE, kind="vector", op="boolean"),
              node("路徑管理員（分割、剪除、合併…）", type=ng.SOURCE, kind="vector", op="pathfinder"),
              node("混合形狀（兩個形狀之間補出好幾個）", type=ng.SOURCE, kind="vector", op="blend"),
              node("形狀補間（一個形狀變成另一個）", type=ng.SOURCE, kind="vector", op="morph")]),
          menu("變換", [node("移動（矢量）", type=ng.SOURCE, kind="vector", op="move"),
              node("旋轉（矢量）", type=ng.SOURCE, kind="vector", op="rotate"),
              node("縮放（矢量）", type=ng.SOURCE, kind="vector", op="scale"),
              node("鏡像", type=ng.SOURCE, kind="vector", op="mirror")]),
          menu("取點與量測", [node("修剪路徑（取一段）", type=ng.SOURCE, kind="vector", op="trim"),
              node("沿路徑取點", type=ng.SOURCE, kind="vector", op="points"),
              node("路徑量測（長度、面積…變成數值）", type=ng.SOURCE, kind="vector", op="measure"),
              node("面積內取點（隨機撒點）", type=ng.SOURCE, kind="vector", op="scatter"),
              node("網格取點", type=ng.SOURCE, kind="vector", op="grid"),
              node("路徑的點（路徑自己的點）", type=ng.SOURCE, kind="vector", op="vertices"),
              node("取第幾個點", type=ng.SOURCE, kind="vector", op="pick_point"),
              node("取點數量（有幾個點）", type=ng.SOURCE, kind="vector", op="point_count"),
              node("放實例到點上", type=ng.SOURCE, kind="vector", op="instance"),
              node("取點連線", type=ng.SOURCE, kind="vector", op="connect")]),
          menu("外觀與輪廓", [node("設定外觀（填色、外框）", type=ng.SOURCE, kind="vector", op="appearance"),
              node("漸變描邊（顏色漸變）", type=ng.SOURCE, kind="vector", op="gradline"),
              node("變化線（粗細和顏色沿路徑變）", type=ng.SOURCE, kind="vector", op="inked"),
              node("錐形線（粗細漸變）", type=ng.SOURCE, kind="vector", op="taper"),
              node("路徑偏移（放大、縮小）", type=ng.SOURCE, kind="vector", op="offset"),
              node("轉成輪廓（外框變形狀）", type=ng.SOURCE, kind="vector", op="outline"),
              node("簡化路徑（刪掉多餘的點）", type=ng.SOURCE, kind="vector", op="simplify"),
              node("圓角", type=ng.SOURCE, kind="vector", op="round"),
              node("反向", type=ng.SOURCE, kind="vector", op="reverse"),
              node("多重輪廓（一圈一圈）", type=ng.SOURCE, kind="vector", op="ripple"),
              node("虛線外框", type=ng.SOURCE, kind="vector", op="dash"),
              node("箭頭端點（線的兩端）", type=ng.SOURCE, kind="vector", op="arrow"),
              node("塗鴉（來回的筆觸填滿）", type=ng.SOURCE, kind="vector", op="scribble"),
              node("平滑路徑（轉角變曲線）", type=ng.SOURCE, kind="vector", op="smooth"),
              node("增加錨點（點數加倍）", type=ng.SOURCE, kind="vector", op="subdivide")]),
          menu("變形", [node("移動點（推每個點）", type=ng.SOURCE, kind="vector", op="movepoints"),
              node("波浪", type=ng.SOURCE, kind="vector", op="wave"),
              node("雜訊位移", type=ng.SOURCE, kind="vector", op="noise"),
              node("扭轉（越靠近中心轉越多）", type=ng.SOURCE, kind="vector", op="twist"),
              node("膨脹／捏縮（從中心推開或拉近）", type=ng.SOURCE, kind="vector", op="bulge"),
              node("沿路徑變形（把形狀彎到路徑上）", type=ng.SOURCE, kind="vector", op="bend"),
              node("鋸齒狀", type=ng.SOURCE, kind="vector", op="zigzag"),
              node("彎曲變形效果（弧形、旗形、魚眼…）", type=ng.SOURCE, kind="vector", op="warp"),
              node("自由扭曲（拉四個角）", type=ng.SOURCE, kind="vector", op="freedistort")]),
          menu("逐項（文字、多個形狀）", [node("逐項動起來（一個字一個字進來）", type=ng.SOURCE, kind="vector", op="stagger"),
                                           node("隨機分組（每一項各自隨機）", type=ng.SOURCE, kind="vector", op="random"),
                                           node("隨機切片（切成大小不一的碎片）", type=ng.SOURCE, kind="vector", op="slice"),
                                           node("沿線移動碎片", type=ng.SOURCE, kind="vector", op="carry")]),
          menu("重複", [node("陣列", type=ng.SOURCE, kind="vector", op="array"),
              node("平鋪（把圖案鋪滿一個範圍）", type=ng.SOURCE, kind="vector", op="tile"),
              node("迴圈區域（中間的節點做好幾輪）", type=ng.FILTER, ref="builtin:nodes/loop_input"),   # (the same zone as the VFX nodes': it carries whatever is linked in)
              "nodes/index", "nodes/random_value",
              node("疊代（自己套自己，分形）", type=ng.SOURCE, kind="vector", op="iterate")])]

OUTPUT = [node("預覽（編輯器的預覽看這裡）", type=ng.VIEWER)]

COLOR = [
    menu("調整", ["nodes/bright_contrast", "nodes/exposure", "nodes/gamma", "nodes/hue_sat_value", "nodes/rgb_curves"]),
    SEP,
    "nodes/alpha_over", "nodes/set_alpha",
    SEP,
    "nodes/combine", "nodes/separate_color",
    SEP,
    "nodes/mix",
    SEP,
    "nodes/blackbody", "blender_color_ramp",
    SEP,
    "invert", "nodes/rgb_to_bw",
]

CREATIVE = ["oil_paint", "pixelate", "dot_matrix", "posterize", "blender_vignette"]

FILTER = [
    menu("模糊", ["blur", "lens_blur", "motion_blur", SEP, "denoise", "ai_denoise"]),
    SEP,
    "nodes/dilate_erode",
    SEP,
    "nodes/filter", "blender_glare",
]

KEYING = ["chroma_key", "value_key"]

MASK = ["nodes/rounded_square_mask"]

TEXTURE = [menu("圖樣", ["nodes/tex_brick", "nodes/tex_checker", "nodes/tex_gradient", "nodes/tex_magic", "nodes/tex_truchet", "nodes/tex_wave"]),
           menu("連續雜訊", ["nodes/tex_ae_fractal", "nodes/tex_colored_noise", "nodes/tex_curl", "nodes/tex_domain_warp", "nodes/tex_fractal_noise",
                         "nodes/tex_gabor", "nodes/tex_loop_noise", "nodes/tex_noise", "nodes/tex_wavelet"]),
           menu("格子和細胞", ["nodes/tex_cells", "nodes/tex_hex", "nodes/tex_points", "nodes/tex_voronoi", "nodes/tex_voronoi_edge", "nodes/tex_worley"]),
           menu("顆粒和抖動", ["nodes/tex_bayer", "nodes/tex_blue_noise", "nodes/tex_ign", "nodes/tex_white_noise", "blender_sensor_noise"])]

TRANSFORM = ["nodes/rotate", "scale", "nodes/transform", "translate", SEP, "nodes/crop", SEP, "nodes/flip", "nodes/map_uv", "nodes/corner_pin", SEP, "blender_lens_distortion"]

POINTS = ["nodes/two_points", "nodes/coords", "nodes/curve_point"]      # 兩點關係, 座標轉換, 曲線上取點
N_("點與曲線")                             # (the name of their menu: translated as the other words of the interface are)

UTILITIES = [
    menu("數學", ["nodes/boolean_math", "nodes/clamp", "nodes/compare", "nodes/float_curve", "nodes/integer_math", "nodes/map_range", "nodes/math", "nodes/mix",
                  SEP, "nodes/range_convert", "nodes/stats"]),
    menu("向量", ["nodes/combine_xyz", "nodes/map_range", "nodes/mix", "nodes/separate_xyz", SEP,
                  "nodes/vector_curves", "nodes/vector_math", "nodes/vector_rotate"]),
    SEP,
    "nodes/normalize",
    SEP,
    "nodes/split", "nodes/switch", "nodes/index_switch", "nodes/menu_switch",
    SEP,
    "nodes/index", "nodes/random_value",
    node("迴圈區域（中間的節點做好幾輪）", type=ng.FILTER, ref="builtin:nodes/loop_input"),
    SEP,
    menu("點與曲線", POINTS),                 # (KiaseCut's own: after what Blender has)
]

# 字串: the nodes that work on words (nodegraph/valuenodes.py) - worked out on the CPU, in a node effect and in a 路徑效果 alike
STRINGS = ["nodes/str_join", "nodes/str_format", "nodes/str_slice", "nodes/str_replace", "nodes/str_length", "nodes/str_find", "nodes/str_match", SEP,
           "nodes/str_split", "nodes/str_line", "nodes/str_lines", SEP,
           "nodes/str_case", "nodes/str_trim", "nodes/str_reverse", "nodes/str_repeat", "nodes/str_pad", SEP,
           "nodes/str_typewriter", "nodes/str_scramble", SEP,
           "nodes/str_number", "nodes/str_time", "nodes/str_date", SEP,
           "nodes/names", "nodes/timeline_time"]

# 時間: timecodes, seconds, frames and dates (nodegraph/timenodes.py), after where a time comes from
TIMES = ["nodes/time", "nodes/timeline_time", "nodes/time_now", SEP,
         menu("時間碼", ["nodes/tc_write", "nodes/tc_read", "nodes/tc_split", "nodes/tc_join", "nodes/tc_math", "nodes/tc_rate"]),
         menu("日期", ["nodes/time_split", "nodes/date_join", "nodes/date_add", "nodes/date_diff", "nodes/date_format", "nodes/date_info", "nodes/date_unix"]), SEP,
         "nodes/time_convert", "nodes/time_range", SEP,
         "nodes/str_time", "nodes/str_date"]

# 列表: lists of numbers (valuenodes.py), worked out on the CPU
LISTS = ["nodes/list_make", "nodes/list_value", "nodes/list_range", SEP, "nodes/list_item", "nodes/list_length", "nodes/list_stat", SEP,
         "nodes/list_sort", "nodes/list_join", "nodes/list_slice", "nodes/list_reverse"]

SOUND = [node("聲音來源", type=ng.SOUND_SOURCE), node("電平 → 數值", type=ng.SOUND_LEVEL),
         node("波形", type=ng.SOURCE, kind="waveform"), node("頻譜", type=ng.SOURCE, kind="spectrum"),
         node("頻譜資料", type=ng.SOURCE, kind=ng.SPECTRUM_DATA)]       # (KiaseCut's own: nodegraph.py's sound links)

LAYOUT = [node("繞線點", type=ng.REROUTE), node("框架／註解", type=ng.FRAME)]

# The root, as Blender's NODE_MT_compositor_node_all_base (Tracking has no node here, the empty menus are left out)
ROOT = [
    menu("輸入", INPUT), menu("輸出", OUTPUT), menu("路徑", VECTOR),
    SEP,
    menu("色彩", COLOR), menu("創意", CREATIVE), menu("效果", FILTER),
    SEP,
    menu("去背", KEYING), menu("遮罩", MASK),
    SEP,
    menu("紋理", TEXTURE), menu("變換", TRANSFORM), menu("工具", UTILITIES),
]
# A 路徑效果's: only what works on outlines (the 路徑 menu), the numbers they take, and the input / reroute
PATH_ROOT = [
    menu("輸入", [INPUT[0], SEP, node("輸入（片段的輪廓）", type=ng.INPUT), node("參數輸入（效果自己的參數）", type=ng.PARAMS), SEP, INPUT[-2], INPUT[-1]]),
    menu("輸出", OUTPUT), menu("路徑", VECTOR),
    menu("工具", UTILITIES[:2] + [SEP, "nodes/switch", "nodes/index_switch", "nodes/menu_switch", SEP,
                                  node("LFO", type=ng.LFO), "nodes/index", "nodes/random_value", SEP, menu("點與曲線", POINTS)]),
    menu("字串", STRINGS), menu("時間", TIMES), menu("列表", LISTS),
    menu("聲音", [node("電平 → 數值", type=ng.SOUND_LEVEL)]),
    menu("佈局", [node("繞線點", type=ng.REROUTE), node("框架／註解", type=ng.FRAME)]),
]
# A text's own nodes (textnodes.py, which takes no node that is not here): what works on words and numbers, but nothing that reads the
# computer's clock by itself (系統時間, 分離時間) or that only the renderer knows (名稱, 時間線時間, 全局參數, sounds, pictures)
TEXT_ROOT = [
    menu("輸入", [node("原始內容", type=ng.INPUT), node("變數", type=ng.PARAMS), SEP, "nodes/time", SEP,
                  node("字串", type=ng.STRING), "nodes/value", "nodes/integer", "nodes/boolean"]),
    menu("字串", STRINGS[:STRINGS.index("nodes/names") - 1]),
    menu("時間", ["nodes/time", SEP, TIMES[4], menu("日期", [r for r in TIMES[5][2] if r != "nodes/time_split"]), SEP,
                  "nodes/time_convert", "nodes/time_range", SEP, "nodes/str_time", "nodes/str_date"]),
    menu("列表", LISTS),
    menu("數學", UTILITIES[0][2]),
    menu("工具", ["nodes/switch", "nodes/index_switch", "nodes/menu_switch", SEP, node("LFO", type=ng.LFO), "nodes/index", "nodes/random_value",
                  node("迴圈區域（中間的節點做好幾輪）", type=ng.FILTER, ref="builtin:nodes/loop_input")]),
    menu("輸出", OUTPUT),
    menu("佈局", [node("繞線點", type=ng.REROUTE), node("框架／註解", type=ng.FRAME)]),
]
AFTER = [menu("字串", STRINGS), menu("時間", TIMES), menu("列表", LISTS), menu("聲音", SOUND), menu("佈局", LAYOUT)]            # (after KiaseCut's own: Blender's Group and Layout come last)


# What the add menu's search finds a node by besides its name and its menu: the names Blender and other programs call it by, and what
# one would type for what it does ("add" finds 混合 and 數學, "bloom" the 眩光). Keyed by the filter's name in the layout above.
ALIASES = {
    "nodes/mix": "add subtract multiply divide blend color mix 加 加法 相加 減 乘 除 混合 色彩混合",
    "nodes/index": "index iteration loop for each 索引 第幾個 第幾次 迴圈",
    "nodes/random_value": "random rand seed 隨機 亂數 種子",
    "nodes/math": "add subtract multiply divide math 加 減 乘 除 運算 計算 數學",
    "nodes/vector_math": "add subtract multiply divide vector math 加 減 乘 除 向量運算",
    "nodes/vector_rotate": "rotate euler axis 旋轉 歐拉",
    "nodes/map_range": "remap range rescale 重新映射 範圍 對應 重映射",
    "nodes/clamp": "limit min max 限制 夾住 範圍",
    "nodes/compare": "compare equal not equal less greater 比較 等於 不等於 大於 小於 判斷 條件 if ===",
    "nodes/boolean_math": "boolean and or not xor nand nor imply 布林 且 或 非 互斥 邏輯 條件",
    "nodes/float_curve": "curve 曲線",
    "nodes/vector_curves": "curve 曲線",
    "nodes/rgb_curves": "curves color 色彩曲線 曲線",
    "nodes/bright_contrast": "brightness contrast 亮度 對比 明暗",
    "nodes/exposure": "brightness light 曝光 亮度",
    "nodes/gamma": "伽馬 gamma 中間調",
    "nodes/hue_sat_value": "hsv hue saturation value brightness 色相 飽和度 明度 色調",
    "nodes/alpha_over": "over overlay composite layer merge 合成 疊圖 疊加 圖層 蓋上",
    "nodes/set_alpha": "alpha transparent opacity 透明 透明度 不透明",
    "nodes/combine": "combine rgb hsv ycc channel 合併 組合 通道",
    "nodes/separate_color": "separate split rgb hsv ycc channel 分離 拆開 通道",
    "nodes/combine_xyz": "combine vector 合併 組合 向量",
    "nodes/separate_xyz": "separate split vector 分離 拆開 向量",
    "nodes/blackbody": "temperature kelvin color 色溫 黑體 溫度",
    "nodes/rgb_to_bw": "grayscale grey gray desaturate black white 灰階 灰度 黑白 去色",
    "invert": "invert color negative inverse 反相 反色 負片",
    "blender_color_ramp": "gradient colorramp color ramp 色彩漸變 色階 漸變 漸層",
    "nodes/tex_gradient": "gradient ramp 漸變 漸層",
    "nodes/tex_noise": "noise perlin fbm cloud 雜訊 噪訊 噪點 雲",
    "nodes/tex_fractal_noise": "noise value simplex perlin fbm turbulence ridged ridge fractal fire lightning 雜訊 噪聲 分形 湍流 山脊 火焰 閃電",
    "nodes/tex_white_noise": "noise random 白雜訊 隨機 噪點",
    "nodes/tex_domain_warp": "domain warp warped noise marble smoke cloud swirl ink 域扭曲 扭曲 大理石 煙 雲 墨水 雜訊 噪聲",
    "nodes/tex_ae_fractal": "after effects ae fractal noise turbulent evolution loop block spline 分形雜訊 碎形 湍流 演化 循環 雜訊 噪聲",
    "nodes/tex_loop_noise": "loop loopable seamless tileable simplex 4d animated noise 循環 無縫 拼貼 動態 雜訊 噪聲",
    "nodes/tex_wavelet": "wavelet sparse convolution band limited noise 小波 稀疏卷積 雜訊 噪聲",
    "nodes/tex_cells": "cell pattern cell noise block mosaic pixel tiles grid random 方塊 馬賽克 像素 磁磚 格子 雜訊 噪聲",
    "nodes/tex_hex": "hexagon hex triangle honeycomb grid low poly tiles 六角 六角形 蜂巢 三角 三角形 低多邊形 磁磚",
    "nodes/tex_worley": "worley cellular voronoi f1 f2 crackle cracks cells 細胞 龜裂 碎裂 裂紋 雜訊 噪聲",
    "nodes/tex_truchet": "truchet maze 10 print tiles arcs 迷宮 拼貼 弧線 管線",
    "nodes/tex_blue_noise": "blue noise dither threshold void and cluster 藍噪聲 藍雜訊 抖動 門檻 顆粒",
    "nodes/tex_bayer": "bayer ordered dither matrix threshold retro pixel 有序抖動 抖動 網點 像素風 復古",
    "nodes/tex_ign": "interleaved gradient noise ign dither jimenez 交錯梯度 抖動 噪聲",
    "nodes/tex_colored_noise": "pink brown brownian red blue violet white noise 1/f spectrum random walk wobble 粉紅 布朗 紅 藍 紫 白 雜訊 噪聲 頻譜 晃動",
    "nodes/tex_voronoi": "cell worley 細胞 沃羅諾伊",
    "nodes/tex_voronoi_edge": "voronoi worley cell crack f2 f1 edge 細胞 裂紋 龜裂 龜甲 邊緣",
    "nodes/tex_curl": "curl noise flow streamline lic velocity fluid 流線 流場 速度場 煙 流體 扭曲",
    "nodes/tex_points": "points dots scatter stars dust poisson blue noise white noise 撒點 噪點 星星 星空 灰塵 藍噪聲 白噪聲 藍雜訊",
    "nodes/tex_checker": "checkerboard chess 棋盤",
    "nodes/tex_brick": "tile wall 磚 瓷磚",
    "nodes/tex_wave": "wave band ring 波 條紋",
    "nodes/tex_magic": "psychedelic 魔法 迷幻",
    "nodes/rotate": "angle spin turn 旋轉 轉",
    "nodes/transform": "move scale rotate translate resize 移動 縮放 旋轉 變形 位移",
    "nodes/crop": "cut trim 裁切 剪裁 裁剪",
    "nodes/flip": "mirror reverse 翻轉 鏡像 水平 垂直",
    "nodes/map_uv": "displace warp uv 貼圖 扭曲",
    "nodes/corner_pin": "corner pin perspective plane homography warp unwarp 四角定位 四角 透視 平面 對齊 貼上 拉平 反向 螢幕 角點",
    "nodes/dilate_erode": "grow shrink expand contract mask edge 擴張 侵蝕 膨脹 收縮 邊緣",
    "nodes/filter": "filter 濾鏡 sharpen soften sobel laplace prewitt kirsch shadow edge 銳化 柔化 邊緣 陰影 濾波",
    "nodes/rounded_square_mask": "box mask rectangle 方形 矩形 遮罩 圓角",
    "nodes/normalize": "range 0 1 正規化 歸一化",
    "nodes/switch": "if select toggle condition 切換 開關 條件 選擇",
    "nodes/index_switch": "select choose number 索引 切換 選擇",
    "nodes/menu_switch": "select choose 選單 切換 選擇",
    "nodes/split": "compare side by side 分割 分屏 左右",
    "nodes/time": "frame seconds scene 時間 影格 秒 幀",
    "nodes/coordinate": "uv position coords texture coordinate 座標 位置",
    "nodes/image_info": "size resolution width height 大小 尺寸 解析度 寬 高",
    "nodes/source_resolution": "source size resolution width height media original 來源 素材 原始 大小 尺寸 解析度 寬 高",
    "nodes/canvas_resolution": "canvas project size resolution width height 畫布 專案 大小 尺寸 解析度 寬 高",
    "nodes/range_convert": "map range remap convert min max rescale 範圍 轉換 映射 最大 最小 換算",
    "nodes/value": "float number constant 浮點 數字 常數",
    "nodes/integer": "int number constant 整數 數字 常數",
    "nodes/vector": "xyz constant 向量 常數",
    "nodes/rgb": "color constant 顏色 色彩 常數",
    "nodes/curve": "bezier ease spline constant 曲線 常數 緩動",
    "nodes/menu": "choice option enum constant 選單 選項 常數",
    "nodes/boolean": "bool true false switch 布林 真 假 開關",
    "blender_glare": "bloom glow fog glow streaks star simple star ghosts lens flare light 光暈 泛光 輝光 眩光 星芒 條紋 鬼影 光線",
    "blender_lens_distortion": "distortion fisheye barrel chromatic aberration dispersion 鏡頭 畸變 魚眼 色差 色散",
    "blender_sensor_noise": "grain noise iso film 噪點 顆粒 底片 感光",
    "blender_vignette": "vignette darken edge corner 暗角 邊緣 變暗",
    "blur": "gaussian box soften smooth defocus 高斯 模糊 柔化 平滑",
    "lens_blur": "bokeh depth of field dof defocus aperture 景深 散景 失焦 光圈",
    "motion_blur": "directional trail streak 動態 方向 殘影 拖影",
    "oil_paint": "painting kuwahara 油畫 繪畫",
    "pixelate": "mosaic pixel 馬賽克 像素",
    "dot_matrix": "halftone dots 點陣 網點",
    "posterize": "levels reduce colors 色調分離 色階",
    "chroma_key": "green screen blue screen keying remove background 綠幕 藍幕 去背 摳圖 色鍵",
    "value_key": "luma key luminance key brightness remove background 亮度 去背 摳圖 明度鍵",
    "scale": "resize zoom bigger smaller 縮放 放大 縮小 尺寸",
    "translate": "move position offset 位移 移動 平移 位置",
    "nodes/loop_input": "repeat zone for each loop iteration 迴圈 重複 疊代",
    "nodes/time_split": "date clock time separate split year month day hour minute second am pm weekday 時鐘 日期 年 月 日 時 分 秒 星期 系統時間 拆開 分離",
    "nodes/time_now": "now clock today date time zone utc timezone unix 現在 時鐘 今天 時區 日期",
    "nodes/tc_read": "timecode to seconds smpte parse read 時間碼 讀取 轉換 解析",
    "nodes/tc_write": "seconds to timecode smpte dropframe format 時間碼 丟格 轉換",
    "nodes/tc_split": "separate split timecode smpte hours minutes seconds frames 拆開 時間碼 時 分 秒 格",
    "nodes/tc_join": "combine join make timecode smpte 合併 時間碼 時 分 秒 格",
    "nodes/tc_math": "add subtract timecode difference duration calculator 時間碼 加 減 計算 長度",
    "nodes/tc_rate": "framerate conversion fps conform retime 23.976 24 25 29.97 30 影格率 轉換 時間碼",
    "nodes/time_convert": "convert units milliseconds seconds minutes hours days frames beats bpm 單位 轉換 毫秒 秒 分 時 天 影格 拍 節拍",
    "nodes/time_range": "between range inside progress in out schedule 區間 之間 進度 時段",
    "nodes/date_join": "combine date make 合併 日期 年 月 日",
    "nodes/date_add": "add subtract date days months offset 日期 加 減 天 月 年",
    "nodes/date_diff": "difference between dates days until since countdown age 相差 天數 倒數 還有幾天",
    "nodes/date_format": "format date strftime 格式 日期 星期",
    "nodes/date_info": "day of year week number leap year days in month 第幾天 第幾週 閏年",
    "nodes/date_unix": "unix timestamp epoch to date 時間戳 轉換 日期",
    "nodes/str_number": "value to string number to text 數字 轉 字串",
    "nodes/str_case": "lowercase uppercase lower upper title case capitalize 大寫 小寫",
    "nodes/str_pad": "padstart padend pad left right zero fill leading zeros align 補零 補 0 補空白 對齊 填滿",
    "nodes/str_trim": "strip whitespace spaces 空白",
}


# The same for the nodes that are no filter (a node of the layout's ("node", label, node)): keyed by node_key.
NODE_ALIASES = {
    "params": "group input parameters 群組輸入 參數",
    "input": "group input render layers image 群組輸入 畫面",
    "viewer": "viewer preview composite output 預覽 輸出",
    "reroute": "reroute dot 繞線",
    "frame": "frame note comment 框架 註解",
    "string": "string text words 字串 文字",
    "font": "font typeface 字體 字型",
    "lfo": "lfo oscillator wave sine wiggle 振盪 波",
    "soundsrc": "sound audio source track bus 聲音 音訊",
    "soundlevel": "level meter amplitude volume loudness audio to value audio amplitude 電平 音量",
    "source/image": "image picture photo file 圖片 照片",
    "source/svg": "svg vector image 矢量 圖片",
    "source/video": "movie clip video footage 影片",
    "source/compound": "compound precomp nested 複合",
    "source/track": "timeline track layer 時間線 軌道",
    "source/text": "text words title 文字",
    "source/waveform": "audio waveform wave 波形",
    "source/spectrum": "audio spectrum frequency 頻譜",
    "source/spectrumdata": "spectrum data fft frequency audio 頻譜",
    # 路徑 (Blender's Geometry Nodes' and After Effects' names for the same)
    "vector/line": "line curve line 線",
    "vector/add": "join geometry merge paths combine 合併",
    "vector/boolean": "mesh boolean curve boolean merge paths union difference intersect exclude 聯集 差集 交集",
    "vector/move": "translate set position transform move 移動",
    "vector/rotate": "transform rotate 旋轉",
    "vector/scale": "transform scale resize 縮放",
    "vector/mirror": "flip mirror 翻轉",
    "vector/trim": "trim curve trim paths 修剪",
    "vector/points": "curve to points resample curve sample points 取點",
    "vector/measure": "curve length length area perimeter 長度 面積",
    "vector/scatter": "distribute points scatter random points 撒點",
    "vector/grid": "grid points 網格",
    "vector/vertices": "curve to points vertices control points 頂點",
    "vector/pick_point": "sample curve sample index point at index 取點",
    "vector/point_count": "domain size count number of points 數量",
    "vector/instance": "instance on points copy to points clone 實例",
    "vector/connect": "connect points curve line polyline 連線",
    "vector/appearance": "set material fill stroke color style cap align 填色 外框 邊框 樣式 端點",
    "vector/gradline": "gradient stroke 漸層",
    "vector/inked": "variable width stroke 粗細",
    "vector/taper": "taper width tapered stroke 錐形",
    "vector/offset": "offset path inset outset grow shrink 偏移",
    "vector/outline": "stroke to shape outline curve to mesh 輪廓",
    "vector/simplify": "simplify decimate reduce points 簡化",
    "vector/round": "fillet curve round corners 圓角",
    "vector/reverse": "reverse curve reverse path 反向",
    "vector/ripple": "offset copies contour lines ripple 輪廓 波紋",
    "vector/movepoints": "set position move points 移動",
    "vector/wave": "wave sine 波浪",
    "vector/zigzag": "zig zag zigzag sawtooth 鋸齒",
    "vector/warp": "warp envelope arc arch flag fisheye inflate squeeze 彎曲 弧形 旗形 魚眼",
    "vector/freedistort": "free distort corner pin perspective envelope 自由扭曲 透視",
    "vector/subdivide": "add anchor points subdivide curve subdivide resample 增加 錨點 細分",
    "vector/smooth": "smooth path smooth curve 平滑",
    "vector/blend": "blend steps interpolate 混合 漸變",
    "vector/morph": "morph shape tween interpolate 補間 變形",
    "vector/scribble": "scribble hatch hatching sketch fill 塗鴉 排線",
    "vector/dash": "dashed stroke dash dotted marching ants 虛線",
    "vector/arrow": "arrowhead arrow 箭頭",
    "vector/spiral": "spiral curve spiral 螺旋",
    "vector/pathfinder": "pathfinder divide trim merge crop minus back unite flatten 路徑管理員 分割 裁切 合併 平面化 扁平化",
    "vector/tile": "tile tiling pattern repeat brick hexagon honeycomb tessellate wallpaper 平鋪 鋪滿 拼貼 圖樣 磁磚 磚塊 蜂巢 重複",
    "source/path": "path pen pencil draw drawing freehand bezier line curve stroke 路徑 鋼筆 鉛筆 手繪 畫 線 曲線",
    "vector/slice": "slice shatter fracture cut pieces shards random glass crack 切片 切割 碎片 碎裂 玻璃 裂開 隨機",
    "vector/carry": "move pieces along path line flow push attract shards displace 碎片 移動 沿線 流動 推開 吸 散開",
    "vector/noise": "roughen wiggle noise displace jitter 雜訊",
    "vector/twist": "twist 扭轉",
    "vector/bulge": "pucker bloat inflate pinch 膨脹 捏縮",
    "vector/bend": "curve deform bend along path 彎曲",
    "vector/stagger": "stagger text animator per character 逐字",
    "vector/random": "random per item 隨機",
    "vector/array": "repeater array duplicate copies 陣列 重複",
    "vector/iterate": "iterate fractal recursive 疊代 分形",
}


def node_key(node):
    """A node that is no filter as NODE_ALIASES names it: its type, a source's "source/kind", a vector node's "vector/op"."""
    if node.get("type") == ng.SOURCE:
        if ng.is_drawn_path(node):
            return "source/path"
        if node.get("kind") == "vector":
            return "vector/" + str(node.get("op", ""))
        return "source/" + ("svg" if node.get("svg") else str(node.get("kind", "")))
    return str(node.get("type", ""))


def node_aliases(node):
    """The search words of a node that is no filter (a dict as the layout adds it), or ""."""
    return NODE_ALIASES.get(node_key(node), "")


# The choices of a menu parameter that the search lists one by one (as Blender's does: Math > Floor), the node made with that choice
# set. ref: (the parameter, the choices' English names in the order of the parameter's menu).
PRESETS = {
    "nodes/tex_points": ("distribution", "white noise points|blue noise points"),
    "nodes/tex_fractal_noise": ("basis", "value|simplex|perlin"),
    "nodes/tex_colored_noise": ("kind", "white noise|pink noise|brown noise|blue noise|violet noise|custom spectrum"),
    "nodes/tex_hex": ("shape", "hexagon|triangle"),
    "nodes/math": ("op", "add|subtract|multiply|divide|multiply add|power|logarithm|square root|inverse square root|absolute|exponent|minimum|maximum|"
                         "less than|greater than|sign|compare|smooth minimum|smooth maximum|round|floor|ceil ceiling|truncate|fraction|truncated modulo|"
                         "floored modulo|wrap|snap|ping pong|sine sin|cosine cos|tangent tan|arcsine arcsin|arccosine arccos|arctangent arctan|"
                         "arctan2 atan2|hyperbolic sine sinh|hyperbolic cosine cosh|hyperbolic tangent tanh|to radians|to degrees"),
    "nodes/vector_math": ("op", "add|subtract|multiply|divide|multiply add|cross product|project|reflect|refract|faceforward|dot product|distance|length|"
                                "scale|normalize|absolute|power|sign|minimum|maximum|round|floor|ceil ceiling|fraction|modulo|wrap|snap|sine sin|"
                                "cosine cos|tangent tan"),
    "nodes/mix": ("blend", "mix|darken|multiply|color burn|lighten|screen|color dodge|add|overlay|soft light|linear light|difference|exclusion|"
                           "subtract|divide|hue|saturation|color|value"),
}


def aliases_of(ref):
    """The search words of a node's filter ref ("builtin:nodes/mix"), or ""."""
    return ALIASES.get(str(ref)[len("builtin:"):], "") if str(ref).startswith("builtin:") else ""


def ref_of(item):
    return "builtin:" + item


def placed(items=None):
    """The filter refs the layout holds."""
    out = set() if items is not None else {"builtin:nodes/loop_output"}   # (a zone's output comes with its input)
    for it in (ROOT + AFTER if items is None else items):
        if isinstance(it, str):
            if it not in (SEP, SHAPES, PARTICLES):
                out.add(ref_of(it))
        elif it[0] == "menu":
            out |= placed(it[2])
        elif it[0] == "node" and it[2].get("ref"):
            out.add(it[2]["ref"])
    return out
