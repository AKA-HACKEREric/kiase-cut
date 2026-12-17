// @filter 時間降噪合併
// @description （程式內部用：時間降噪把前後格合併）
// @input f1 "1"
// @input f2 "2"
// @input f3 "3"
// @input f4 "4"
// @input f5 "5"
// @input f6 "6"
// @param strength float 0.06 0.001 1 "強度"

// KiaseCut's own: the frame drawn now (src) and the ones round it (f1...): each pixel averaged with those like it in colour.
// render.temporal_merge does the same on the CPU.
// SPDX-License-Identifier: GPL-3.0-or-later

float h2_;
vec4 acc_;
float wsum_;
vec4 me_;

void take(bool on, vec4 c) {             // (compared premultiplied, alpha too: a frame not there yet - clear - is not taken)
    if (!on) return;
    vec4 e = c - me_;
    float w = exp(-(dot(e.rgb, e.rgb) / 3.0 + 4.0 * e.a * e.a) / (2.0 * h2_));     // (the mean of the colours; alpha counts more)
    acc_ += c * w;
    wsum_ += w;
}

vec4 effect(vec2 uv) {
    vec4 c0 = src(uv);
    me_ = c0;
    h2_ = max(strength * strength, 1e-6);
    acc_ = c0;
    wsum_ = 1.0;
    take(has_input_f1(), input_f1(uv));
    take(has_input_f2(), input_f2(uv));
    take(has_input_f3(), input_f3(uv));
    take(has_input_f4(), input_f4(uv));
    take(has_input_f5(), input_f5(uv));
    take(has_input_f6(), input_f6(uv));
    return acc_ / wsum_;
}
