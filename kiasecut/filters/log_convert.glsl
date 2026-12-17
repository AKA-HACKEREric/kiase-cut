// @filter Log 轉換
// @category 色彩
// @description 把相機拍的 Log 畫面（灰灰的、沒什麼對比）轉成一般的 Rec.709 畫面，不用另外找 LUT 檔：選相機的 Log 格式，照廠商公開的曲線和色域換算。曝光可以先調亮調暗（以檔為單位），亮部用柔和肩部慢慢收，不會一下子爆白；色域壓縮把相機拍到、Rec.709 卻顯示不出的鮮豔顏色慢慢收回來，不直接截掉。要照廠商的 LUT 調，就用「LUT」效果套他們的 .cube
// @param camera menu "Sony S-Log3 / S-Gamut3.Cine" "Sony S-Log3 / S-Gamut3.Cine|Panasonic V-Log|Canon Log 3|ARRI LogC3 (EI 800)|ARRI LogC4|Fujifilm F-Log|Fujifilm F-Log2|Nikon N-Log|DJI D-Log|Apple Log" "Log 格式"
// @param exposure float 0 -6 6 "曝光（檔）"
// @param tone_map menu 柔和肩部 "無（直接裁切）|柔和肩部" "亮部"
// @param out_curve menu Rec.709 "Rec.709|sRGB|Gamma 2.4" "輸出曲線"
// @param compress bool true "色域壓縮"
// @param amount float 1 0 1 "強度"
// @bake camera

// KiaseCut's own. logcurves.py is the same on the CPU (and makes the matrices here): keep the two alike.
// SPDX-License-Identifier: GPL-3.0-or-later

float lg10(float x) { return log(x) / log(10.0); }

float decode(float x) {
    if (camera == 0) { float c = x * 1023.0; return c >= 171.2102946929 ? pow(10.0, (c - 420.0) / 261.5) * 0.19 - 0.01 : (c - 95.0) * 0.01125 / (171.2102946929 - 95.0); }
    if (camera == 1) return x < 0.181 ? (x - 0.125) / 5.6 : pow(10.0, (x - 0.598206) / 0.241514) - 0.00873;
    if (camera == 2) return 0.9 * (x < 0.097465473 ? -(pow(10.0, (0.12783901 - x) / 0.36726845) - 1.0) / 14.98325
                                   : x <= 0.15277891 ? (x - 0.12512219) / 1.9754798 : (pow(10.0, (x - 0.12240537) / 0.36726845) - 1.0) / 14.98325);
    if (camera == 3) return x > 5.367655 * 0.010591 + 0.092809 ? (pow(10.0, (x - 0.385537) / 0.247190) - 0.052272) / 5.555556 : (x - 0.092809) / 5.367655;
    if (camera == 4) {
        float a = (262144.0 - 16.0) / 117.45, b = 928.0 / 1023.0, c = 95.0 / 1023.0;
        float s = (7.0 * log(2.0) * exp2(7.0 - 14.0 * c / b)) / (a * b), t = (exp2(14.0 * (-c / b) + 6.0) - 64.0) / a;
        return x >= 0.0 ? (exp2(14.0 * (x - c) / b + 6.0) - 64.0) / a : x * s + t;
    }
    if (camera == 5) return x >= 0.100537775223865 ? (pow(10.0, (x - 0.790453) / 0.344676) - 0.009468) / 0.555556 : (x - 0.092864) / 8.735631;
    if (camera == 6) return x >= 0.100686685370811 ? (pow(10.0, (x - 0.384316) / 0.245281) - 0.064829) / 5.555556 : (x - 0.092864) / 8.799461;
    if (camera == 7) { float c = x * 1023.0; return c < 452.0 ? pow(max(c, 0.0) / 650.0, 3.0) - 0.0075 : exp((c - 619.0) / 150.0); }
    if (camera == 8) return x <= 0.14 ? (x - 0.0929) / 6.025 : (pow(10.0, 3.89616 * x - 2.27752) - 0.0108) / 0.9892;
    float pt = 47.28711236 * (0.01 + 0.05641088) * (0.01 + 0.05641088);
    return x >= pt ? exp2((x - 0.69336945) / 0.08550479) - 0.00964052 : x >= 0.0 ? sqrt(x / 47.28711236) - 0.05641088 : -0.05641088;
}

