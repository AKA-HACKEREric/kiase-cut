// @filter 小波雜訊
// @category 紋理
// @description 節點用：每一層只有一種大小的細節的雜訊，所以疊很多層也不會糊成一片灰、縮小看也不會閃。方法「小波」：Cook 和 DeRose 的小波雜訊（一張預先算好、會重複的圖塊，去掉了比它粗的部分）。「稀疏卷積」：每格撒幾個正負的小圓點再柔化（Lewis 的稀疏卷積雜訊），「密度」是每格幾個。每層細兩倍，「增益」是下一層多強。向量沒接線就用影像座標（長邊 -1 到 1，Y 向上）。輸出「係數」（灰階）和「顏色」（三個各自獨立的雜訊）
// @source "向量"
// @input in_scale "比例" tex_scale
// @output fac "係數"
// @output color "顏色"
// @param method menu 小波 "小波|稀疏卷積" "方法"
// @param tex_scale float 5 -1000000 1000000 "比例"
// @param seed int 0 0 1000000 "Seed"
// @param offset vec2 0,0 -1000000 1000000 "偏移"
// @param detail float 3 0 11 "層數"
// @param gain float 0.6 0 1 "增益"
// @param density float 3 1 16 "密度"
// @show density method == 稀疏卷積
// @bake method
// @data wavelet
// @socket in - vector
// @socket out fac float
// @socket out color color

// SPDX-FileCopyrightText: KiaseCut
// SPDX-License-Identifier: GPL-3.0-or-later

vec3 uniform_coords(vec2 uv) {          // (as the other texture nodes' unlinked Vector)
    vec2 R = resolution, p = vec2(uv.x, 1.0 - uv.y) * R, q = floor(p) + 0.5;
    if (all(lessThan(abs(p - q), vec2(0.002)))) p = q;
    return vec3((p - R / 2.0) / max(R.x, R.y) * 2.0, 0.0);
}
vec3 vector_in(vec2 uv) { return has_src() ? unpremultiply(src(uv)).rgb : uniform_coords(uv); }
float num(bool linked, vec4 c, float field) { return linked ? dot(c.rgb, vec3(0.2126, 0.7152, 0.0722)) * (c.a > 0.0 ? 1.0 : 0.0) : field; }

// four numbers 0 - 1 of a lattice point (pcg4d)
vec4 hash4(ivec4 c) {
    uvec4 v = uvec4(c) * 1664525u + 1013904223u;
    v.x += v.y * v.w; v.y += v.z * v.x; v.z += v.x * v.y; v.w += v.y * v.z;
    v ^= v >> 16u;
    v.x += v.y * v.w; v.y += v.z * v.x; v.z += v.x * v.y; v.w += v.y * v.z;
    return vec4(v >> 8u) / 16777216.0;
}

const int TILE = 128;                   // noisedata.WAVELET_SIZE

// the wavelet tile at p (texels) read with a quadratic B-spline, channel ch; about -1 to 1
float wavelet(vec2 p, int ch) {
    vec2 mid = ceil(p - 0.5), t = mid - (p - 0.5);
    vec2 w0 = t * t * 0.5, w2 = (1.0 - t) * (1.0 - t) * 0.5, w1 = 1.0 - w0 - w2;
    ivec2 m = ivec2(mid);
    float sum = 0.0;
    for (int y = -1; y <= 1; y++) {
        float wy = y < 0 ? w0.y : y == 0 ? w1.y : w2.y;
        for (int x = -1; x <= 1; x++) {
            float wx = x < 0 ? w0.x : x == 0 ? w1.x : w2.x;
            ivec2 c = ((m + ivec2(x, y)) % TILE + TILE) % TILE;
            sum += wx * wy * texelFetch(data_wavelet_, c, 0)[ch];
        }
    }
    return sum * 0.8;
}

// sparse convolution: 密度 points a cell, each +1 or -1, spread by a raised cosine one cell wide; about -1 to 1
float sparse(vec2 p, int s) {
    ivec2 i = ivec2(floor(p));
    float sum = 0.0;
    float many = min(density, 16.0);                  // (never past the parameter's 16: a linked number can be infinite)
    int n = int(ceil(many));
    for (int y = -1; y <= 1; y++)
        for (int x = -1; x <= 1; x++) {
            ivec2 c = i + ivec2(x, y);
            for (int k = 0; k < n; k++) {
                vec4 h = hash4(ivec4(c, s, k));
                float r = length(p - vec2(c) - h.xy);
                if (r < 1.0) {
                    float w = k < n - 1 ? 1.0 : clamp(many - float(n - 1), 0.0, 1.0);
                    sum += w * (h.z < 0.5 ? -1.0 : 1.0) * (0.5 + 0.5 * cos(3.14159265359 * r));
                }
            }
        }
    return sum / sqrt(many) * 0.5;
}

float noise(vec2 p, int s, int ch) {
    float sum = 0.0, total = 0.0, amp = 1.0, freq = 1.0;
    int last = int(ceil(clamp(detail, 0.0, 11.0)));
    vec2 shift = hash4(ivec4(s, ch, 77, 0)).xy * float(TILE);           // (another seed: another part of the tile)
    for (int o = 0; o <= last; o++) {
        float w = amp * (o == 0 ? 1.0 : clamp(detail - float(o - 1), 0.0, 1.0));
        float n = method == 0 ? wavelet(p * freq + shift + float(o) * 37.0, ch) : sparse(p * freq, s * 64 + ch * 16 + o);
        sum += w * n;
        total += w * w;
        amp *= gain;
        freq *= 2.0;
    }
    return sum / sqrt(max(total, 1e-6));              // (the bands do not overlap: they add up like independent numbers)
}

vec4 effect(vec2 uv) {
    float sc = num(has_input_in_scale(), input_in_scale(uv), tex_scale);
    vec2 p = vector_in(uv).xy * sc + offset;
    if (method == 0) p *= 2.0;                        // (the tile's noise is two texels to a wave: about a cell of the others)
    if (output_index == 0) return vec4(vec3(0.5 + 0.5 * noise(p, seed, 0)), 1.0);
    return vec4(0.5 + 0.5 * vec3(noise(p, seed, 1), noise(p, seed, 2), noise(p, seed, 3)), 1.0);
}
