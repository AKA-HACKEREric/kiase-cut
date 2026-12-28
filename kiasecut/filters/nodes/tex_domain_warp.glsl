// @filter 域扭曲雜訊
// @category 紋理
// @description 節點用：域扭曲（domain warp）：先算一層分形雜訊，拿它去推座標，再在推過的座標上算雜訊；推兩次就是 f(p + k·g(p + k·h(p)))，做出雲霧、大理石、煙那種捲來捲去的紋路。「扭曲次數」0 就是普通的分形雜訊。「演化」讓紋路慢慢變形（接時間就會動）。向量沒接線就用影像座標（長邊 -1 到 1，Y 向上）。輸出「係數」（灰階）、「顏色」（照扭曲的方向和大小上色）和「扭曲」（座標被推了多少，向量）
// @source "向量"
// @input in_scale "比例" tex_scale
// @input in_warp "扭曲強度" warp
// @input in_evolution "演化" evolution
// @output fac "係數"
// @output color "顏色"
// @output warped "扭曲"
// @param tex_scale float 2 -1000000 1000000 "比例"
// @param seed int 0 0 1000000 "Seed"
// @param offset vec2 0,0 -1000000 1000000 "偏移"
// @param passes int 2 0 3 "扭曲次數"
// @param warp float 1 -1000 1000 "扭曲強度"
// @param detail float 4 0 11 "層數"
// @param lacunarity float 2 -1000 1000 "間隙度"
// @param gain float 0.5 0 1 "增益"
// @param evolution float 0 -1000000 1000000 "演化"
// @bake passes
// @socket in - vector
// @socket out fac float
// @socket out color color
// @socket out warped vector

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
float corner3(vec3 d, ivec3 c, int s) {
    float t = max(0.6 - dot(d, d), 0.0);
    vec3 g = normalize(hash4(ivec4(c, s)).xyz * 2.0 - 1.0 + 1e-4);
    t *= t;
    return t * t * dot(g, d);
}
// 3D simplex noise, about -1 to 1
float simplex3(vec3 p, int s) {
    vec3 i = floor(p + dot(p, vec3(1.0 / 3.0)));
    vec3 x0 = p - i + dot(i, vec3(1.0 / 6.0));
    vec3 g = step(x0.yzx, x0.xyz), l = 1.0 - g;
    vec3 i1 = min(g, l.zxy), i2 = max(g, l.zxy);
    ivec3 c = ivec3(i);
    return 32.0 * (corner3(x0, c, s) + corner3(x0 - i1 + 1.0 / 6.0, c + ivec3(i1), s)
                 + corner3(x0 - i2 + 1.0 / 3.0, c + ivec3(i2), s) + corner3(x0 - 0.5, c + ivec3(1), s));
}
// the layers added up, about -1 to 1; a fraction of 層數 fades its last layer in
float fbm(vec2 p, float z, int s, float layers) {
    float sum = 0.0, total = 0.0, amp = 1.0, freq = 1.0;
    int last = int(ceil(clamp(layers, 0.0, 11.0)));
    for (int o = 0; o <= last; o++) {
        float w = amp * (o == 0 ? 1.0 : clamp(layers - float(o - 1), 0.0, 1.0));
        sum += w * simplex3(vec3(p * freq, z), s * 64 + o);
        total += w;
        amp *= gain;
        freq *= lacunarity;
    }
    return sum / max(total, 1e-6);
}

vec4 effect(vec2 uv) {
    float sc = num(has_input_in_scale(), input_in_scale(uv), tex_scale);
    float k = num(has_input_in_warp(), input_in_warp(uv), warp);
    float z = num(has_input_in_evolution(), input_in_evolution(uv), evolution);
    vec2 p = vector_in(uv).xy * sc + offset;
    vec2 w = vec2(0.0), first = vec2(0.0);
    for (int i = 0; i < min(passes, 3); i++) {
        vec2 q = p + k * w;
        float lay = min(detail, 2.0);       // (the push is smoother than the picture: fine detail in it would only tear the picture up)
        w = vec2(fbm(q + vec2(1.7, 9.2) * float(i + 1), z, seed + 101 + i * 2, lay), fbm(q + vec2(8.3, 2.8) * float(i + 1), z, seed + 102 + i * 2, lay));
        if (i == 0) first = w;
    }
    float f = fbm(p + k * w, z, seed, detail);
    float fac = 0.5 + 0.8 * f;
    if (output_index == 2) return vec4(k * w, 0.0, 1.0);
    if (output_index == 0) return vec4(vec3(limit8(fac)), 1.0);
    // colour: by how far and which way the picture was pushed (as in Inigo Quilez's warp pictures)
    vec3 col = mix(vec3(0.10, 0.32, 0.42), vec3(0.62, 0.78, 0.82), clamp(fac * fac * 2.0, 0.0, 1.0));
    col = mix(col, vec3(0.02, 0.04, 0.20), clamp(length(first) * 2.0, 0.0, 1.0));
    col = mix(col, vec3(0.92, 0.62, 0.30), clamp(abs(w.x) * 2.0, 0.0, 1.0));
    return vec4(limit8(col * (0.4 + 1.2 * fac)), 1.0);
}