mat3 gamut(int i) {
    if (i == 0) return mat3(1.6269474, -0.1785155, -0.0444361, -0.5401385, 1.4179409, -0.1959200, -0.0868089, -0.2394254, 1.2403561);
    if (i == 1) return mat3(1.8065759, -0.1700903, -0.0252058, -0.6956973, 1.3059552, -0.1544683, -0.1108786, -0.1358649, 1.1796741);
    if (i == 2) return mat3(1.9238613, -0.2043108, -0.0236850, -0.7987607, 1.4958985, -0.4201270, -0.1251006, -0.2915877, 1.4438120);
    if (i == 3) return mat3(1.6175234, -0.0705727, -0.0211017, -0.5372866, 1.3346131, -0.2269539, -0.0802368, -0.2640403, 1.2480556);
    if (i == 4) return mat3(1.8931234, -0.2057004, -0.0127057, -0.7808815, 1.3402575, -0.1521849, -0.1122419, -0.1345571, 1.1648906);
    if (i == 5) return mat3(1.6604910, -0.1245505, -0.0181508, -0.5876411, 1.1328999, -0.1005789, -0.0728499, -0.0083494, 1.1187297);
    if (i == 6) return mat3(1.6604910, -0.1245505, -0.0181508, -0.5876411, 1.1328999, -0.1005789, -0.0728499, -0.0083494, 1.1187297);
    if (i == 7) return mat3(1.6604910, -0.1245505, -0.0181508, -0.5876411, 1.1328999, -0.1005789, -0.0728499, -0.0083494, 1.1187297);
    if (i == 8) return mat3(1.6747231, -0.0980877, -0.0409671, -0.5797890, 1.3339837, -0.2429838, -0.0949341, -0.2358960, 1.2839509);
    if (i == 9) return mat3(1.6604910, -0.1245505, -0.0181508, -0.5876411, 1.1328999, -0.1005789, -0.0728499, -0.0083494, 1.1187297);
    return mat3(1.0);
}

vec3 compress_gamut(vec3 c) {                          // (ACES' Reference Gamut Compression: logcurves.compress_gamut)
    float a = max(c.r, max(c.g, c.b));
    float s = abs(a) > 1e-9 ? abs(a) : 1.0;
    vec3 d = a != 0.0 ? (vec3(a) - c) / s : vec3(0.0);
    vec3 thr = vec3(0.815, 0.803, 0.88), sc = vec3(0.3273019, 0.285938, 0.1468215);
    vec3 over = max((d - thr) / sc, vec3(0.0));
    vec3 cd = thr + sc * over / pow(vec3(1.0) + pow(over, vec3(1.2)), vec3(1.0 / 1.2));
    d = mix(d, cd, step(thr, d));
    return vec3(a) - d * s;
}

float shoulder(float x) {
    if (tone_map == 0) return clamp(x, 0.0, 1.0);
    float k = 0.18;                                    // (logcurves.SHOULDER: grey stays; t / (1 + t) above it)
    float t = max(x - k, 0.0) / (1.0 - k);
    return clamp(x <= k ? x : k + (1.0 - k) * t / (1.0 + t), 0.0, 1.0);
}

float encode_out(float x) {
    x = clamp(x, 0.0, 1.0);
    if (out_curve == 1) return x <= 0.0031308 ? 12.92 * x : 1.055 * pow(x, 1.0 / 2.4) - 0.055;
    if (out_curve == 2) return pow(x, 1.0 / 2.4);
    return x < 0.018 ? 4.5 * x : 1.099 * pow(x, 0.45) - 0.099;
}

vec4 effect(vec2 uv) {
    vec4 c = unpremultiply(src(uv));
    vec3 lin = vec3(decode(c.r), decode(c.g), decode(c.b));
    lin = gamut(camera) * lin * exp2(exposure);
    if (compress) lin = compress_gamut(lin);
    vec3 o = vec3(encode_out(shoulder(lin.r)), encode_out(shoulder(lin.g)), encode_out(shoulder(lin.b)));
    return premultiply(vec4(mix(c.rgb, o, amount), c.a));
}
