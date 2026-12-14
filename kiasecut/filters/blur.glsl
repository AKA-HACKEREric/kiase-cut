// @filter 模糊
// @category 模糊
// @description 照 Blender 的「模糊」節點（Blur）：大小是像素（X、Y 可以不同），類型有平坦、帳篷、二次、三次、高斯、快速高斯、Catrom、Mitch，權重和 Blender 的一樣；預設分離（先橫向、再縱向），關掉分離就是圓形（橢圓）的核；延伸邊界讓畫面外算透明，不然邊緣的顏色會延伸出去。線性光：在線性光裡運算（Blender 合成器是線性的），關著就直接糊顏色的數值
// @passes 5
// @levels 0 0 0
// @shrink separable && !mirror && radius > 0 && (link_xy || radius_y > 0) ? floor(log2(min(ceil(radius * (kind == 5 ? 1.5 : 1)), ceil((link_xy ? radius : radius_y) * (kind == 5 ? 1.5 : 1))) / 32)) : 0
// @skip 0-2 shrink_ == 0
// @skip 3 shrink_ != 0
// @precision float
// @param radius float 10 0 1000 "大小 X"
// @param radius_y float 10 0 1000 "大小 Y"
// @param link_xy bool true "XY 相同"
// @param kind menu 高斯 "平坦|帳篷|二次|三次|高斯|快速高斯|Catrom|Mitch" "類型"
// @param extend bool false "延伸邊界"
// @param mirror bool false "鏡像邊界"
// @param limit bool false "限制範圍"
// @param separable bool true "分離"
// @param linear_light bool false "線性光"
// @param full bool false "計算全圖"
// @enable radius_y !link_xy
// @px radius radius_y

// Reimplementation of Blender's Blur compositor node: its behaviour checked against Blender 5.2 (a comment below says where code was ported from Blender's shaders).
// Blender: https://github.com/blender/blender
// SPDX-FileCopyrightText: Blender Authors (original, GPL-2.0-or-later); KiaseCut
// SPDX-License-Identifier: GPL-3.0-or-later

// Weights as Blender's (RE_filter_value, used by the Blur node of the compositor): the tap at distance i from the
// centre weighs kern(i / size), taps out to ceil(size) on each side, the weights normalised to a sum of 1. Not
// separable: the weight of a tap is kern of its distance in size units, sqrt((x / size_x)^2 + (y / size_y)^2), over the box
// of ceil(size_x) x ceil(size_y). Checked against Blender 5.2.
// A size past MAX_TAPS is read every few pixels (every 2nd, 3rd ... - the stride).
// A blur that reaches 64 px or more on both axes is worked out on a smaller picture (@shrink: halved until the reach is 32 to 64
// of its pixels - a Gaussian is then at least 7 of them wide, and reading it back between them is off by a few thousandths at
// most): pass 0 averages what falls under each of its pixels, passes 1 and 2 are the two lines on it, the last pass reads it
// back at full size. A big blur is as good (the far taps read averages, not single pixels a stride apart) and costs a fraction
// (1080p, 300 px: 58 -> 2 ms). Smaller blurs, one axis alone, 鏡像邊界 and the round kernel: passes 3 and 4 at full size, as ever.
// The small picture has a ring of one pixel round it that holds what lies past the picture's edge (the edge going on: the
// average of the edge pixels beside it; 延伸邊界: nothing), so a tap past the edge reads what the full size reads there. It is
// in linear light when 線性光 is on, and the last pass turns it back (baked: the lines then read it as it is).

const float GAUSSFAC = 1.6;
const int MAX_TAPS = 96;           // taps on each side along a line
const int MAX_TAPS_2D = 24;        // ... and along each side of the box when it is not separable

