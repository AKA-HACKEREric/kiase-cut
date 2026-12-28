// @filter 碎片
// @category 變形
// @description 把畫面切成條狀、格子或碎玻璃，每一片照同一組設定動起來（位移、往外推、旋轉、縮放、透明度），一片接一片錯開；「進度」打關鍵幀 0 → 100 就動完。做轉場時把它套在 A 或 B 上
// @particles 10000
// @param cut menu 條狀 "條狀|格子|碎玻璃" "切法"
// @param count int 12 1 100 "片數（每列）"
// @param angle float 0 -360 360 "條的角度（度）"
// @param jag float 0.8 0 1 "碎玻璃的不規則"
// @param amount float 0 0 100 "進度（%）"
// @enable angle cut == 條狀
// @enable jag cut == 碎玻璃
// @panel 順序
// @param order menu 依序 "依序|從點擴散|掃過|隨機" "一片接一片的順序"
// @param spread float 0.6 0 0.98 "錯開"
// @param jitter float 0 0 1 "順序打亂"
// @param reverse bool false "從最後一片開始"
// @param origin vec2 0.5,0.5 -1 2 "擴散中心"
// @param sweep float 0 -360 360 "掃過方向（度，0 往右）"
// @param ease menu 緩入緩出 "線性|緩入緩出|緩入|緩出" "緩動"
// @enable origin order == 從點擴散
// @enable sweep order == 掃過
// @panel 每一片到最後
// @param move vec2 0,0 -5000 5000 "位移（像素）"
// @param push float 0 -5000 5000 "往外推（像素）"
// @param turn float 0 -3600 3600 "旋轉（度）"
// @param size float 1 0 10 "縮放"
// @param fade float 1 0 1 "透明度"
// @param random float 0 0 1 "每片的隨機差異"
// @param seed float 0 0 100 "種子"
// @step 10 move push turn
// @px move push

// Piece i of the cut (piece()): its centre, half size and angle at rest. While the picture is whole a piece is drawn by
// effect() as part of it; once it has started moving (its own progress u > 0) effect() leaves its place empty and the
// piece is a particle - a quad that reads its own part of the picture (sprite()) - placed by the same settings for every
// piece, u later for each one in the order chosen. Nothing is kept between frames: any moment is drawn on its own.

const float TAU = 6.2831853;

float R(int i, float salt) {
    return rand(vec2(float(i) * 0.6180339 + seed * 3.7 + salt * 11.3, salt * 5.11 + 0.5));
}

int wanted() { return clamp(count, 1, 10000); }     // (no more than there are particles)

ivec2 grid_n() {                                    // columns, rows of the grid / the glass's seeds: about square cells
    // the most columns whose cells are no more than 10000, counted down from the first number that is surely too many
    // (c columns are at least c (c tall - 0.5) cells)
    float tall = resolution.y / resolution.x;
    int c = min(wanted(), int(min((0.5 + sqrt(0.25 + 40000.0 * tall)) / (2.0 * tall), 10000.0)) + 2);
    int r = max(1, int(floor(float(c) * resolution.y / resolution.x + 0.5)));
    while (c * r > 10000) { c = max(1, c - 1); r = max(1, int(floor(float(c) * resolution.y / resolution.x + 0.5))); }
    return ivec2(c, r);
}

int pieces_n() {
    if (cut == 0) return wanted();
    ivec2 g = grid_n();
    return g.x * g.y;
}

vec2 rot2(vec2 v, float a) {
    float c = cos(a), s = sin(a);
    return vec2(c * v.x - s * v.y, s * v.x + c * v.y);
}

float strip_a() { return radians(angle); }

// the strips' extent along their length (x) and across them (y), canvas px
vec2 strips_box() {
    float a = strip_a();
    return vec2(abs(resolution.x * cos(a)) + abs(resolution.y * sin(a)), abs(resolution.x * sin(a)) + abs(resolution.y * cos(a)));
}

vec2 seed_of(ivec2 cell) {                           // the glass's seed point of a grid cell, px
    ivec2 g = grid_n();
    vec2 cs = resolution / vec2(g);
    int i = cell.y * g.x + cell.x;
    vec2 j = vec2(R(i, 21.0), R(i, 22.0)) - 0.5;
    return (vec2(cell) + 0.5 + j * jag) * cs;
}

// piece i at rest: centre (px), half size (px), angle (radians)
void piece(int i, out vec2 home, out vec2 half_, out float a) {
    if (cut == 0) {
        a = strip_a();
        vec2 box = strips_box();
        float w = box.y / float(wanted());
        home = resolution * 0.5 + rot2(vec2(0.0, -box.y * 0.5 + (float(i) + 0.5) * w), a);
        half_ = vec2(box.x * 0.5, w * 0.5);
        return;
    }
    ivec2 g = grid_n();
    vec2 cs = resolution / vec2(g);
    ivec2 cell = ivec2(i % g.x, i / g.x);
    a = 0.0;
    if (cut == 1) {
        home = (vec2(cell) + 0.5) * cs;
        half_ = cs * 0.5;
    } else {
        home = seed_of(cell);
        half_ = vec2(max(cs.x, cs.y) * 1.5);        // (a glass piece lies within this of its seed)
    }
}

