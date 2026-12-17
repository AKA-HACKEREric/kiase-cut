// @filter 座標轉換
// @category 向量
// @description 節點用：在直角座標和極座標之間轉換，或在角度和方向之間轉換。角度都是度，X 軸方向是 0、逆時針為正（Y 向上）。直角→極座標：(X, Y) 變成 (角度, 半徑)；極座標→直角：(角度, 半徑) 變成 (X, Y)；角度→方向：X 當角度，變成長度 1 的 (X, Y)；方向→角度：(X, Y) 變成角度。向量輸出是整組，另外兩個輸出是它的第一、第二個數字
// @source "向量" vec_in
// @output vector "向量"
// @output first "X／角度"
// @output second "Y／半徑"
// @param way menu 直角→極座標 "直角→極座標|極座標→直角|角度→方向|方向→角度" "轉換"
// @param vec_in vec3 0,0,0 -1000000 1000000 "向量"
// @label first way == 直角→極座標|方向→角度 "角度"
// @label first way == 極座標→直角|角度→方向 "X"
// @label second way == 直角→極座標 "半徑"
// @label second way == 極座標→直角|角度→方向 "Y"
// @label src way == 極座標→直角 "極座標"
// @label src way == 角度→方向 "角度"
// @label src way == 方向→角度 "方向"
// @show second way != 方向→角度
// @socket in - vector
// @socket out vector vector
// @socket out first float
// @socket out second float

// KiaseCut's own. values.py has the same on the CPU (coords): keep the two alike.
// SPDX-License-Identifier: GPL-3.0-or-later

float angle_of(vec2 p) { return (p.x == 0.0 && p.y == 0.0) ? 0.0 : degrees(atan(p.y, p.x)); }

vec4 effect(vec2 uv) {
    vec4 p = unpremultiply(src(uv));
    vec3 v = p.a > 0.0 ? p.rgb : vec_in;
    vec3 r;
    if (way == 0) r = vec3(angle_of(v.xy), length(v.xy), v.z);
    else if (way == 1) r = vec3(cos(radians(v.x)) * v.y, sin(radians(v.x)) * v.y, v.z);
    else if (way == 2) r = vec3(cos(radians(v.x)), sin(radians(v.x)), 0.0);
    else r = vec3(angle_of(v.xy), 0.0, 0.0);
    if (output_index == 1) return vec4(vec3(r.x), 1.0);
    if (output_index == 2) return vec4(vec3(r.y), 1.0);
    return vec4(r, 1.0);
}