float quad_(float x) { x = abs(x); return x < 0.5 ? 0.75 - x * x : x < 1.5 ? 0.5 * (x - 1.5) * (x - 1.5) : 0.0; }
float cubic_(float x) {
    x = abs(x);
    float x2 = x * x;
    return x < 1.0 ? 0.5 * x * x2 - x2 + 2.0 / 3.0 : x < 2.0 ? pow(2.0 - x, 3.0) / 6.0 : 0.0;
}
float catrom_(float x) {
    x = abs(x);
    float x2 = x * x;
    return x < 1.0 ? 1.5 * x2 * x - 2.5 * x2 + 1.0 : x < 2.0 ? -0.5 * x2 * x + 2.5 * x2 - 4.0 * x + 2.0 : 0.0;
}
float mitchell_(float x) {
    const float b = 1.0 / 3.0, c = 1.0 / 3.0;
    x = abs(x);
    if (x < 1.0) return (6.0 - 2.0 * b) / 6.0 + x * x * ((-18.0 + 12.0 * b + 6.0 * c) / 6.0 + x * (12.0 - 9.0 * b - 6.0 * c) / 6.0);
    if (x < 2.0) return (8.0 * b + 24.0 * c) / 6.0 + x * ((-12.0 * b - 48.0 * c) / 6.0 + x * ((6.0 * b + 30.0 * c) / 6.0 + x * (-b - 6.0 * c) / 6.0));
    return 0.0;
}

float kern(float t) {
    t = abs(t);
    switch (kind) {
    case 0: return t <= 1.0 ? 1.0 : 0.0;
    case 1: return max(1.0 - t, 0.0);
    case 2: return quad_(t * GAUSSFAC);
    case 3: return cubic_(t * GAUSSFAC);
    case 4:
    case 5: return exp(-4.5 * t * t);
    case 6: return catrom_(t * GAUSSFAC);
    }
    return mitchell_(t * GAUSSFAC);
}

vec3 to_lin(vec3 c) { return mix(c / 12.92, pow(max((c + 0.055) / 1.055, 0.0), vec3(2.4)), step(vec3(0.04045), c)); }
vec3 to_enc(vec3 c) { return mix(c * 12.92, 1.055 * pow(max(c, 0.0), vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c)); }

bool baked = false;                // drawing on the small picture: uv is a place on the whole of it (0 - 1), its edges and its light are in it
vec4 rd(vec2 uv) { return texture(source, baked ? uv : ov_(uv)); }       // (one read either way: software OpenGL builds every read in the code, and the shader took half as long again to make with two)

// (premultiplied) the picture at uv: nothing outside it when the bounds are extended
vec4 tap(vec2 uv) {
    if (!baked && extend && !mirror && (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0)) return vec4(0.0);
    if (!baked && mirror) uv = 1.0 - abs(1.0 - mod(uv, 2.0));    // 鏡像邊界: past the edge is the picture turned over it
    vec4 c = rd(uv);
    if (!baked && linear_light && c.a > 0.0) c.rgb = to_lin(c.rgb / c.a) * c.a;
    return c;
}

vec4 result(vec4 s) {
    if (baked) return s;
    float a = limit8(s.a);
    vec3 rgb = s.rgb;                            // (not held to the alpha, to 0 or to 1: a node's picture can be brighter, or negative)
    if (linear_light && a > 0.0) rgb = to_enc(rgb / a) * a;
    return vec4(rgb, a);
}

// taps to read on a side of a line size long (ceil(size); a fast Gaussian reaches further), and the step between them
int taps(float size, out float stride) {
    float n = ceil(size * (kind == 5 ? 1.5 : 1.0));
    stride = max(1.0, ceil(n / float(MAX_TAPS)));
    return int(n);
}

// line() when every tap is read straight from the picture (no 延伸邊界 / 鏡像邊界 / 線性光, every pixel read, the picture
// texel for texel under the pass, at most a texel between taps): the same sum, gathered per texel instead of per tap, and two
// neighbouring texels of the same sign read in one bilinear fetch. The taps are s texels apart (s: texel px per canvas px),
// each read bilinearly, so tap i gives its weight to the two texels it falls between; taps closer than a texel (a preview
// smaller than the canvas) share texels, so this reads about s / 2 as often. The texels are gathered as the taps go by: a
// pair (m, m + 1) is read once no later tap reaches it.
vec4 pair(vec2 uv, vec2 d, float m, float a, float b) {
    if (a > 0.0 && b > 0.0) {
        float o = m + b / (a + b);
        return (a + b) * (rd(uv + d * o) + rd(uv - d * o));
    }
    vec4 r = vec4(0.0);
    if (a != 0.0) r += a * (rd(uv + d * m) + rd(uv - d * m));
    if (b != 0.0) r += b * (rd(uv + d * (m + 1.0)) + rd(uv - d * (m + 1.0)));
    return r;
}

