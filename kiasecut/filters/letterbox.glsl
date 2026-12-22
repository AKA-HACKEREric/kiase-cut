// @filter 電影寬螢幕
// @category 風格
// @description 上下（或左右）加黑邊，變成電影的畫面比例
// @param ratio float 2.39 0.5 4 "畫面比例（寬 ÷ 高）"
// @param color color #000000 "邊的顏色"
vec4 effect(vec2 uv) {
    float aspect = obj_px().x / obj_px().y;             // (on a clip: bars on its own picture)
    vec2 p = obj_uv(uv);
    bool bar = ratio > aspect ? abs(p.y - 0.5) > 0.5 * aspect / ratio
                              : abs(p.x - 0.5) > 0.5 * ratio / aspect;
    return bar ? premultiply(color) : src(uv);
}
