// @filter 滾動
// @category 動態
// @description 讓物件或整個畫面持續往一個方向捲動（像 OBS 的 Scroll），可以循環
// @param area menu 物件 "物件|整個畫面" "捲動範圍"
// @param speed_x float 0 -5000 5000 "水平速度 px/秒"
// @param speed_y float 0 -5000 5000 "垂直速度 px/秒"
// @param loop bool true "循環"
// @px speed_x speed_y
vec4 effect(vec2 uv) {
    if (area == 1) {
        vec2 p = uv - vec2(speed_x, speed_y) * time / resolution;
        if (loop) return src(fract(p));
        if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return vec4(0.0);
        return src(p);
    }
    // within the clip's own box, as OBS scrolls a source: turned and scaled with it, cut at its edges (smoothed when it is turned).
    // The speed is px of the object before its scale: one that grows and shrinks as it scrolls does not jump about
    vec2 at = obj_uv(uv), px = max(fwidth(at), vec2(1e-6));
    vec2 edge = min(at, 1.0 - at) / px + 0.5;
    float inside = clamp(min(edge.x, edge.y), 0.0, 1.0);
    if (inside <= 0.0) return vec4(0.0);
    vec2 p = at - vec2(speed_x, speed_y) * time / obj_px();
    if (loop) p = fract(p);
    else if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return vec4(0.0);
    return src(frame_uv(clamp(p, min(px, 0.5), 1.0 - min(px, 0.5)))) * inside;     // (a px in: the box's own edge is half see-through - a line at the seam)
}