vec4 line_texels(vec2 uv, vec2 dir, float size, int n, float s) {
    vec2 d = baked ? dir * ov_scale / src_px : dir / src_px;     // (a pixel of the picture read)
    float w0 = kern(0.0), total = w0, centre = w0;
    vec4 acc = vec4(0.0);
    int base = 1;                       // the pair being gathered: texels base, base + 1 (and base + 2, which the next one starts with)
    float wa = 0.0, wb = 0.0, wc = 0.0;
    bool gauss = kind == 4 || kind == 5;
    float g = 1.0, r = exp(-4.5 / (size * size)), q = r * r;  // (a Gaussian's next weight from the last: exp(-a i^2) = exp(-a (i-1)^2) exp(-a (2i - 1)))
    for (int j = 1; j <= n; j++) {
        float w;
        if (gauss) { g *= r; r *= q; w = g; } else w = kern(float(j) / size);
        total += 2.0 * w;
        float x = float(j) * s;
        int k = int(floor(x));
        float f = x - float(k);
        if (k >= base + 2) {            // (k grows by at most 1 a tap)
            acc += pair(uv, d, float(base), wa, wb);
            wa = wc; wb = 0.0; wc = 0.0;
            base += 2;
        }
        float lo = w * (1.0 - f), hi = w * f;   // to texels k and k + 1
        if (k == 0) { centre += 2.0 * lo; wa += hi; }
        else if (k == base) { wa += lo; wb += hi; }
        else { wb += lo; wc += hi; }
    }
    acc += pair(uv, d, float(base), wa, wb) + pair(uv, d, float(base + 2), wc, 0.0);
    return result((acc + centre * rd(uv)) / total);
}

vec4 line(vec2 uv, vec2 dir, float size) {
    if (size <= 0.0) return rd(uv);
    float stride;
    int n = taps(size, stride);
    vec2 whole = pass_px / ov_scale;                                     // (the small picture, ring and all)
    float s = baked ? dot(dir, (whole - 2.0) * ov_scale / resolution) : dot(dir, src_px / resolution);       // pixels read per canvas px
    // (taps a stride apart are the taps of a blur stride times smaller on a picture that much smaller)
    if (s * stride <= 1.0 && (baked || (!extend && !mirror && !linear_light && src_px == pass_px && ov_scale == vec2(1.0) && ov_off == vec2(0.0))))
        return line_texels(uv, dir, size / stride, int(floor(float(n) / stride)), s * stride);
    vec2 d = baked ? dir * s / whole : dir / resolution;
    float w0 = kern(0.0);
    vec4 acc = tap(uv) * w0;
    float total = w0;
    for (int j = 1; j <= MAX_TAPS; j++) {
        float i = float(j) * stride;
        if (i > float(n)) break;
        float w = kern(i / size);
        if (w == 0.0) continue;
        acc += w * (tap(uv + d * i) + tap(uv - d * i));
        total += 2.0 * w;
    }
    return result(acc / total);
}

vec4 box(vec2 uv, float sx, float sy) {
    if (sx <= 0.0 && sy <= 0.0) return src(uv);
    float strx, stry;
    int nx = taps(sx, strx), ny = taps(sy, stry);
    strx = max(strx, ceil(float(nx) / float(MAX_TAPS_2D)));
    stry = max(stry, ceil(float(ny) / float(MAX_TAPS_2D)));
    vec4 acc = vec4(0.0);
    float total = 0.0;
    for (int j = -MAX_TAPS_2D; j <= MAX_TAPS_2D; j++) {
        float y = float(j) * stry;
        if (abs(y) > float(ny)) continue;
        float ty = sy > 0.0 ? y / sy : 0.0;
        for (int k = -MAX_TAPS_2D; k <= MAX_TAPS_2D; k++) {
            float x = float(k) * strx;
            if (abs(x) > float(nx)) continue;
            float tx = sx > 0.0 ? x / sx : 0.0;
            float w = kern(sqrt(tx * tx + ty * ty));
            if (w == 0.0) continue;
            acc += w * tap(uv + vec2(x, y) / resolution);
            total += w;
        }
    }
    return result(acc / total);
}

