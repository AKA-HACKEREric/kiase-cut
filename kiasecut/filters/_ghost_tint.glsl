// @filter 殘影染色
// @description （程式內部用：殘影和軌跡把舊的那幾個染成一個顏色）
// @param tint color #ffffff "顏色"
// @param amount float 0 0 1 "染色"
// @pixelwise

// KiaseCut's own: the picture (premultiplied) turned toward one colour by amount, its alpha kept (ghosts.py).
// SPDX-License-Identifier: GPL-3.0-or-later
vec4 effect(vec2 uv) {
    vec4 c = src(uv);
    return vec4(mix(c.rgb, tint.rgb * c.a, amount), c.a);
}
