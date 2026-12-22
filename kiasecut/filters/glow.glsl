// @filter 發光
// @category 模糊
// @description 亮的地方向外暈開（高斯光暈，像 AE 的 Glow）
// @passes 7
// @levels 0 0 0
// @shrink radius >= 28 ? floor(log2(radius / 14)) : 0
// @skip 0-2 shrink_ == 0
// @skip 3-5 shrink_ != 0
// @param threshold float 0.6 0 1 "亮度門檻"
// @param softness float 0.2 0 1 "門檻柔邊"
// @param radius float 30 1 300 "半徑"
// @param intensity float 1 0 5 "強度"
// @param tint color #ffffff "光的顏色"
// @param mode menu 保留色相 "保留色相|濾色|相加|變亮" "混合方式"
// @param glow_only bool false "只顯示光"
// @px radius

// The part of a pixel that glows: its own colour, faded in by its brightness (the brightest
// channel, so saturated lights glow too). Scaling the whole colour keeps its hue.
vec4 bright(vec4 s) {
    if (s.a <= 0.0) return vec4(0.0);
    float v = max(s.r, max(s.g, s.b)) / s.a;
    float k = max(softness * 0.5, 0.001);
    return s * smoothstep(threshold - k, threshold + k, v);
}

// The light under one pixel of the small picture (@shrink), averaged: every pixel's own part that glows, not the glow of an average.
vec4 shrunk(vec2 uv) {
    vec2 r = src_px / pass_px;                                 // pixels read per pixel drawn
    ivec2 n = ivec2(clamp(ceil(r - 0.001), vec2(1.0), vec2(64.0)));
    vec4 sum = vec4(0.0);
    for (int j = 0; j < n.y; j++)
        for (int i = 0; i < n.x; i++) sum += bright(src(uv + ((vec2(float(i), float(j)) + 0.5) / vec2(n) - 0.5) / pass_px));
    return sum / float(n.x * n.y);
}

// One direction of a Gaussian blur, over the pixels of the picture read. Two neighbouring pixels are one bilinear read between
// them, at the place that gives each its weight.
vec4 gauss(vec2 uv, vec2 dir) {
    float s = radius * 0.5 * dot(dir, src_px / resolution);    // sigma in those pixels
    if (shrink_ > 0) s = sqrt(max(s * s - 0.25, 0.0));         // (the average before and the smooth read after blur that much themselves)
    if (s < 0.3) return src(uv);
    float reach = 3.0 * s, k = max(1.0, reach / 256.0);        // (a sigma past 85 px: a wider step)
    vec2 d = dir / src_px * k;
    s /= k;
    reach /= k;
    // the weights exp(-0.5 i^2 / s^2), each from the last (exp(-a i^2) = exp(-a (i-1)^2) exp(-a (2i - 1))): no exp a tap
    float r = exp(-0.5 / (s * s)), q = r * r, w = 1.0, total = 1.0;
    vec4 sum = src(uv);
    for (int i = 1; i <= 255; i += 2) {
        if (float(i) > reach) break;
        w *= r;
        r *= q;
        float a = w;
        w *= r;
        r *= q;
        float b = float(i + 1) > reach ? 0.0 : w, both = a + b;
        vec2 o = d * (float(i) + b / both);
        sum += (src(uv + o) + src(uv - o)) * both;
        total += 2.0 * both;
    }
    return sum / total;
}

vec4 effect(vec2 uv) {
    // a big radius is blurred on a smaller picture (passes 0 - 2: halved until sigma is 7 to 14 of its pixels, which reads back
    // within a few thousandths), a small one at full size (passes 3 - 5)
    if (pass_index == 0) return shrunk(uv);
    if (pass_index == 3) return bright(src(uv));
    if (pass_index == 1 || pass_index == 4) return gauss(uv, vec2(1.0, 0.0));
    if (pass_index == 2 || pass_index == 5) return gauss(uv, vec2(0.0, 1.0));

    vec4 c = original(uv);
    vec4 g = src(uv);
    vec4 l = vec4(g.rgb * tint.rgb, g.a) * intensity;          // the light, premultiplied
    l.a = min(l.a, 1.0);
    l.rgb /= max(1.0, max(l.r, max(l.g, l.b)) / max(l.a, 1e-4)); // too strong: dimmed whole, not per channel
    if (glow_only) return l;
    float a = c.a + l.a - c.a * l.a;
    if (mode == 0) {                                                  // 保留色相: added, and past white the whole
        vec3 s = c.rgb + l.rgb;                                       // colour is dimmed, so orange stays orange
        float top = max(a, max(c.r, max(c.g, c.b)));            // (a picture already past white keeps its own brightness)
        return vec4(s / max(1.0, max(s.r, max(s.g, s.b)) / max(top, 1e-4)), a);
    }
    if (mode == 1) return vec4(c.rgb + l.rgb - c.rgb * l.rgb, a);    // 濾色: brightens, never past white
    if (mode == 3) return vec4(max(c.rgb, l.rgb), max(c.a, l.a));     // 變亮: only where the light is brighter
    return vec4(min(c.rgb + l.rgb, max(vec3(a), c.rgb)), a);          // 相加
}