// the picture under one pixel of the small one, averaged: a bilinear read for every two of its pixels each way (線性光: every
// pixel by itself - the light of an average is not the average of the lights). The small picture's outermost pixels are the
// ring: what they stand for is past the picture's edge.
vec4 shrunk(vec2 uv) {
    vec2 whole = pass_px / ov_scale, big = src_px / ov_scale;            // (the two pictures whole, their margin - 延伸範圍 - with them)
    vec2 at = ((uv * ov_scale + ov_off) * whole - 1.0) / (whole - 2.0);   // this pixel on the picture, 0 - 1
    vec2 r = big / (whole - 2.0);
    vec4 acc = vec4(0.0);
    if (linear_light) {                                                  // (each pixel by how much of it lies under this one)
        vec2 lo = at * big - 0.5 * r, hi = lo + r;
        for (int j = 0; j < 66; j++) {
            float y = floor(lo.y) + float(j);
            if (y >= hi.y) break;
            float wy = min(y + 1.0, hi.y) - max(y, lo.y);
            for (int i = 0; i < 66; i++) {
                float x = floor(lo.x) + float(i);
                if (x >= hi.x) break;
                vec2 p = (vec2(x, y) + 0.5) / big;
                vec2 f = (p - ov_off) / ov_scale;
                if (extend && (f.x < 0.0 || f.x > 1.0 || f.y < 0.0 || f.y > 1.0)) continue;
                vec4 c = texture(source, clamp(p, 0.0, 1.0));
                if (c.a > 0.0) c.rgb = to_lin(c.rgb / c.a) * c.a;
                acc += c * (wy * (min(x + 1.0, hi.x) - max(x, lo.x)));
            }
        }
        return acc / (r.x * r.y);
    }
    vec2 n = clamp(ceil(r * 0.5), vec2(1.0), vec2(32.0));
    for (int j = 0; j < int(n.y); j++) {
        for (int i = 0; i < int(n.x); i++) {
            vec2 p = at + ((vec2(float(i), float(j)) + 0.5) / n - 0.5) * r / big;
            vec2 f = (p - ov_off) / ov_scale;                             // (where that is on the frame: 延伸邊界 has nothing outside it)
            if (extend && (f.x < 0.0 || f.x > 1.0 || f.y < 0.0 || f.y > 1.0)) continue;
            acc += texture(source, clamp(p, 0.0, 1.0));
        }
    }
    return acc / (n.x * n.y);
}

vec4 blurred(vec2 uv) {
    float sx = max(radius, 0.0);
    float sy = link_xy ? sx : max(radius_y, 0.0);
    vec2 at = uv;
    bool across;                                                               // the line along x (else along y)
    if (shrink_ > 0) {                                                         // (passes 0 - 2 on the small picture, the last one reads it)
        if (pass_index == 0) return shrunk(uv);
        at = uv * ov_scale + ov_off;
        if (pass_index == 4) {
            vec2 whole = src_px / ov_scale;
            return result(texture(source, (at * (whole - 2.0) + 1.0) / whole));
        }
        baked = true;
        across = pass_index == 1;
    } else {
        if (!separable) return pass_index == 3 ? src(uv) : box(uv, sx, sy);    // (all in the last pass)
        across = pass_index == 3;
    }
    // (two calls for the four lines: a driver puts line() and all it calls in again at every call - with four, software OpenGL
    // took 7 s to make the shader where it had taken 3; with one, the direction is no constant and an Intel card drew the
    // lines at half the speed)
    return across ? line(at, vec2(1.0, 0.0), sx) : line(at, vec2(0.0, 1.0), sy);
}

// 限制範圍: only where the picture was (the blur does not spill past its edge)
vec4 effect(vec2 uv) {
    vec4 c = blurred(uv);
    if (limit && pass_index == 4) c *= original(uv).a;
    return c;
}
