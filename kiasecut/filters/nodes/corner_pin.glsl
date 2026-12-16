// @filter 透視
// @category 變換
// @library 變形
// @description 把畫面沿著一個斜的平面擺：四個角（0~1，左下角是 0,0，Y 向上，像 Blender 的「四角定位」Corner Pin）是畫面的四個角要貼到哪裡，畫面外面的部分（延伸範圍裡的）也跟著同一個透視變形，角也可以拉到畫面外。在平面上的位置、角度、縮放是把圖像放在那個平面上（平面當成跟畫面一樣大的一張紙，以畫布像素為單位，Y 向上，像「變換」），移到很遠也只會越來越小、跑向地平線，不會被延伸範圍切掉；幾個透視接同一組四角，東西就都貼在同一個平面上。反向是倒過來：把四個角圍住的那塊拉平成整個畫面
// @source 圖像
// @input ul "左上"
// @input ur "右上"
// @input ll "左下"
// @input lr "右下"
// @param mode menu 四角定位 "四角定位|反向（拉平）" "模式"
// @param p_ul vec2 0,1 -10 10 "左上"
// @param p_ur vec2 1,1 -10 10 "右上"
// @param p_ll vec2 0,0 -10 10 "左下"
// @param p_lr vec2 1,0 -10 10 "右下"
// @panel 在平面上
// @param position vec2 0,0 -100000 100000 "位置"
// @param angle float 0 -3600 3600 "角度"
// @param zoom float 1 0.001 1000 "縮放"
// @enable position mode == 四角定位
// @enable angle mode == 四角定位
// @enable zoom mode == 四角定位
// @px position
// @param interp menu 雙線性 "最近點|雙線性|雙三次" "取樣"
// @step 0.01 p_ul p_ur p_ll p_lr
// @socket in ul vector
// @socket in ur vector
// @socket in ll vector
// @socket in lr vector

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

// Both ways the whole picture goes through the one homography - the frame onto the quad, and what the picture has past the frame
// (延伸範圍) on round it - so nothing is cut at the frame's edge; only what is behind the vanishing line is left out.
vec4 effect(vec2 uv) {
    mat3 m = square_to_quad(corner(input_ll(uv), p_ll), corner(input_lr(uv), p_lr), corner(input_ur(uv), p_ur), corner(input_ul(uv), p_ul));
    vec2 p = vec2(uv.x, 1.0 - uv.y);                                   // (Y up)
    vec3 w = mode == 0 ? inverse(m) * vec3(p, 1.0) : m * vec3(p, 1.0);   // (四角定位: where in the picture this point of the quad is; 反向: the other way)
    vec2 s = w.xy / (abs(w.z) < 1e-9 ? 1e-9 : w.z);
    vec2 q = vec2(s.x, 1.0 - s.y);
    if (mode == 0) {                                                   // (在平面上: undo the place the picture has on the plane, as 變換 does - in
        vec2 d = (q - 0.5) * resolution - vec2(position.x, -position.y);  //  the plane's own px, so it may go as far off as it likes: only its own
        float a = radians(angle), cs = cos(a), sn = sin(a);              //  picture is read, never a moved copy that the 延伸範圍 would cut)
        q = vec2(cs * d.x - sn * d.y, sn * d.x + cs * d.y) / zoom / resolution + 0.5;
    }
    vec2 fw = max(fwidth(q), vec2(1e-6));                              // (before any return: a soft edge a pixel wide where the picture ends)
    vec2 lo = -ov_off / ov_scale, hi = (1.0 - ov_off) / ov_scale;      // (the picture with its 延伸範圍, as in_picture)
    vec2 e = clamp(min(q - lo, hi - q) / fw + 0.5, 0.0, 1.0);
    vec2 at = mode == 0 ? s : p;                                       // (a point of the picture, Y up: on the side of the vanishing line the picture is on)
    if (abs(w.z) < 1e-9 || dot(vec3(m[0][2], m[1][2], 1.0), vec3(at, 1.0)) <= 0.0 || e.x * e.y <= 0.0) return vec4(0.0);
    return sample_(clamp(q, lo, hi)) * (e.x * e.y);
}
