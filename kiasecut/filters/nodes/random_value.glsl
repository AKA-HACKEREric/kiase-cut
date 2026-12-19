// @filter 隨機值
// @category 輸入
// @description 節點用：照 Blender 的「隨機值」節點（Random Value）：用種子和 ID 算出一個在最小到最大之間的隨機數（整張同一個值）。同樣的種子和 ID 每一格都是同一個數；要它隨時間變，把「場景時間」接到種子。放在逐項區域／重複區域裡、ID 沒接線時，ID 就是第幾份／第幾次，每一份各自不同
// @param data_type menu 浮點 "浮點|整數|向量|布林" "資料型態"
// @param min_f float 0 -1000000 1000000 "最小"
// @param max_f float 1 -1000000 1000000 "最大"
// @param min_i int 0 -1000000 1000000 "最小"
// @param max_i int 100 -1000000 1000000 "最大"
// @param min_v vec3 0,0,0 -1000000 1000000 "最小"
// @param max_v vec3 1,1,1 -1000000 1000000 "最大"
// @param probability float 0.5 0 1 "機率"
// @param id int 0 -1000000 1000000 "ID"
// @param seed int 0 -1000000 1000000 "種子"
// @param salt int 0 0 2147483647 "區域"
// @show min_f data_type == 浮點
// @show max_f data_type == 浮點
// @show min_i data_type == 整數
// @show max_i data_type == 整數
// @show min_v data_type == 向量
// @show max_v data_type == 向量
// @show probability data_type == 布林
// @show salt salt == -1
// @output - "數值"
// @output int "整數"
// @output vector "向量"
// @output bool "布林"
// @show out data_type == 浮點
// @show int data_type == 整數
// @show vector data_type == 向量
// @show bool data_type == 布林
// @socket out - float
// @socket out int int
// @socket out vector vector
// @socket out bool bool

// Reimplementation of Blender's Random Value node (geometry nodes, node_geo_random_value.cc): the same hash (BLI_hash.h's
// Jenkins lookup3 "final") of the seed and the ID, so the same seed and ID give Blender's number. salt: which copy of the
// enclosing zones this is (set by nodegraph/zones.py when a zone is unrolled; 0 outside one), mixed in as a third key.
// Blender: https://github.com/blender/blender
// SPDX-FileCopyrightText: Blender Authors (original, GPL-2.0-or-later); KiaseCut
// SPDX-License-Identifier: GPL-3.0-or-later

#define rot(x, k) (((x) << (k)) | ((x) >> (32 - (k))))
#define final(a, b, c) \
  { \
    c ^= b; c -= rot(b, 14); a ^= c; a -= rot(c, 11); b ^= a; b -= rot(a, 25); \
    c ^= b; c -= rot(b, 16); a ^= c; a -= rot(c, 4); b ^= a; b -= rot(a, 14); \
    c ^= b; c -= rot(b, 24); \
  }
uint hash2(uint kx, uint ky) {
    uint a, b, c;
    a = b = c = 0xdeadbeefu + (2u << 2u) + 13u;
    b += ky;
    a += kx;
    final(a, b, c);
    return c;
}
uint hash3(uint kx, uint ky, uint kz) {
    uint a, b, c;
    a = b = c = 0xdeadbeefu + (3u << 2u) + 13u;
    c += kz;
    b += ky;
    a += kx;
    final(a, b, c);
    return c;
}
#undef rot
#undef final

float h(int k) {                         // (Blender: noise::hash_to_float(seed, id[, k]); the whole numbers and 布林 hash (id, seed))
    uint s = uint(seed), i = uint(id);
    if (salt != 0) i = hash2(i, uint(salt));
    uint v = k == -1 ? hash2(s, i) : k == -2 ? hash2(i, s) : hash3(s, i, uint(k));
    return float(v) / float(0xFFFFFFFFu);
}

vec4 effect(vec2 uv) {
    float v;
    if (data_type == 0) {
        v = mix(min_f, max_f, h(-1));
    } else if (data_type == 1) {          // (Blender: floor(value * (max + 1 - min) + min), so max is reached)
        v = floor(h(-2) * float(max_i + 1 - min_i) + float(min_i));
    } else if (data_type == 2) {
        vec3 r = vec3(h(0), h(1), h(2));
        return vec4(mix(min_v, max_v, r), 1.0);
    } else {
        v = h(-2) <= probability ? 1.0 : 0.0;
    }
    return vec4(vec3(v), 1.0);
}
