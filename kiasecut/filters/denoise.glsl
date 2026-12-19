// @filter 降噪
// @category 模糊
// @description 把畫面裡的雜訊點抹掉、留住邊緣（單張畫面）。雙邊：快，近的、顏色像的才平均；非局部均值：比較整塊小區域像不像（NLM），細節留得比較多，比較慢。強度是多不像還算同一種顏色（越大抹得越多），範圍是往外找幾個像素。影片的雜訊每一格都不一樣，搭配「時間降噪」效果更乾淨
// @param method menu 非局部均值 "雙邊|非局部均值" "方法"
// @param strength float 0.08 0.005 0.5 "強度"
// @param radius int 3 1 8 "範圍（像素）"
// @param amount float 1 0 1 "混合"
// @px radius

// KiaseCut's own (bilateral filter; non-local means, Buades et al. 2005, with 3x3 patches).
// SPDX-License-Identifier: GPL-3.0-or-later

vec3 px(vec2 uv) { return unpremultiply(src(uv)).rgb; }

vec4 effect(vec2 uv) {
    vec4 c0 = src(uv);
    vec3 me = unpremultiply(c0).rgb;
    vec2 d = 1.0 / src_px;
    int r = int(clamp(float(radius), 1.0, 8.0));
    float h2 = max(strength * strength, 1e-6);
    vec3 acc = vec3(0.0);
    float wsum = 0.0;
    if (method == 0) {                                            // 雙邊: near in place and in colour
        float ss = 2.0 * pow(max(float(r) * 0.5, 0.5), 2.0);
        for (int y = -8; y <= 8; y++) {
            if (abs(y) > r) continue;
            for (int x = -8; x <= 8; x++) {
                if (abs(x) > r) continue;
                vec3 c = px(uv + vec2(x, y) * d);
                vec3 e = c - me;
                float w = exp(-float(x * x + y * y) / ss - dot(e, e) / (2.0 * h2));
                acc += c * w;
                wsum += w;
            }
        }
    } else {                                                      // 非局部均值: how alike the 3x3 patch round each place is
        for (int y = -8; y <= 8; y++) {
            if (abs(y) > r) continue;
            for (int x = -8; x <= 8; x++) {
                if (abs(x) > r) continue;
                vec2 o = vec2(x, y) * d;
                float dist = 0.0;
                for (int j = -1; j <= 1; j++) {
                    for (int i = -1; i <= 1; i++) {
                        vec2 k = vec2(i, j) * d;
                        vec3 e = px(uv + o + k) - px(uv + k);
                        dist += dot(e, e);
                    }
                }
                float w = exp(-max(dist / 9.0, 0.0) / h2);
                acc += px(uv + o) * w;
                wsum += w;
            }
        }
    }
    vec3 outc = acc / max(wsum, 1e-6);
    return premultiply(vec4(mix(me, outc, amount), c0.a));
}