// the piece that holds pixel p (px)
int owner(vec2 p) {
    if (cut == 0) {
        vec2 box = strips_box();
        vec2 v = rot2(p - resolution * 0.5, -strip_a());
        float w = box.y / float(wanted());
        return clamp(int(floor((v.y + box.y * 0.5) / w)), 0, wanted() - 1);
    }
    ivec2 g = grid_n();
    vec2 cs = resolution / vec2(g);
    ivec2 c = clamp(ivec2(floor(p / cs)), ivec2(0), g - 1);
    if (cut == 1) return c.y * g.x + c.x;
    int best = c.y * g.x + c.x;
    float bd = 1e20;
    for (int y = -2; y <= 2; y++) {
        for (int x = -2; x <= 2; x++) {
            ivec2 n = c + ivec2(x, y);
            if (n.x < 0 || n.y < 0 || n.x >= g.x || n.y >= g.y) continue;
            vec2 d = seed_of(n) - p;
            float dd = dot(d, d);
            if (dd < bd) { bd = dd; best = n.y * g.x + n.x; }
        }
    }
    return best;
}

// 0 - 1: where piece i comes in the order
float place(int i) {
    int n = pieces_n();
    vec2 home, h; float a;
    piece(i, home, h, a);
    float asp = resolution.x / resolution.y;
    vec2 d = (home / resolution - 0.5) * vec2(asp, 1.0);
    float f;
    if (order == 0) {
        f = n > 1 ? float(i) / float(n - 1) : 0.0;
    } else if (order == 1) {
        vec2 o = (frame_uv(origin) - 0.5) * vec2(asp, 1.0);      // (on a clip: a point of its own frame)
        float far_ = max(max(length(vec2(-0.5 * asp, -0.5) - o), length(vec2(0.5 * asp, -0.5) - o)),
                         max(length(vec2(-0.5 * asp, 0.5) - o), length(vec2(0.5 * asp, 0.5) - o)));
        f = clamp(length(d - o) / max(far_, 1e-4), 0.0, 1.0);
    } else if (order == 2) {
        vec2 dir = vec2(cos(radians(sweep)), sin(radians(sweep)));
        float reach = 0.5 * (abs(dir.x) * asp + abs(dir.y));
        f = clamp(0.5 + dot(d, dir) / (2.0 * max(reach, 1e-4)), 0.0, 1.0);
    } else {
        f = R(i, 1.0);
    }
    f = mix(f, R(i, 1.0), jitter);
    return reverse ? 1.0 - f : f;
}

float eased(float u) {
    if (ease == 1) return u * u * (3.0 - 2.0 * u);
    if (ease == 2) return u * u;
    if (ease == 3) return 1.0 - (1.0 - u) * (1.0 - u);
    return u;
}

// piece i's own progress, 0 (at rest) - 1 (at the end)
float own(int i) {
    float s = clamp(spread, 0.0, 0.98);
    return eased(clamp((clamp(amount, 0.0, 100.0) / 100.0 - place(i) * s) / (1.0 - s), 0.0, 1.0));
}

vec4 effect(vec2 uv) {
    return own(owner(uv * resolution)) > 0.0 ? vec4(0.0) : src(uv);
}

bool particle(int i, out Particle p) {
    if (i >= pieces_n()) return false;
    float u = own(i);
    if (u <= 0.0) return false;
    vec2 home, h; float a;
    piece(i, home, h, a);
    float k = random;
    vec2 out_ = home - frame_uv(origin) * resolution;
    out_ = length(out_) > 0.5 ? normalize(out_) : vec2(0.0, -1.0);
    vec2 jit = (vec2(R(i, 2.0), R(i, 3.0)) * 2.0 - 1.0) * k;
    vec2 off = (move * (1.0 + jit) + out_ * push * (1.0 + k * (R(i, 4.0) * 2.0 - 1.0))) * u;
    float spin = radians(turn) * u * (1.0 + k * (R(i, 5.0) * 2.0 - 1.0));
    float sc = mix(1.0, size * (1.0 + 0.5 * k * (R(i, 6.0) * 2.0 - 1.0)), u);
    p.pos = home + off;
    p.size = h * 1.005 * max(sc, 0.0);           // (a hair over: no seams between pieces that move together)
    p.rot = a + spin;
    p.color = vec4(1.0, 1.0, 1.0, clamp(mix(1.0, fade, u), 0.0, 1.0));
    p.data = vec4(float(i), 0.0, 0.0, 0.0);
    return true;
}

// the piece's own part of the picture (a glass piece: only what is nearest its seed)
vec4 sprite(vec2 q, vec4 color, vec4 data) {
    int i = int(data.x + 0.5);
    vec2 home, h; float a;
    piece(i, home, h, a);
    vec2 at = home + rot2(q * h, a);
    if (cut == 2 && owner(at) != i) return vec4(0.0);
    if (cut != 2 && (at.x < 0.0 || at.y < 0.0 || at.x > resolution.x || at.y > resolution.y)) return vec4(0.0);
    return src(at / resolution) * color.a;
}
