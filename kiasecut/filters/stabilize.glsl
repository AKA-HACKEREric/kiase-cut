// @filter 防手震
// @category 變形
// @description 讓晃動的影片變穩：在時間線上的影片片段按右鍵「防手震」會分析整段畫面（或用這個片段的追蹤點），之後這裡的設定都可以隨時改，不用重新分析。平滑：保留鏡頭本來的移動，只去掉抖動，秒數越大越穩；鎖定：像架在腳架上，停在第一格的位置。邊緣自動放大剛好蓋住露出來的空白，也可以選不放大（留空白）。片段自己的位置、縮放、旋轉不會被改，關掉這個效果就回到原本的樣子
// @param basis menu 自動分析 "自動分析|追蹤點" "依據"
// @param mode menu 平滑 "平滑|鎖定" "方式"
// @param smoothing float 1 0 20 "平滑（秒）"
// @param fix_pos bool true "修正位置"
// @param fix_rot bool true "修正旋轉"
// @param fix_scale bool true "修正縮放"
// @param edge menu 自動放大 "自動放大|不放大（留空白）" "邊緣"
// @param more_zoom float 1 1 2 "再放大"
// @param sx float 0 -100 100 "sx"
// @param sy float 0 -100 100 "sy"
// @param ang float 0 -36000 36000 "ang"
// @param sk float 1 0.01 100 "sk"
// @param zm float 1 0.01 100 "zm"
// @show smoothing mode == 平滑
// @show more_zoom edge == 自動放大
// @show sx sx == -999999
// @show sy sy == -999999
// @show ang ang == -999999
// @show sk sk == -999999
// @show zm zm == -999999

// KiaseCut's own. stabilize.py works out sx, sy (how far the frame is moved back, fractions of its width, y down), ang (degrees,
// clockwise), sk (its zoom back) for every frame, and zm (the zoom that hides the edge), from the analysis and the settings above.
// SPDX-License-Identifier: GPL-3.0-or-later

vec4 effect(vec2 uv) {
    vec2 q = (uv - 0.5) * resolution / resolution.x;       // (from the middle, fractions of the width)
    vec2 x = q / max(zm, 1e-4) - vec2(sx, sy);
    float a = radians(-ang);
    vec2 p = vec2(cos(a) * x.x - sin(a) * x.y, sin(a) * x.x + cos(a) * x.y) / max(sk, 1e-4);
    vec2 at = p * resolution.x / resolution + 0.5;
    if (any(lessThan(at, vec2(0.0))) || any(greaterThan(at, vec2(1.0))))
        return vec4(0.0);
    return src(at);
}
