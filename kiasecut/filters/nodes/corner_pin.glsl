// @filter 透視
// @category 變換
// @library 變形
// @description 把畫面沿著一個斜的平面擺：四個角（0~1，左下角是 0,0，Y 向上，像 Blender 的「四角定位」Corner Pin）決定整張圖貼到哪個四邊形上。反向是倒過來：把四個角圍住的那塊拉平成整個畫面。先反向拉平、在平的畫面上擺東西、再用同樣的四個角貼回去，東西就沿著那個平面對齊。平面輸出是貼上去的範圍
// @source 圖像
// @input ul "左上"
// @input ur "右上"
// @input ll "左下"
// @input lr "右下"
// @output image "圖像"
// @output plane "平面"
// @param mode menu 四角定位 "四角定位|反向（拉平）" "模式"
// @param p_ul vec2 0,1 -10 10 "左上"
// @param p_ur vec2 1,1 -10 10 "右上"
// @param p_ll vec2 0,0 -10 10 "左下"
// @param p_lr vec2 1,0 -10 10 "右下"
// @param interp menu 雙線性 "最近點|雙線性|雙三次" "取樣"
// @step 0.01 p_ul p_ur p_ll p_lr
// @socket in ul vector
// @socket in ur vector
// @socket in ll vector
// @socket in lr vector
// @socket out plane float

// KiaseCut's own (the corners as Blender's Corner Pin takes them). gizmos.py gives the four corners handles on the preview.
// SPDX-License-Identifier: GPL-3.0-or-later

vec2 corner(vec4 linked, vec2 own) {                 // a corner: the vector linked to it (its X, Y), else the field
    vec4 c = unpremultiply(linked);
    return c.a > 0.0 ? c.xy : own;
}

// The homography that takes the unit square (Y up) to the quad: (0,0) -> lower left, (1,0) -> lower right, (1,1) -> upper right,
// (0,1) -> upper left (Heckbert's square-to-quad). M * (u, v, 1) is the point, before the divide.
mat3 square_to_quad(vec2 p0, vec2 p1, vec2 p2, vec2 p3) {
    vec2 d1 = p1 - p2, d2 = p3 - p2, d3 = p0 - p1 + p2 - p3;
    float g = 0.0, h = 0.0;
    float det = d1.x * d2.y - d2.x * d1.y;
    if (abs(d3.x) + abs(d3.y) > 1e-7 && abs(det) > 1e-12) {
        g = (d3.x * d2.y - d2.x * d3.y) / det;
        h = (d1.x * d3.y - d3.x * d1.y) / det;
    }
    vec2 a = p1 - p0 + g * p1, b = p3 - p0 + h * p3;
    return mat3(a.x, a.y, g, b.x, b.y, h, p0.x, p0.y, 1.0);     // (column by column)
}

vec4 cubic_tap(vec2 q) {                            // (Catmull-Rom over the 16 nearest pixels, as 變換)
    vec2 px = src_px, f = q * px - 0.5, i = floor(f), t = f - i;
    vec2 t2 = t * t, t3 = t2 * t;
    vec2 w0 = -0.5 * t3 + t2 - 0.5 * t, w1 = 1.5 * t3 - 2.5 * t2 + 1.0, w2 = -1.5 * t3 + 2.0 * t2 + 0.5 * t, w3 = 0.5 * t3 - 0.5 * t2;
    vec2 ws[4] = vec2[4](w0, w1, w2, w3);
    vec4 acc = vec4(0.0), lo = vec4(0.0), hi = vec4(1.0);
    for (int y = 0; y < 4; y++)
        for (int x = 0; x < 4; x++) {
            vec4 tap = src((i + vec2(float(x) - 1.0, float(y) - 1.0) + 0.5) / px);
            lo = min(lo, tap);
            hi = max(hi, tap);
            acc += tap * ws[x].x * ws[y].y;
        }
    return vec4(max(acc.rgb, lo.rgb), clamp(acc.a, lo.a, hi.a));
}

vec4 sample_(vec2 q) {                               // q: uv of the picture (y down)
    if (interp == 0) return src((floor(q * src_px) + 0.5) / src_px);
    if (interp == 2) return cubic_tap(q);
    return src(q);
}

vec4 effect(vec2 uv) {
    mat3 m = square_to_quad(corner(input_ll(uv), p_ll), corner(input_lr(uv), p_lr), corner(input_ur(uv), p_ur), corner(input_ul(uv), p_ul));
    vec2 p = vec2(uv.x, 1.0 - uv.y);                                   // (Y up)
    float cover;
    vec2 q;
    if (mode == 0) {                                                   // 四角定位: where in the square this point of the quad is
        vec3 s3 = inverse(m) * vec3(p, 1.0);
        vec2 s = s3.xy / s3.z;
        vec2 fw = max(fwidth(s), vec2(1e-6));                          // (a soft edge a pixel wide)
        vec2 e = clamp(min(s, 1.0 - s) / fw + 0.5, 0.0, 1.0);
        bool front = dot(vec3(m[0][2], m[1][2], 1.0), vec3(s, 1.0)) > 0.0;    // (not the mirror image behind the vanishing line)
        cover = front && s3.z != 0.0 ? e.x * e.y : 0.0;
        q = vec2(s.x, 1.0 - s.y);
    } else {                                                           // 反向: the square is the frame, read from the quad
        vec3 w = m * vec3(p, 1.0);
        q = w.z > 0.0 ? vec2(w.x / w.z, 1.0 - w.y / w.z) : vec2(-1.0);
        cover = w.z > 0.0 && in_picture(q) ? 1.0 : 0.0;
    }
    if (output_index == 1) return vec4(vec3(cover), 1.0);
    if (cover <= 0.0) return vec4(0.0);
    return sample_(mode == 0 ? clamp(q, 0.0, 1.0) : q) * cover;
}
