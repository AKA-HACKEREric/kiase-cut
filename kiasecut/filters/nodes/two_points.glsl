// @filter 兩點關係
// @category 向量
// @description 節點用：A、B 兩個點（向量的 X、Y、Z；沒接線就用欄位裡的）之間的距離、從 A 看向 B 的角度（度，在 XY 平面上，X 軸方向是 0、逆時針為正，Y 向上），以及從 A 指向 B 的方向（長度 1 的向量；兩點重疊時是 0）。角度可以直接接到旋轉的角度，讓東西朝向另一個點
// @source "A" vector_a
// @input b "B" vector_b
// @output distance "距離"
// @output angle "角度 °"
// @output direction "方向"
// @param vector_a vec3 0,0,0 -1000000 1000000 "A"
// @param vector_b vec3 1,0,0 -1000000 1000000 "B"
// @socket in - vector
// @socket in b vector
// @socket out distance float
// @socket out angle float
// @socket out direction vector

// KiaseCut's own. values.py has the same on the CPU (two_points): keep the two alike.
// SPDX-License-Identifier: GPL-3.0-or-later

vec4 effect(vec2 uv) {
    vec4 pa = unpremultiply(src(uv)), pb = unpremultiply(input_b(uv));
    vec3 a = pa.a > 0.0 ? pa.rgb : vector_a;
    vec3 b = pb.a > 0.0 ? pb.rgb : vector_b;
    vec3 d = b - a;
    float l = length(d);
    if (output_index == 0) return vec4(vec3(l), 1.0);
    if (output_index == 1) return vec4(vec3((d.x == 0.0 && d.y == 0.0) ? 0.0 : degrees(atan(d.y, d.x))), 1.0);
    return vec4(l > 0.0 ? d / l : vec3(0.0), 1.0);
}
