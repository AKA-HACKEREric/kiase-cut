// @filter 曲線上取點
// @category 向量
// @description 節點用：在兩點之間的直線、二次貝茲曲線、三次貝茲曲線或圓弧上，取「位置」（0 是起點、1 是終點，可以超過）那一點。直線：A 到 B；二次貝茲：A 起點、B 控制點、C 終點；三次貝茲：A 起點、B 和 C 控制點、D 終點；圓弧：A 是圓心，半徑和起始、結束角度（度，X 軸方向是 0、逆時針為正）在欄位裡。位置接圖的話每個像素各取各的
// @source "位置" where
// @input a "A" point_a
// @input b "B" point_b
// @input c "C" point_c
// @input d "D" point_d
// @param kind menu 兩點直線 "兩點直線|二次貝茲|三次貝茲|圓弧" "種類"
// @param where float 0.5 -1000 1000 "位置"
// @param point_a vec3 0,0,0 -1000000 1000000 "A"
// @param point_b vec3 1,0,0 -1000000 1000000 "B"
// @param point_c vec3 1,1,0 -1000000 1000000 "C"
// @param point_d vec3 0,1,0 -1000000 1000000 "D"
// @param radius float 1 0 1000000 "半徑"
// @param angle_from float 0 -1000000 1000000 "起始角度 °"
// @param angle_to float 90 -1000000 1000000 "結束角度 °"
// @show b kind != 圓弧
// @show point_b kind != 圓弧
// @show c kind == 二次貝茲|三次貝茲
// @show point_c kind == 二次貝茲|三次貝茲
// @show d kind == 三次貝茲
// @show point_d kind == 三次貝茲
// @show radius kind == 圓弧
// @show angle_from kind == 圓弧
// @show angle_to kind == 圓弧
// @socket in - float
// @socket in a vector
// @socket in b vector
// @socket in c vector
// @socket in d vector
// @socket out - vector

// KiaseCut's own. values.py has the same on the CPU (curve_point): keep the two alike.
// SPDX-License-Identifier: GPL-3.0-or-later

float bright(vec4 c) { return dot(c.rgb, vec3(0.2126, 0.7152, 0.0722)); }

vec3 given(vec4 picture, vec3 own) {
    vec4 p = unpremultiply(picture);
    return p.a > 0.0 ? p.rgb : own;
}

vec4 effect(vec2 uv) {
    float t = has_src() ? bright(src(uv)) : where;
    vec3 a = given(input_a(uv), point_a), b = given(input_b(uv), point_b), c = given(input_c(uv), point_c), d = given(input_d(uv), point_d);
    float u = 1.0 - t;
    vec3 r;
    if (kind == 0) r = a * u + b * t;
    else if (kind == 1) r = a * (u * u) + b * (2.0 * u * t) + c * (t * t);
    else if (kind == 2) r = a * (u * u * u) + b * (3.0 * u * u * t) + c * (3.0 * u * t * t) + d * (t * t * t);
    else {
        float ang = radians(angle_from + (angle_to - angle_from) * t);
        r = a + vec3(cos(ang), sin(ang), 0.0) * radius;
    }
    return vec4(r, 1.0);
}
