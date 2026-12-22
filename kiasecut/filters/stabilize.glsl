// @filter 防手震
// @category 變形
// @description 讓晃動的影片變穩：在時間線上的影片片段按右鍵「防手震」會分析整段畫面（或用這個片段的追蹤點），之後這裡的設定都可以隨時改，不用重新分析。平滑：保留鏡頭本來的移動，只去掉抖動，秒數越大越穩；鎖定：像架在腳架上，停在第一格的位置。邊緣自動放大剛好蓋住露出來的空白（固定放大一個倍數，或是依晃動的大小慢慢放大縮小），也可以選不放大（留空白）。手機拍的快速晃動會讓畫面像果凍一樣歪，把果凍效應修正調高可以拉直。片段自己的位置、縮放、旋轉不會被改，關掉這個效果就回到原本的樣子
// @param basis menu 自動分析 "自動分析|追蹤點" "依據"
// @param mode menu 平滑 "平滑|鎖定" "方式"
// @param smoothing float 1 0 20 "平滑（秒）"
// @param fix_pos bool true "修正位置"
// @param fix_rot bool true "修正旋轉"
// @param fix_scale bool true "修正縮放"
// @param rolling float 0 0 1.5 "果凍效應修正"
// @param edge menu 自動放大 "自動放大|動態放大|不放大（留空白）" "邊緣"
// @param more_zoom float 1 1 2 "再放大"
// @param sx float 0 -100 100 "sx"
// @param sy float 0 -100 100 "sy"
// @param ang float 0 -36000 36000 "ang"
// @param sk float 1 0.01 100 "sk"
// @param zm float 1 0.01 100 "zm"
// @param vx float 0 -100 100 "vx"
// @param vy float 0 -100 100 "vy"
// @show smoothing mode == 平滑
// @show more_zoom edge == 自動放大|動態放大
// @show sx sx == -999999
// @show sy sy == -999999
// @show ang ang == -999999
// @show sk sk == -999999
// @show zm zm == -999999
// @show vx vx == -999999
// @show vy vy == -999999

// KiaseCut's own. stabilize.py works out sx, sy (how far the frame is moved back, fractions of its width, y down), ang (degrees,
// clockwise), sk (its zoom back) for every frame, and zm (the zoom that hides the edge), vx, vy (how fast the picture moved a frame, times 果凍效應修正: a camera reads its rows one after
// another, so a row lower in the frame was taken later and the picture there has moved on by that much), from the analysis and the settings above.
// SPDX-License-Identifier: GPL-3.0-or-later

vec4 effect(vec2 uv) {
    vec2 R = obj_px();                                 // (the video's own frame: where the clip puts it)
    vec2 q = (obj_uv(uv) - 0.5) * R / R.x;             // (from the middle, fractions of the width)
    vec2 x = q / max(zm, 1e-4) - vec2(sx, sy);
    float a = radians(-ang);
    vec2 p = vec2(cos(a) * x.x - sin(a) * x.y, sin(a) * x.x + cos(a) * x.y) / max(sk, 1e-4);
    p += vec2(vx, vy) * (p.y * R.x / R.y);   // (a row's place when it was read, put back to the frame's middle row's time)
    vec2 at = p * R.x / R + 0.5;
    if (any(lessThan(at, vec2(0.0))) || any(greaterThan(at, vec2(1.0))))
        return vec4(0.0);
    return src(frame_uv(at));
}
