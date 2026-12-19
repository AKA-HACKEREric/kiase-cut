// @filter LUT
// @category 色彩
// @description 套用一個 .cube 色彩查找表（LUT）：相機廠商給的 Log 轉換、調色軟體匯出的風格。3D 和 1D 的 .cube 都可以。強度 0 是原本的顏色，1 是 LUT 的顏色
// @param file lut "" "LUT 檔"
// @param amount float 1 0 1 "強度"

// KiaseCut's own: lut.py reads the file, fx.py makes it a 3D texture (file_apply: trilinear, as Resolve's default).
// SPDX-License-Identifier: GPL-3.0-or-later

vec4 effect(vec2 uv) {
    vec4 c = unpremultiply(src(uv));
    vec3 o = file_apply(c.rgb);
    return premultiply(vec4(mix(c.rgb, o, amount), c.a));
}
