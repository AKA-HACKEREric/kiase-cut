// @filter 水波紋
// @category 扭曲
// @description 從一點往外擴散的一圈圈水波
// @param amplitude float 10 0 80 "幅度"
// @param wavelength float 60 5 400 "波長"
// @param speed float 1.5 0 10 "擴散速度"
// @param decay float 0.6 0 3 "往外衰減"
// @param center vec2 0.5,0.5 0 1 "中心"
// @px amplitude wavelength
vec4 effect(vec2 uv) {
    vec2 asp = vec2(obj_px().x / obj_px().y, 1.0);       // (on a clip: in the clip's own frame, as its handle is)
    vec2 p = obj_uv(uv);
    vec2 d = (p - center) * asp;
    float r = length(d);
    if (r < 1e-5) return src(uv);
    float rpx = r * obj_px().y;
    float phase = (rpx / wavelength - time * speed) * 6.2831853;
    float h = sin(phase) * exp(-r * decay * 3.0);
    vec2 at = p + d / r / asp * h * amplitude / obj_px().y;
    vec4 c = src(frame_uv(at));
    float shine = cos(phase) * exp(-r * decay * 3.0) * amplitude / 80.0;   // the slopes catch a little light
    return vec4(limit8(c.rgb + shine * 0.25 * c.a, c.a), c.a);
}
