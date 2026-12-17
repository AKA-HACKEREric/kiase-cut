// @filter 線性光轉換
// @description （程式內部用：節點效果的「線性光」：進來的畫面轉成線性光，算完再轉回來）
// @param back bool false "轉回"
// @precision float

// KiaseCut's own: the sRGB curve (IEC 61966-2-1) both ways, on premultiplied pictures; past 0 - 1 it goes on (mirrored below 0).
// SPDX-License-Identifier: GPL-3.0-or-later

float lin1(float c) { float a = abs(c); return sign(c) * (a <= 0.04045 ? a / 12.92 : pow((a + 0.055) / 1.055, 2.4)); }
float enc1(float c) { float a = abs(c); return sign(c) * (a <= 0.0031308 ? a * 12.92 : 1.055 * pow(a, 1.0 / 2.4) - 0.055); }

vec4 effect(vec2 uv) {
    vec4 c = src(uv);
    if (c.a <= 0.0) return c;
    vec3 rgb = c.rgb / c.a;
    rgb = back ? vec3(enc1(rgb.r), enc1(rgb.g), enc1(rgb.b)) : vec3(lin1(rgb.r), lin1(rgb.g), lin1(rgb.b));
    return vec4(rgb * c.a, c.a);
}
