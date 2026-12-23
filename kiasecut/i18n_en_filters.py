"""English of the built-in filters (kiasecut/filters/*.glsl): their names, categories, panels,
parameters, choices and descriptions. A user's own filter files are never translated.

A word that i18n_en.py already has is not repeated here; where the filters need another English
for it than the rest of the program, it is "filter|Chinese"."""

TEXTS = {
    # -- the same word, another meaning in a filter ---------------------------------------------------
    "filter|速度": "Speed",
    # (an effect's name, where the word means another thing elsewhere or names another node too)
    "fxname|暗角": "Vignette (soft)",              # (the CRT's 暗角 is a vignette; Blender's Vignette is a node of its own beside it)
    "fxname|Transform": "Transform (anchor)",     # (Blender's 變換 is the node Transform)
    "filter|反相": "Invert",
    "filter|動態": "Motion",

    # -- the node effect ------------------------------------------------------------------------------
    "節點": "Nodes",
    "節點效果": "Node effect",
    "路徑效果": "Path effect",
    "用路徑節點改形狀的輪廓": "Changes the outline of a shape with path nodes",
    "用節點編輯器組出來的效果": "An effect built in the node editor",

    # -- categories -----------------------------------------------------------------------------------
    "光效": "Light",
    "去背": "Keying",
    "天氣": "Weather",
    "扭曲": "Distort",
    "時間": "Time",
    "模糊": "Blur",
    "產生": "Generate",
    "粒子": "Particles",
    "色彩": "Color",
    "變形": "Transform",
    "風格": "Stylize",

    # -- Blender's ----------------------------------------------------------------------------------------
    "Blender 的 Color Ramp：輸入是數值（Fac），所以進來的圖都先變成黑白（明度），再把每個像素的明度對應到漸變上的顏色；「透明度」輸出是漸變在那個位置的透明度（黑白的圖）":
        "Blender's Color Ramp: the input is a number (Fac), so the picture is first made black and white (value), "
        "then each pixel's value picks a color from the ramp. The Alpha output is the ramp's opacity there (as a "
        "black-and-white picture)",
    "色彩漸變": "Color ramp",
    "插值": "Interpolation",
    "線性": "Linear",
    "緩和": "Ease",
    "固定": "Constant",
    "基數": "Cardinal",
    "B 樣條": "B-spline",
    "色彩模式": "Color mode",
    "色相插值": "Hue interpolation",
    "最近": "Near",
    "最遠": "Far",
    "順時針": "Clockwise",
    "逆時針": "Counterclockwise",
    "Blender 合成器的 Glare：亮部的光暈、鬼影、光芒、霧光、星芒、光束（在線性光裡運算）":
        "The Glare of Blender's compositor: bloom, ghosts, streaks, fog glow, star and sun beams from the bright "
        "parts (worked out in linear light)",
    "亮部": "Highlights",
    "調整": "Adjust",
    "光芒": "Glare",
    "品質": "Quality",
    "高": "High",
    "中": "Medium",
    "低": "Low",
    "亮度門檻": "Threshold",
    "門檻柔邊": "Threshold softness",
    "限制亮度": "Clamp brightness",
    "最大亮度": "Maximum brightness",
    "強度": "Strength",
    "飽和度": "Saturation",
    "光的顏色": "Light color",
    "光散到透明區域": "Spread onto transparency",
    "大小": "Size",
    "光芒數": "Streaks",
    "光芒角度": "Streak angle",
    "光芒長度": "Streak length",
    "光芒衰減": "Streak fade",
    "色彩調變": "Color modulation",
    "斜向星芒": "Diagonal star",
    "光源位置": "Light position",
    "計算全圖": "Use the whole picture",
    "filter|限制範圍": "Limit to the picture",
    "鏡像邊界": "Mirror edges",
    "Blender 合成器的 Lens Distortion：鏡頭的桶狀／枕狀變形和色散（照 Blender 的做法，在線性光裡運算）；「水平」是投影機式的左右色散":
        "The Lens Distortion of Blender's compositor: barrel / pincushion distortion and dispersion (as Blender "
        "does it, in linear light). Horizontal is a projector's sideways dispersion",
    "放射": "Radial",
    "水平": "Horizontal",
    "色散": "Dispersion",
    "抖動取樣": "Jitter",
    "填滿畫面": "Fit to frame",
    "Blender 合成器的 Sensor Noise：感光元件的亮度雜訊和色彩雜訊（在線性光裡運算）":
        "The Sensor Noise of Blender's compositor: a camera sensor's luminance and color noise (in linear light)",
    "亮度雜訊": "Luminance noise",
    "色彩雜訊": "Chroma noise",
    "動畫": "Animate",
    "Blender 合成器的 Vignette：圓角矩形的暗角，可以調大小、位移（以圖中心為 0，X 向右、Y 向上，長邊的一半是 1，跟 Blender 一樣）、角度（在線性光裡運算）。「遮罩」輸出是暗角的範圍（黑白的圖，邊緣 1、中間 0，不受強度影響，跟 Blender 的 Vignette 一樣）":
        "The Vignette of Blender's compositor: a rounded-rectangle vignette with size, offset (0 at the center, X "
        "right, Y up, half the long side is 1, as in Blender) and angle (in linear light). The Mask output is the "
        "vignette's area (black and white, 1 at the edge and 0 in the middle, whatever the strength, as in Blender)",
    "柔邊": "Softness",
    "圓角": "Roundness",
    "位移": "Offset",
    "角度": "Angle",

    # -- light, motion, keying, weather ---------------------------------------------------------------------
    "漏光": "Light leak",
    "底片漏光：暖色的光斑從畫面邊緣慢慢飄進來，用濾色疊上去":
        "A film light leak: warm patches of light drift in from the edges, screened over the picture",
    "顏色 1": "Color 1",
    "顏色 2": "Color 2",
    "飄動速度": "Drift speed",
    "種子": "Seed",
    "鏡頭光斑": "Lens flare",
    "強光照進鏡頭：光源的亮點、橫向光條、光環，和沿著畫面中心排開的鬼影":
        "Strong light into the lens: the bright source, a horizontal streak, a halo, and ghosts in a line through "
        "the center",
    "顏色": "Color",
    "橫向光條": "Horizontal streak",
    "鬼影": "Ghosts",
    "光環": "Halo",
    "呼吸縮放": "Zoom pulse",
    "畫面規律地放大再縮回": "The picture grows and shrinks back in a steady beat",
    "放大幅度": "Zoom amount",
    "每秒次數": "Times per second",
    "中心": "Center",
    "晃動": "Shake",
    "手持鏡頭般的隨機晃動（稍微放大，邊緣才不會露出來）":
        "Random shake, like a handheld camera (enlarged a little so the edges never show)",
    "幅度": "Amount",
    "旋轉幅度": "Rotation amount",
    "放大": "Zoom",
    "滾動": "Scroll",
    "讓物件或整個畫面持續往一個方向捲動（像 OBS 的 Scroll），可以循環":
        "Keeps scrolling the object or the whole frame one way (like OBS's Scroll), looping if wanted",
    "捲動範圍": "Scroll area",
    "物件": "Object",
    "水平速度 px/秒": "Horizontal speed, px/s",
    "垂直速度 px/秒": "Vertical speed, px/s",
    "循環": "Loop",
    "緩慢推近": "Slow push-in",
    "整段時間從一個大小慢慢縮放、平移到另一個（Ken Burns 效果）；起始比結束大就是拉遠":
        "Zooms and pans slowly from one framing to another over the whole clip (Ken Burns); a start larger than the "
        "end pulls out",
    "起始放大": "Start zoom",
    "結束放大": "End zoom",
    "起始中心": "Start center",
    "結束中心": "End center",
    "速度變化": "Easing",
    "平滑": "Smooth",
    "漸快": "Ease in",
    "漸慢": "Ease out",
    "色相循環": "Hue cycle",
    "顏色隨時間繞著色環轉（彩虹變色）": "Colors turn around the color wheel over time (rainbow)",
    "每秒幾圈": "Turns per second",
    "起始色相": "Start hue",
    "畫面上的色差": "Hue spread across the frame",
    "閃光": "Flash",
    "一閃一閃再淡掉；頻率 0：只在開頭閃一次，淡到片段結束":
        "Flashes and fades. Frequency 0: one flash at the start, fading until the clip ends",
    "消退速度": "Fade speed",
    "明度去背": "Luma key",
    "只留下明度在最小和最大之間的部分，其他變透明；可以反轉、只看遮罩，或把留下的部分換成一個顏色（在線性光裡運算）":
        "Keeps only what has a value between the minimum and the maximum; the rest turns transparent. Can be "
        "inverted, shown as a mask, or filled with one color (in linear light)",
    "顯示遮罩": "Show mask",
    "反轉遮罩": "Invert mask",
    "最大 %": "Maximum %",
    "最小 %": "Minimum %",
    "換成自訂顏色": "Replace with a color",
    "自訂顏色": "Custom color",
    "明暗轉透明度": "Luma to alpha",
    "畫面的明暗變成透明度（亮的不透明、暗的透明），填上一個顏色；可以反過來（在線性光裡運算）":
        "The picture's light and dark become its opacity (bright opaque, dark transparent), filled with one color; "
        "can be reversed (in linear light)",
    "反轉明暗": "Invert luminance",
    "色度去背": "Chroma key",
    "綠幕、藍幕去背：接近選定顏色的地方變透明": "Green / blue screen keying: what is close to the picked color turns transparent",
    "去背顏色": "Key color",
    "容許範圍": "Tolerance",
    "邊緣柔和": "Edge softness",
    "去除溢色": "Spill removal",
    "下雨": "Rain",
    "雨絲從上面落下，遠近三層，可以斜著下；從沒有雨開始下（時間偏移：開始時已經下了幾秒）":
        "Rain falling in three layers of depth, slanted if wanted; it starts from no rain (Time offset: how many "
        "seconds it has been raining at the start)",
    "雨量": "Rain amount",
    "傾斜": "Slant",
    "雨絲長度": "Streak length of the rain",
    "亮度": "Brightness",
    "畫面變暗": "Darken picture",
    "時間偏移（秒）": "Time offset (s)",
    "下雪": "Snow",
    "雪花飄落，遠近三層，會左右飄、可以被風吹；從沒有雪開始下（時間偏移：開始時已經下了幾秒）":
        "Snow falling in three layers of depth, swaying and blown by wind; it starts from no snow (Time offset: how "
        "many seconds it has been snowing at the start)",
    "雪量": "Snow amount",
    "雪花大小": "Flake size",
    "風": "Wind",
    "不透明度": "Opacity",

    # -- distort ---------------------------------------------------------------------------------------------
    "[KILO] 遮罩位移": "[KILO] Mask displace",
    "用一張遮罩（可以接圖片當顏色）把畫面位移：大小、偏移，可以選擇是否裁掉邊緣（在線性光裡運算）":
        "Displaces the picture by a mask (a picture can be set as the color): size and offset, optionally clipping "
        "the edges (in linear light)",
    "遮罩": "Mask",
    "偏移": "Shift",
    "裁掉邊緣": "Clip edges",
    "[KILO] 遮罩位移（RGBA 各自）": "[KILO] Mask displace (per RGBA)",
    "紅、綠、藍、透明度四個通道各用自己的遮罩、大小和裁邊來位移（在線性光裡運算）":
        "Red, green, blue and alpha are each displaced with a mask, size and edge clipping of their own (in linear "
        "light)",
    "紅": "Red",
    "綠": "Green",
    "藍": "Blue",
    "透明度": "Alpha",
    "分屏": "Split screen",
    "同一個畫面排成幾欄幾列": "The same picture laid out in columns and rows",
    "欄數": "Columns",
    "列數": "Rows",
    "相鄰的鏡射": "Mirror neighbors",
    "水波紋": "Ripple",
    "從一點往外擴散的一圈圈水波": "Rings of water spreading out from a point",
    "波長": "Wavelength",
    "擴散速度": "Spread speed",
    "往外衰減": "Falloff outward",
    "波浪": "Wave",
    "畫面像水波一樣擺動": "The picture sways like water",
    "漩渦": "Swirl",
    "畫面繞著中心扭轉": "Twists the picture around the center",
    "熱浪": "Heat haze",
    "像隔著熱空氣看：畫面細細地扭動，往上飄": "As through hot air: the picture wriggles finely and drifts upward",
    "波紋大小": "Ripple size",
    "色彩分離": "Color separation",
    "紅、綠、藍三個通道各自往不同方向位移（色散）：X、Y 的位移量，加上每個通道的位移比例，可以裁掉邊緣（在線性光裡運算）":
        "Red, green and blue each move their own way (dispersion): an X and Y offset times each channel's ratio, "
        "optionally clipping the edges (in linear light)",
    "X 位移比例": "X offset ratio",
    "Y 位移比例": "Y offset ratio",
    "萬花筒": "Kaleidoscope",
    "畫面切成扇形再鏡射，排成一圈": "A wedge of the picture, mirrored around in a circle",
    "片數": "Segments",
    "旋轉": "Rotation",
    "鏡像": "Mirror",
    "翻轉畫面，或把一半鏡射到另一半變成對稱": "Flips the picture, or mirrors one half onto the other",
    "左右翻轉": "Flip horizontally",
    "上下翻轉": "Flip vertically",
    "左右對稱": "Mirror left / right",
    "上下對稱": "Mirror top / bottom",
    "魚眼": "Fisheye",
    "正值：中間鼓起來放大；負值：往中間縮": "Positive: the middle bulges out; negative: it pinches in",

    # -- LUT, Log 轉換 (lut.glsl, log_convert.glsl, lut.py, logcurves.py) ------------------------------------------------
    "LUT 檔": "LUT file",
    "套用一個 .cube 色彩查找表（LUT）：相機廠商給的 Log 轉換、調色軟體匯出的風格。3D 和 1D 的 .cube 都可以。強度 0 是原本的顏色，1 是 LUT 的顏色":
        "Applies a .cube colour look-up table (LUT): a camera maker's Log conversion, a look exported from a grading program. "
        "3D and 1D .cube files both work. Strength 0 is the colour as it was, 1 the LUT's",
    "Log 轉換": "Log conversion",
    "Log 格式": "Log format",
    "把相機拍的 Log 畫面（灰灰的、沒什麼對比）轉成一般的 Rec.709 畫面，不用另外找 LUT 檔：選相機的 Log 格式，照廠商公開的曲線和色域換算。曝光可以先調亮調暗（以檔為單位），亮部用柔和肩部慢慢收，不會一下子爆白；色域壓縮把相機拍到、Rec.709 卻顯示不出的鮮豔顏色慢慢收回來，不直接截掉。要照廠商的 LUT 調，就用「LUT」效果套他們的 .cube":
        "Turns a camera's Log picture (grey, flat) into an ordinary Rec.709 picture without a LUT file: pick the camera's Log "
        "format and it is converted with the curve and gamut its maker published. Exposure can be raised or lowered first (in "
        "stops); a soft shoulder rolls the highlights off instead of clipping them at once, and gamut compression draws colours the "
        "camera saw but Rec.709 cannot show back in gently instead of cutting them off. For the maker's own look, put their "
        ".cube on with the LUT effect",
    "曝光（檔）": "Exposure (stops)",
    "無（直接裁切）": "None (clip)",
    "柔和肩部": "Soft shoulder",
    "輸出曲線": "Output curve",
    "色域壓縮": "Gamut compression",

    # -- 防手震 (stabilize.glsl, stabilize.py) ---------------------------------------------------------------------------
    "防手震": "Stabilize",
    "讓晃動的影片變穩：在時間線上的影片片段按右鍵「防手震」會分析整段畫面（或用這個片段的追蹤點），之後這裡的設定都可以隨時改，不用重新分析。平滑：保留鏡頭本來的移動，只去掉抖動，秒數越大越穩；鎖定：像架在腳架上，停在第一格的位置。邊緣自動放大剛好蓋住露出來的空白（固定放大一個倍數，或是依晃動的大小慢慢放大縮小），也可以選不放大（留空白）。手機拍的快速晃動會讓畫面像果凍一樣歪，把果凍效應修正調高可以拉直。片段自己的位置、縮放、旋轉不會被改，關掉這個效果就回到原本的樣子":
        "Steadies shaky video: right-click a video clip on the timeline > Stabilize analyses the whole clip (or uses its track "
        "points); after that every setting here can change at any time without analysing again. Smooth keeps the camera's own "
        "moves and only takes the shake out (more seconds: steadier); Lock holds it as on a tripod, where the first frame is. "
        "The edge is zoomed in just enough to hide the uncovered parts (by one amount all through, or easing in and out with "
        "the size of the shake), or not zoomed (left empty). Quick shakes make phone video wobble like jelly: turn Rolling "
        "shutter fix up to straighten it. The clip's own position, scale and rotation are not changed; switching the effect "
        "off brings the clip back as it was",
    "依據": "Based on",
    "自動分析": "Automatic analysis",
    "平滑（秒）": "Smoothing (s)",
    "修正位置": "Correct position",
    "修正旋轉": "Correct rotation",
    "修正縮放": "Correct scale",
    "邊緣": "Edge",
    "自動放大": "Zoom in automatically",
    "不放大（留空白）": "No zoom (leave empty)",
    "再放大": "Zoom in more",
    "動態放大": "Zoom with the shake",
    "果凍效應修正": "Rolling shutter fix",
    "鎖定": "Lock",

    # -- time ------------------------------------------------------------------------------------------------------
    "凍結": "Freeze",
    "停在效果剛套用上的那一格：套在片段上，片段（影片、複合片段、關鍵幀動畫）一直顯示它的第一格；當成效果片段，下面的軌道一直顯示效果片段開始時的畫面":
        "Holds the frame where the effect starts. On a clip, the clip (video, compound, keyframe animation) keeps "
        "showing its first frame; as a filter clip, the tracks below keep showing what they did when it began",
    "降低幀數": "Lower frame rate",
    "讓片段像低幀率一樣一格一格地跳（停格動畫感）：影片、複合片段和關鍵幀動畫都只在這個幀率更新":
        "Makes the clip step like a low frame rate (a stop-motion feel): video, compounds and keyframe animation "
        "update only at this rate",
    "幀數": "Frame rate",
    "動態模糊": "Motion blur",
    "片段畫面裡任何在動的東西都沿著移動的方向模糊（像 After Effects 的 CC Force Motion Blur）：關鍵幀、表達式、文字和形狀的動畫、複合片段裡的片段、影片的畫面；沒在動的時候不模糊":
        "Blurs whatever moves in the clip along its motion (like After Effects' CC Force Motion Blur): keyframes, "
        "expressions, text and shape animation, clips inside a compound, video frames. Nothing blurs while still",
    "快門角度": "Shutter angle",
    "取樣": "Samples",

    # -- blur -----------------------------------------------------------------------------------------------------------
    "放射模糊": "Zoom blur",
    "從中心往外衝的模糊": "A blur rushing out from the center",
    "散景模糊": "Bokeh blur",
    "像鏡頭失焦的圓形模糊，亮點會散成一顆顆光斑": "A round blur like a lens out of focus; bright points spread into discs",
    "半徑": "Radius",
    "光斑亮度": "Bokeh brightness",
    "數字模糊": "Number blur",
    "只用一個數字控制的模糊：可選模糊類型、延伸邊界、分離（在線性光裡運算）":
        "A blur set by one number: blur type, extended bounds and separable passes (in linear light)",
    "數值": "Value",
    "平坦": "Flat",
    "帳篷": "Tent",
    "二次": "Quadratic",
    "三次": "Cubic",
    "高斯": "Gaussian",
    "快速高斯": "Fast Gaussian",
    "延伸邊界": "Extend bounds",
    "分離": "Separable",
    "方向模糊": "Directional blur",
    "往一個方向拉開的動態模糊": "A motion blur pulled one way",
    "距離": "Distance",
    "旋轉模糊": "Spin blur",
    "繞著中心轉動的模糊，像轉動中的輪子或鏡頭在旋轉": "A blur turning around the center, like a spinning wheel or lens",
    "照 Blender 的「模糊」節點（Blur）：大小是像素（X、Y 可以不同），類型有平坦、帳篷、二次、三次、高斯、快速高斯、Catrom、Mitch，權重和 Blender 的一樣；預設分離（先橫向、再縱向），關掉分離就是圓形（橢圓）的核；延伸邊界讓畫面外算透明，不然邊緣的顏色會延伸出去。線性光：在線性光裡運算（Blender 合成器是線性的），關著就直接糊顏色的數值":
        "As Blender's Blur node: sizes in pixels (X and Y may differ); the types Flat, Tent, Quadratic, Cubic, "
        "Gaussian, Fast Gaussian, Catrom and Mitch weigh as Blender's do. Separable by default (across, then "
        "down); off, the kernel is a circle (ellipse). Extend bounds counts the outside as transparent, otherwise "
        "the edge colors are stretched out. Linear light: blur in linear light (Blender's compositor is linear); "
        "off, the color values are blurred as they are",
    "大小 X": "Size X",
    "大小 Y": "Size Y",
    "XY 相同": "Same X and Y",
    "線性光": "Linear light",
    "毛玻璃": "Frosted glass",
    "像隔著磨砂玻璃看：每一點都被打散到附近": "As through frosted glass: every point is scattered nearby",
    "散開距離": "Scatter distance",
    "柔化": "Soften",
    "發光": "Glow",
    "亮的地方向外暈開（高斯光暈，像 AE 的 Glow）": "Bright areas bleed outward (a Gaussian glow, like After Effects' Glow)",
    "混合方式": "Blend",
    "保留色相": "Keep hue",
    "濾色": "Screen",
    "相加": "Add",
    "變亮": "Lighten",
    "只顯示光": "Glow only",
    "移軸": "Tilt-shift",
    "只有一條帶子是清楚的，離它越遠越模糊，看起來像微縮模型":
        "Only one band stays sharp and the blur grows away from it, so the scene looks like a miniature",
    "清楚的位置": "Focus position",
    "清楚的寬度": "Focus width",
    "漸變距離": "Transition",
    "最大模糊": "Maximum blur",
    "遮罩模糊": "Mask blur",
    "用遮罩控制模糊量：數值是最大的模糊量，遮罩亮的地方模糊多（沒有自訂遮罩時用內建的漸層）；可選模糊類型、延伸邊界、分離（在線性光裡運算）":
        "A mask sets how much blurs: Value is the most, and bright parts of the mask blur more (without a mask of "
        "your own, a built-in gradient). Blur type, extended bounds and separable passes (in linear light)",
    "用自訂遮罩": "Use a custom mask",
    "自訂遮罩": "Custom mask",
    "銳利化": "Sharpen",
    "加強邊緣": "Strengthens edges",

    # -- 碎片 (pieces.glsl) ---------------------------------------------------------------------------------------------
    "碎片": "Pieces",
    "把畫面切成條狀、格子或碎玻璃，每一片照同一組設定動起來（位移、往外推、旋轉、縮放、透明度），一片接一片錯開；「進度」打關鍵幀 0 → 100 就動完。做轉場時把它套在 A 或 B 上":
        "Cuts the picture into strips, a grid or broken glass and moves every piece by the same settings (offset, push "
        "outward, turn, scale, opacity), one after another; keyframe Progress 0 → 100 and they are done. For a transition, "
        "put it on A or B",
    "切法": "Cut",
    "條狀": "Strips",
    "格子": "Grid",
    "碎玻璃": "Broken glass",
    "片數（每列）": "Pieces (per row)",
    "條的角度（度）": "Strip angle (°)",
    "碎玻璃的不規則": "Glass irregularity",
    "進度（%）": "Progress (%)",
    "順序": "Order",
    "一片接一片的順序": "Order of the pieces",
    "依序": "In turn",
    "錯開": "Spread",
    "順序打亂": "Shuffle the order",
    "從最後一片開始": "From the last piece",
    "每一片到最後": "Each piece at the end",
    "位移（像素）": "Offset (px)",
    "往外推（像素）": "Push outward (px)",
    "每片的隨機差異": "Variation between pieces",
    # -- generate and particles -------------------------------------------------------------------------------------------
    "正弦波線條": "Sine wave line",
    "一條正弦波的線條遮罩（水平或垂直）：波長、週期、時間、振幅、粗細、中心位置（在線性光裡運算）":
        "A line mask in a sine wave (horizontal or vertical): wavelength, period, time, amplitude, thickness and "
        "center (in linear light)",
    "方向": "Direction",
    "垂直": "Vertical",
    "週期": "Period",
    "振幅": "Amplitude",
    "粗細": "Thickness",
    "圖片碎裂": "Shatter",
    "畫面切成一格一格的碎片，從一點往外、一個方向掃過，或隨機地炸開飛走，帶重力、翻轉、縮小和淡出；也可以倒著播，碎片飛回來拼成畫面":
        "Cuts the picture into pieces that burst away - outward from a point, in a sweep, or at random - with "
        "gravity, spin, shrinking and fading. Played in reverse, the pieces fly back into the picture",
    "觸發位置": "Trigger",
    "運動": "Motion",
    "每列碎片數": "Pieces per row",
    "觸發方式": "Trigger by",
    "從點擴散": "From a point",
    "掃過": "Sweep",
    "隨機": "Random",
    "倒著播（拼回來）": "Reverse (reassemble)",
    "開始（秒）": "Start (s)",
    "擴散時間（秒）": "Spread time (s)",
    "隨機程度": "Randomness",
    "碎片壽命（秒）": "Piece lifetime (s)",
    "擴散中心": "Spread center",
    "掃過方向（度，0 往右）": "Sweep angle (0° = right)",
    "爆開速度（像素／秒）": "Burst speed (px/s)",
    "散亂": "Scatter",
    "重力（像素／秒²）": "Gravity (px/s²)",
    "空氣阻力": "Air drag",
    "風（像素／秒²）": "Wind (px/s²)",
    "飄動（像素）": "Flutter (px)",
    "旋轉速度": "Spin speed",
    "縮小": "Shrink",

    # -- color -------------------------------------------------------------------------------------------------------------------
    "分離色調": "Split tone",
    "暗部和亮部各自染上一個顏色，明暗不變（預設是電影感的青橙色調）":
        "Tints shadows and highlights each with a color, keeping the light and dark (a cinematic teal and orange "
        "by default)",
    "暗部顏色": "Shadow color",
    "亮部顏色": "Highlight color",
    "顏色反轉。照 Blender 的「反轉顏色」：係數是原圖和反相之間的混合，顏色和透明度可以各自決定要不要反相":
        "Inverts the colors, as Blender's Invert Color: the factor mixes between the picture and its inverse, and "
        "color and alpha are switched separately",
    "係數": "Factor",
    "反轉顏色": "Invert color",
    "反轉透明度": "Invert alpha",
    "單色填滿": "Solid fill",
    "不透明的部分整個換成一個顏色，形狀和透明度不變；可以反過來填透明的部分（在線性光裡運算）":
        "Replaces everything opaque with one color, keeping shape and opacity; or fills the transparent part "
        "instead (in linear light)",
    "懷舊": "Sepia",
    "泛黃的老照片色調": "The yellowed tone of an old photo",
    "程度": "Amount of effect",
    "曝光與高光陰影": "Exposure, highlights and shadows",
    "曝光（以檔為單位），另外單獨拉亮或壓暗亮部和暗部": "Exposure (in stops), and highlights and shadows raised or lowered on their own",
    "曝光": "Exposure",
    "高光": "Highlight level",
    "陰影": "Shadows",
    "熱成像": "Thermal",
    "熱感應攝影機的假色：暗的地方是冷色，亮的地方是熱色": "A thermal camera's false color: dark is cold, bright is hot",
    "色盤": "Palette",
    "鐵紅": "Ironbow",
    "彩虹": "Rainbow",
    "白熱": "White hot",
    "對比": "Contrast",
    "色彩聚焦": "Color pop",
    "只留下一種顏色，其他都變成黑白": "Keeps one color and turns the rest black and white",
    "保留的顏色": "Color to keep",
    "色相範圍": "Hue range",
    "柔和度": "Softness amount",
    "其他變灰": "Gray out the rest",
    "色溫與色調": "Temperature and tint",
    "色溫：偏暖（黃）或偏冷（藍）；色調：偏洋紅或偏綠": "Temperature: warmer (yellow) or cooler (blue). Tint: toward magenta or green",
    "色溫": "Temperature",
    "色調": "Tint",
    "色版倍率": "Channel multiply",
    "紅、綠、藍各自乘上一個百分比，透明度乘上一個倍率（在線性光裡運算）":
        "Multiplies red, green and blue each by a percentage, and alpha by a factor (in linear light)",
    "紅 %": "Red %",
    "綠 %": "Green %",
    "藍 %": "Blue %",
    "透明度倍率": "Alpha factor",
    "色階分離": "Posterize",
    "每個通道只留幾個色階。照 Blender 的「色階分離」：向下取整（floor(顏色 × 色階數) / 色階數），色階數最少 2、最多 1024，透明度不變":
        "Leaves each channel a few levels, as Blender's Posterize: rounded down (floor(color × steps) / steps), "
        "2 to 1024 steps, alpha unchanged",
    "色階數": "Steps",
    "調色": "Color adjust",
    "亮度、對比、飽和度、色相": "Brightness, contrast, saturation and hue",
    "色相": "Hue",
    "雙色調": "Duotone",
    "暗部換成一個顏色、亮部換成另一個顏色": "Shadows become one color, highlights another",
    "過渡曲線": "Transition curve",
    "黑白": "Black and white",
    "去掉顏色，只留明暗": "Removes the color, keeping light and dark",

    # -- transform -----------------------------------------------------------------------------------------------------------------
    "以錨點為中心縮放畫面；錨點 0 在中央，±0.5 在邊緣，1 就是整個畫面的寬／高":
        "Scales the picture around the anchor. Anchor 0 is the center, ±0.5 the edges; 1 is the whole width / height",
    "縮放": "Scale",
    "錨點": "Anchor",
    "以錨點為中心調整位置、縮放與旋轉；錨點 0 在中央，±0.5 在邊緣，1 就是整個畫面的寬／高":
        "Position, scale and rotation around the anchor. Anchor 0 is the center, ±0.5 the edges; 1 is the whole "
        "width / height",
    "位置（px）": "Position (px)",
    "旋轉 °": "Rotation °",
    "依畫布像素平移畫面，超出範圍的部分為透明": "Moves the picture by canvas pixels; what is uncovered is transparent",
    "位移（px）": "Offset (px)",

    # -- stylize ----------------------------------------------------------------------------------------------------------------------
    "CRT 螢幕": "CRT screen",
    "老式映像管螢幕：畫面鼓起來、四角變暗，有掃描線和紅綠藍的螢光網格":
        "An old tube screen: bulging picture, dark corners, scanlines and a red-green-blue phosphor grid",
    "彎曲": "Curvature",
    "掃描線": "Scanlines",
    "掃描線數": "Number of scanlines",
    "RGB 網格": "RGB grid",
    "暗角": "Vignette",
    "內陰影：從不透明部分的邊緣往內的一圈顏色，可以模糊、位移（在線性光裡運算）":
        "A band of color inward from the edge of what is opaque, with blur and offset (in linear light)",
    "RGB 色差": "RGB shift",
    "紅、藍通道往相反方向錯開": "Red and blue shift opposite ways",
    "不透明部分的外面加一圈顏色：外擴當描邊，加上模糊、位移就是陰影（在線性光裡運算）":
        "A band of color around what is opaque: spread it for a stroke, add blur and offset for a shadow (in linear "
        "light)",
    "外擴（負值內縮）": "Spread (negative shrinks)",
    "VHS 錄影帶": "VHS tape",
    "老錄影帶：顏色往旁邊暈開、每一行輕微抖動、偶爾一條干擾帶捲過，底部有磁頭切換的雜訊；雜訊用 Blender 的 3D 柏林雜訊，Z 軸取自種子加上畫格":
        "An old videotape: color bleeds sideways, lines jitter, a band of interference rolls by now and then, with "
        "head-switching noise at the bottom. The noise is Blender's 3D Perlin, its Z from the seed plus the frame",
    "色彩暈開": "Color bleed",
    "訊號干擾": "Signal interference",
    "雜訊": "Noise",
    "[舊版] Glitch Effect": "[Old] Glitch Effect",
    "每一行的紅、綠、藍各自隨機左右錯開（在線性光裡運算）":
        "Shifts red, green and blue of each row sideways at random (in linear light)",
    "基準偏移": "Base offset",
    "晃動幅度": "Shake amount",
    "分段": "Banded",
    "段數": "Bands",
    "像素化": "Pixelate",
    "把畫面變成馬賽克方塊": "Turns the picture into mosaic blocks",
    "方塊大小": "Block size",
    "半色調": "Halftone",
    "印刷網點：越暗的地方點越大": "Print dots: the darker, the bigger",
    "網點大小": "Dot size",
    "彩色網點": "Color dots",
    "紙的顏色": "Paper color",
    "夜視": "Night vision",
    "夜視鏡：放大亮度、整片變成綠色，帶雜訊，可以加上望遠鏡的圓框":
        "Night-vision goggles: amplified light, all green, with noise and an optional round scope frame",
    "望遠鏡框": "Scope frame",
    "老電視的橫向掃描線，可以讓它捲動、閃爍": "An old TV's horizontal scanlines, rolling and flickering if wanted",
    "間距": "Spacing",
    "捲動速度": "Roll speed",
    "閃爍": "Flicker",
    "故障": "Glitch",
    "橫向切片錯位加色差，隨時間跳動": "Horizontal slices knocked out of place with color fringes, jumping over time",
    "切片數": "Slices",
    "跳動速度": "Jump speed",
    "四周變暗": "Darkens around the edges",
    "油畫": "Oil paint",
    "照 Blender 的「Kuwahara」節點：細節抹平成一塊塊筆觸，邊緣仍然清楚。經典：像素四周四個方塊，取顏色最平均的那一塊的平均；各向異性：順著邊緣的方向取橢圓形，分八個扇形，顏色越平均的扇形占越多（均勻度是結構張量的模糊大小，銳利度是扇形之間的差距，偏心率是橢圓的細長程度）。Blender 的「高精度」只是換一種算法，這裡一律用精確的算法，所以沒有這個選項":
        "As Blender's Kuwahara node: detail is smoothed into brush strokes while edges stay sharp. Classic: of four "
        "squares around a pixel, the average of the most even one. Anisotropic: an ellipse along the edge in eight "
        "sectors, the more even a sector the more it counts (Uniformity blurs the structure tensor, Sharpness sets "
        "how much sectors differ, Eccentricity how long the ellipse is). Blender's High Precision only changes how "
        "it is computed; here it is always exact, so there is no such option",
    "經典": "Classic",
    "各向異性": "Anisotropic",
    "均勻度": "Uniformity",
    "銳利度": "Sharpness",
    "偏心率": "Eccentricity",
    "浮雕": "Emboss",
    "畫面像壓在金屬或石頭上的浮雕，邊緣一邊亮一邊暗": "As if pressed into metal or stone: edges light on one side, dark on the other",
    "光的方向": "Light direction",
    "厚度": "Depth",
    "保留顏色": "Keep color",
    "素描": "Sketch",
    "只留下輪廓線，像鉛筆畫": "Only the outlines, like a pencil drawing",
    "線條強度": "Line strength",
    "線條粗細": "Line thickness",
    "黑底亮線": "Light lines on black",
    "老電影": "Old film",
    "老舊的電影膠卷：泛黃、畫面跳動、亮度閃爍，有刮痕和灰塵": "A worn film reel: yellowed, jumping and flickering, with scratches and dust",
    "泛黃程度": "Yellowing",
    "刮痕": "Scratches",
    "灰塵": "Dust",
    "跳動": "Jitter amount",
    "記憶體花屏（分塊）": "Memory corruption (blocks)",
    "像顯示記憶體壞掉的花屏：畫面裂成一格一格大小固定的分塊（有橫向的趨勢），輪廓還看得出來，但每一塊各有各的下場——邊緣雜訊、只剩色彩、混沌雜點、隨機色彩、座標只剩 X 或 Y、座標走到一半就斷掉、或已經消失，每一種的比例都可以調":
        "Like broken video memory: the picture cracks into fixed-size blocks (tending sideways). Outlines can still "
        "be made out, but each block meets its own fate - noisy edges, color only, chaotic specks, random color, "
        "only the X or Y coordinate left, coordinates cut off halfway, or gone. Each kind's share is adjustable",
    "分塊種類（比例）": "Block kinds (shares)",
    "損壞程度": "Damage",
    "隨時間擴大": "Spread over time",
    "分塊高度（像素）": "Block height (px)",
    "分塊寬高比": "Block aspect ratio",
    "橫向連動": "Horizontal linking",
    "細分": "Subdivision",
    "分塊重數": "Block layers",
    "每秒變化（0：不動）": "Changes per second (0: still)",
    "消失的分塊": "Missing blocks",
    "黑色": "Black",
    "透明": "Transparent",
    "白色": "White",
    "邊緣雜訊（交界處輪廓特別重）": "Edge noise (heavy borders)",
    "只剩色彩": "Color only",
    "混沌：雜點": "Chaos: specks",
    "混沌：直條紋": "Chaos: vertical stripes",
    "混沌：抖動殘影": "Chaos: jittering ghost",
    "隨機色彩（輪廓還在）": "Random color (outlines stay)",
    "只剩 X（往下拉成直條）": "X only (pulled down into columns)",
    "只剩 Y（往右拉成橫條）": "Y only (pulled right into rows)",
    "X 走到一半斷掉": "X cut off halfway",
    "Y 走到一半斷掉": "Y cut off halfway",
    "X、Y 都走到一半斷掉": "X and Y cut off halfway",
    "消失": "Gone",
    "記憶體被拔出": "Memory pulled out",
    "像記憶體突然被拔掉：畫面當成一塊塊記憶體分頁，壞掉的分頁變成用底下畫面讀錯位址、錯行寬、重複一小段、顏色亂掉的花屏（也可以改成空值），旁邊的分頁讀到錯的位址、位元翻轉，越壞越多":
        "As if the memory were suddenly pulled out: the picture is treated as memory pages. Broken pages turn into "
        "garbage read from the picture below - wrong addresses, wrong row width, a short stretch repeated, scrambled "
        "colors (or blank) - and their neighbors read wrong addresses and flipped bits, more and more",
    "分頁大小（像素）": "Page size (px)",
    "讀錯位址": "Wrong addresses",
    "位元翻轉": "Bit flips",
    "癲狂程度": "Frenzy",
    "壞掉的分頁": "Broken pages",
    "花屏": "Garbage",
    "每秒變化（60：每幀都變）": "Changes per second (60: every frame)",
    "電影寬螢幕": "Letterbox",
    "上下（或左右）加黑邊，變成電影的畫面比例": "Adds bars above and below (or at the sides) for a cinema aspect ratio",
    "畫面比例（寬 ÷ 高）": "Aspect ratio (width ÷ height)",
    "邊的顏色": "Bar color",
    "顆粒": "Grain",
    "底片雜訊，每一格都不一樣": "Film noise, different on every frame",
    "顆粒大小": "Grain size",
    "點陣化": "Dot matrix",
    "把畫面變成一格一顆圓點的點陣（像 LED 看板）：每顆點取那一格的顏色":
        "Turns the picture into a grid of round dots (like an LED board), each taking the color of its cell",
    "點的間距": "Dot spacing",
    "點的大小": "Size of the dots",
    "亮度影響大小": "Brightness affects size",
    "邊緣柔化": "Edge softening",
    "底色": "Background color",
    "filter|AI 降噪": "AI Denoise",
    "fxname|AI 降噪": "AI Denoise",
    "filter|前後各幾格": "Frames before and after",
    "filter|影片的雜訊每一格都不一樣，把前後幾格疊起來平均就能抹掉：每個像素只拿和這一格顏色像的格來平均，所以在動的東西不會拖出殘影（動得越快越少被平均）。前後格數越多越乾淨、也越慢（每一格要多畫那麼多次）。強度是多不像還算同一個顏色": "A video's noise is different in every frame, so averaging the frames around it takes it away: each pixel is averaged only with the frames whose colour there is like this one's, so moving things leave no trail (the faster they move, the less they are averaged). More frames before and after is cleaner and slower (the clip is drawn that many more times each frame). Strength is how different a colour may be and still count as the same",
    "filter|快": "Fast",
    "filter|把畫面裡的雜訊點抹掉、留住邊緣（單張畫面）。雙邊：快，近的、顏色像的才平均；非局部均值：比較整塊小區域像不像（NLM），細節留得比較多，比較慢。強度是多不像還算同一種顏色（越大抹得越多），範圍是往外找幾個像素。影片的雜訊每一格都不一樣，搭配「時間降噪」效果更乾淨": "Wipes the noise out of the picture and keeps the edges (one frame). Bilateral: fast, averages only what is near and alike in colour; Non-local means: compares whole small patches (NLM), keeps more detail, slower. Strength is how different a colour may be and still count as the same (more smooths more); Radius is how many pixels around are looked at. A video's noise is different in every frame: with Temporal Denoise it comes out cleaner",
    "filter|時間降噪": "Temporal Denoise",
    "fxname|時間降噪": "Temporal Denoise",
    "filter|用 Blender「降噪」節點用的同一個 AI（Intel Open Image Denoise）把雜訊抹掉，細節和邊緣留得最多，但很慢（1080p 一格大約一秒，在處理器上算）：算過的畫面會記住，停著或回到同一格不會再算。品質：快、平衡、高。關掉「預覽時也算」就只在匯出時降噪，剪輯時不會卡": "Takes the noise out with the same AI Blender's Denoise node uses (Intel Open Image Denoise): keeps the most detail and edges, but is slow (about a second a frame at 1080p, on the processor). Pictures worked out are remembered: a stopped playhead or a frame seen again is not worked out again. Quality: Fast, Balanced, High. Turn Also in preview off and it only denoises when exporting, so editing does not stall",
    "filter|範圍（像素）": "Radius (px)",
    "filter|雙邊": "Bilateral",
    "filter|非局部均值": "Non-local means",
    "filter|預覽時也算": "Also in preview",
    # 殘影 / 軌跡 (ghosts.py)
    "filter|殘影": "Echo",
    "fxname|殘影": "Echo",
    "filter|軌跡": "Trail",
    "fxname|軌跡": "Trail",
    "filter|片段在之前幾格的樣子一個一個留在後面，越早的越淡（像 After Effects 的 Echo）：位置、關鍵幀、文字和形狀的動畫、影片的畫面都會留下殘影。間隔是負的就變成之後的樣子跑在前面": "Leaves the clip as it was a few frames ago behind it, one copy after another, the older the fainter (like After Effects' Echo): its place, keyframes, text and shape animation and a video's frames all leave echoes. A negative interval shows how it will be, running ahead",
    "filter|在動的東西拖出一條連續的尾巴，越後面越淡：片段在過去這段時間裡密密地畫很多次。取樣越多尾巴越平滑、也越慢；尾端大小小於 1 尾巴會越來越細": "Whatever moves drags a continuous tail behind it, fading toward its end: the clip drawn many times over the time just past. More samples make a smoother tail, and a slower one; an end size under 1 makes the tail taper",
    "filter|數量": "Copies",
    "filter|間隔（格）": "Interval (frames)",
    "filter|第一個的不透明度": "First copy opacity",
    "filter|疊加方式": "Combine",
    "filter|在後面": "Behind",
    "filter|在前面": "In front",
    "filter|染色": "Tint",
    "顯示原本的": "Show the clip itself",
    "filter|長度（秒）": "Length (s)",
    "filter|開頭的不透明度": "Opacity at the start",
    "filter|尾端大小": "End size",
}
