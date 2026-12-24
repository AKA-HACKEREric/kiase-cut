/* OBS 物件: OBS's own sources (a camera, a game, a window...) for KiaseLive's scenes to show. Once a frame each source that any helper or
 * editor asks for is drawn into a texture that other programs can open, however many ask; the readers are told a frame later, when the
 * graphics card is done with it. Nothing goes through the computer's memory: on a slow bus a 1080p picture takes 4 ms each way. Only for a
 * reader that cannot open the textures (another graphics card, no OpenGL) it is read back into shared memory (feeds.h). Nobody asks:
 * nothing is drawn, and the source is not kept awake. Without Direct3D 11 (Linux) there are no such textures yet: always through memory.
 *
 * All of it runs on OBS's graphics thread, in its tick. Readers are never waited for.
 *
 * Copyright (C) 2026 KIASENOLO. GPL-3.0 (LICENSE); built against OBS Studio's libobs (GPL-2.0-or-later). */
#define COBJMACROS
#include "plat.h"
#ifdef _WIN32
#include <d3d11.h>
#endif
#include <obs-module.h>
#include <obs-frontend-api.h>
#include <util/platform.h>
#include "feeds.h"

#define say(level, format, ...) blog(level, "[KiaseLive] " format, ##__VA_ARGS__)

#define DEAD_NS 3000000000ull   /* a reader whose beat stood still this long is gone */
#define LINGER_NS 2000000000ull /* a source nobody asks for any more is let go after this (another scene may want it right away) */
#define LOOK_NS 1000000000ull   /* how often the list is made, and a source that is not there looked for */
#define STAT_FRAMES 600

struct feed {
	bool used;
	struct klo_want what;
	uint64_t wanted; /* when it was asked for last */
	uint64_t looked;
	obs_weak_source_t *source;
	struct plat_mem map;
	struct klo_pictures *out;
	uint32_t serial, max_w, max_h;
	gs_texrender_t *render;
	gs_texture_t *tex[KLO_SLOTS]; /* what the slots of out are in */
	gs_stagesurf_t *stage[KLO_SLOTS];
	uint32_t width, height, ring;
	void *done; /* Direct3D 11: asked whether the graphics card has drawn it (ID3D11Query) */
	bool under_way, staged, pixels;
	uint64_t frame; /* the one told last */
	bool empty; /* told that it shows nothing */
	bool active;
	uint32_t n, longest;
	uint64_t total;
};

/* OBS multiplies by the alpha with light as it is (linear), KiaseCut - like the web - with the values as they are written (sRGB): a half
 * transparent red would come out too bright. */
static const char *TO_SRGB_ALPHA =
	"uniform float4x4 ViewProj;"
	"uniform texture2d image;"
	"sampler_state near { Filter = Point; AddressU = Clamp; AddressV = Clamp; };"
	"struct V { float4 pos : POSITION; float2 uv : TEXCOORD0; };"
	"V vs(V v) { V o; o.pos = mul(float4(v.pos.xyz, 1.0), ViewProj); o.uv = v.uv; return o; }"
	"float up(float u) { return (u <= 0.0031308) ? (12.92 * u) : (1.055 * pow(u, 1.0 / 2.4) - 0.055); }"
	"float4 ps(V v) : TARGET {"
	"	float4 c = image.Sample(near, v.uv);"
	"	float3 s = saturate(c.rgb / max(c.a, 0.0001));"
	"	return float4(float3(up(s.r), up(s.g), up(s.b)) * c.a, c.a); }"
	"technique Draw { pass { vertex_shader = vs(v); pixel_shader = ps(v); } }";

static gs_effect_t *to_srgb;
static bool no_effect;
static struct plat_mem board_map;
static struct klo_board *board;
static struct feed feeds[KLO_FEEDS];
static uint32_t beats[KLO_CLIENTS], serial, rings;
static uint64_t lived[KLO_CLIENTS], listed;

static bool is_live(obs_source_t *source)
{
	const char *id = obs_source_get_unversioned_id(source);
	return id && strcmp(id, "kiaselive_source") == 0;
}

/* ---- the list of what there is --------------------------------------------------------------------------------------- */

static void add_source(obs_data_array_t *out, obs_source_t *source, bool scene)
{
	if (is_live(source) || !(obs_source_get_output_flags(source) & OBS_SOURCE_VIDEO) || obs_source_removed(source))
		return;
	obs_data_t *one = obs_data_create();
	const char *type = scene ? "" : obs_source_get_display_name(obs_source_get_id(source));
	obs_data_set_string(one, "uuid", obs_source_get_uuid(source));
	obs_data_set_string(one, "name", obs_source_get_name(source));
	obs_data_set_string(one, "type", type ? type : "");
	obs_data_set_bool(one, "scene", scene);
	obs_data_set_int(one, "width", obs_source_get_width(source));
	obs_data_set_int(one, "height", obs_source_get_height(source));
	obs_data_array_push_back(out, one);
	obs_data_release(one);
}

static bool each_input(void *param, obs_source_t *source)
{
	add_source(param, source, false);
	return true;
}

static bool each_scene(void *param, obs_source_t *source)
{
	add_source(param, source, true);
	return true;
}

static void write_list(void)
{
	obs_data_t *all = obs_data_create();
	obs_data_array_t *sources = obs_data_array_create();
	obs_enum_sources(each_input, sources);
	obs_enum_scenes(each_scene, sources);
	obs_data_set_array(all, "sources", sources);
	const char *json = obs_data_get_json(all);
	const size_t n = json ? strlen(json) : 0;
	if (n && n < KLO_LIST && (board->list_bytes != n || memcmp(board->list, json, n) != 0)) {
		bump32(&board->list_seq);
		memcpy(board->list, json, n + 1);
		board->list_bytes = (uint32_t)n;
		bump32(&board->list_seq);
	}
	obs_data_array_release(sources);
	obs_data_release(all);
}

/* ---- one source -------------------------------------------------------------------------------------------------------- */

static void tell_entry(int i)
{
	struct klo_feed *e = &board->feed[i];
	bump32(&e->seq);
	e->serial = feeds[i].used ? feeds[i].serial : 0;
	if (feeds[i].used)
		e->what = feeds[i].what;
	else
		memset(&e->what, 0, sizeof(e->what));
	bump32(&e->seq);
}

static void let_go(struct feed *f)
{
	obs_source_t *source = obs_weak_source_get_source(f->source);
	if (source) {
		if (f->active)
			obs_source_dec_active(source);
		else
			obs_source_dec_showing(source);
		obs_source_release(source);
	}
	obs_weak_source_release(f->source);
	f->source = NULL;
}

/* ---- Direct3D 11: textures other programs can open, and whether the graphics card is done with one ------------------------ */

#ifdef _WIN32
#define SHARED GS_SHARED_TEX

static ID3D11DeviceContext *d3d_context(void)
{
	ID3D11DeviceContext *context = NULL;
	if (gs_get_device_type() == GS_DEVICE_DIRECT3D_11)
		ID3D11Device_GetImmediateContext((ID3D11Device *)gs_get_device_obj(), &context);
	return context;
}

static void d3d_release(ID3D11DeviceContext *d3d)
{
	if (d3d)
		ID3D11DeviceContext_Release(d3d);
}

static void query_make(struct feed *f)
{
	if (gs_get_device_type() == GS_DEVICE_DIRECT3D_11) {
		const D3D11_QUERY_DESC query = {.Query = D3D11_QUERY_EVENT};
		ID3D11Device_CreateQuery((ID3D11Device *)gs_get_device_obj(), &query, (ID3D11Query **)&f->done);
	}
}

static void query_drop(struct feed *f)
{
	if (f->done)
		ID3D11Query_Release((ID3D11Query *)f->done);
	f->done = NULL;
}

/* The picture under way is not drawn yet. */
static bool query_behind(struct feed *f, ID3D11DeviceContext *d3d)
{
	return f->done && d3d && ID3D11DeviceContext_GetData(d3d, (ID3D11Asynchronous *)f->done, NULL, 0, 0) == S_FALSE;
}

static void query_end(struct feed *f, ID3D11DeviceContext *d3d)
{
	if (f->done && d3d)
		ID3D11DeviceContext_End(d3d, (ID3D11Asynchronous *)f->done);
}

static uint64_t shared_handle(struct feed *f, int n)
{
	return f->done ? gs_texture_get_shared_handle(f->tex[n]) : 0; /* (without Direct3D 11: only in memory) */
}
#else
#define SHARED 0
typedef void ID3D11DeviceContext;

static ID3D11DeviceContext *d3d_context(void)
{
	return NULL;
}

static void d3d_release(ID3D11DeviceContext *d3d)
{
	UNUSED_PARAMETER(d3d);
}

static void query_make(struct feed *f)
{
	UNUSED_PARAMETER(f);
}

static void query_drop(struct feed *f)
{
	UNUSED_PARAMETER(f);
}

static bool query_behind(struct feed *f, ID3D11DeviceContext *d3d)
{
	UNUSED_PARAMETER(f);
	UNUSED_PARAMETER(d3d);
	return false;
}

static void query_end(struct feed *f, ID3D11DeviceContext *d3d)
{
	UNUSED_PARAMETER(f);
	UNUSED_PARAMETER(d3d);
}

static uint64_t shared_handle(struct feed *f, int n)
{
	UNUSED_PARAMETER(f);
	UNUSED_PARAMETER(n);
	return 0;
}
#endif

/* (in the graphics context) */
static void drop_graphics(struct feed *f)
{
	for (int i = 0; i < KLO_SLOTS; i++) {
		gs_stagesurface_destroy(f->stage[i]);
		f->stage[i] = NULL;
		gs_texture_destroy(f->tex[i]); /* (a reader that has it open keeps it) */
		f->tex[i] = NULL;
	}
	query_drop(f);
	f->under_way = false;
	f->width = f->height = 0;
}

static void end_feed(int i)
{
	struct feed *f = &feeds[i];
	if (!f->used)
		return;
	say(LOG_INFO, "'%s' is not shown in a KiaseLive scene any more", f->what.name);
	let_go(f);
	drop_graphics(f);
	gs_texrender_destroy(f->render);
	plat_mem_end(&f->map);
	memset(f, 0, sizeof(*f));
	tell_entry(i);
}

static bool begin_feed(int i, const struct klo_want *what, uint64_t now, uint32_t width, uint32_t height)
{
	struct feed *f = &feeds[i];
	const uint64_t bytes = (uint64_t)width * height * 4, size = KLO_PIXELS + KLO_SLOTS * bytes;
	char name[PLAT_NAME];
	memset(f, 0, sizeof(*f));
	f->serial = ++serial;
	snprintf(name, PLAT_NAME, "KiaseLive-%lu-feed-%u", plat_id(), f->serial);
	f->out = plat_mem_make(&f->map, name, size);
	if (!f->out) {
		say(LOG_ERROR, "no shared memory of %llu bytes for '%s' (error %lu)", (unsigned long long)size, what->name, plat_error());
		memset(f, 0, sizeof(*f));
		return false;
	}
	f->out->magic = KLO_MAGIC;
	f->out->version = KLO_VERSION;
	f->out->slots = KLO_SLOTS;
	f->out->slot_bytes = (uint32_t)bytes;
	f->max_w = width;
	f->max_h = height;
	f->what = *what;
	f->wanted = now;
	f->render = gs_texrender_create(GS_RGBA, GS_ZS_NONE);
	f->used = true;
	tell_entry(i);
	say(LOG_INFO, "'%s' is shown in a KiaseLive scene", what->name);
	return true;
}

/* The next slot told of: the picture that was under way, or (width 0) that there is nothing to see. */
static void hand_over(struct feed *f, uint32_t width, uint32_t height)
{
	const int n = ++f->frame % KLO_SLOTS;
	struct klo_slot *s = &f->out->slot[n];
	uint8_t *to = (uint8_t *)f->out + KLO_PIXELS + n * (size_t)f->out->slot_bytes, *pixels;
	const uint32_t row = width * 4;
	uint32_t line;
	bump64(&s->seq);
	s->pixels = 0;
	if (width && f->staged && gs_stagesurface_map(f->stage[n], &pixels, &line)) {
		for (uint32_t y = 0; y < height; y++)
			memcpy(to + (size_t)y * row, pixels + (size_t)y * line, row);
		gs_stagesurface_unmap(f->stage[n]);
		s->pixels = 1;
	}
	s->width = width;
	s->height = height;
	s->handle = width ? shared_handle(f, n) : 0;
	s->ring = f->ring;
	s->frame = f->frame;
	bump64(&s->seq);
	f->empty = !width;
	f->under_way = false;
}

static obs_source_t *find_source(struct feed *f, uint64_t now)
{
	obs_source_t *source = obs_weak_source_get_source(f->source);
	if (source && !obs_source_removed(source))
		return source;
	if (source || f->source) {
		obs_source_release(source);
		let_go(f);
	}
	if (now - f->looked < LOOK_NS)
		return NULL;
	f->looked = now;
	source = *f->what.uuid ? obs_get_source_by_uuid(f->what.uuid) : NULL;
	if (!source && *f->what.name) /* (a scene brought from another computer, or a source made again) */
		source = obs_get_source_by_name(f->what.name);
	if (source && (is_live(source) || obs_source_removed(source))) {
		obs_source_release(source);
		source = NULL;
	}
	if (source) {
		f->source = obs_source_get_weak_source(source);
		/* one that is in no scene shown would sleep: a video file only plays while it is on air */
		f->active = (obs_source_get_output_flags(source) & OBS_SOURCE_CONTROLLABLE_MEDIA) != 0;
		if (f->active)
			obs_source_inc_active(source);
		else
			obs_source_inc_showing(source);
	}
	return source;
}

/* f's picture as KiaseCut has its own (TO_SRGB_ALPHA), into the texture `to`. */
static bool with_srgb_alpha(struct feed *f, gs_texture_t *to)
{
	gs_texture_t *tex = gs_texrender_get_texture(f->render);
	if (!to_srgb && !no_effect) {
		char *error = NULL;
		to_srgb = gs_effect_create(TO_SRGB_ALPHA, "kiaselive_alpha.effect", &error);
		if (!to_srgb) {
			say(LOG_ERROR, "the effect for OBS's sources: %s", error ? error : "?");
			no_effect = true;
		}
		bfree(error);
	}
	if (!to_srgb || !tex)
		return false;
	gs_texture_t *target = gs_get_render_target();
	gs_zstencil_t *depth = gs_get_zstencil_target();
	const enum gs_color_space space = gs_get_color_space();
	const bool previous = gs_framebuffer_srgb_enabled();
	gs_viewport_push();
	gs_projection_push();
	gs_blend_state_push();
	gs_set_render_target_with_color_space(to, NULL, GS_CS_SRGB);
	gs_enable_framebuffer_srgb(false);
	gs_set_viewport(0, 0, f->width, f->height);
	gs_ortho(0.0f, (float)f->width, 0.0f, (float)f->height, -100.0f, 100.0f);
	gs_blend_function(GS_BLEND_ONE, GS_BLEND_ZERO);
	gs_effect_set_texture_srgb(gs_effect_get_param_by_name(to_srgb, "image"), tex);
	while (gs_effect_loop(to_srgb, "Draw"))
		gs_draw_sprite(tex, 0, f->width, f->height);
	gs_set_render_target_with_color_space(target, depth, space);
	gs_enable_framebuffer_srgb(previous);
	gs_blend_state_pop();
	gs_projection_pop();
	gs_viewport_pop();
	return true;
}

static bool make_textures(struct feed *f, uint32_t width, uint32_t height)
{
	drop_graphics(f);
	f->width = width;
	f->height = height;
	f->ring = ++rings;
	for (int i = 0; i < KLO_SLOTS; i++) { /* (GS_RGBA has no type of its own: OpenGL would not open it) */
		f->tex[i] = gs_texture_create(width, height, GS_RGBA_UNORM, 1, NULL, GS_RENDER_TARGET | SHARED);
		if (!f->tex[i])
			return false;
	}
	query_make(f);
	return true;
}

/* The last frame's picture told of, this frame's drawn (in the graphics context). */
static void draw_feed(struct feed *f, uint64_t now, ID3D11DeviceContext *d3d)
{
	const uint64_t t = os_gettime_ns();
	obs_source_t *source = find_source(f, now);
	const uint32_t w = source ? obs_source_get_width(source) : 0, h = source ? obs_source_get_height(source) : 0;
	if (!w || !h) {
		if (!f->empty)
			hand_over(f, 0, 0);
		drop_graphics(f);
		obs_source_release(source);
		return;
	}
	if (f->under_way && query_behind(f, d3d)) {
		obs_source_release(source); /* the graphics card is behind: this frame is left out */
		return;
	}
	if (f->under_way)
		hand_over(f, f->width, f->height);

	double k = 1.0; /* (no larger than OBS's canvas) */
	if (w > f->max_w || h > f->max_h)
		k = min((double)f->max_w / w, (double)f->max_h / h);
	const uint32_t cx = max(1, min(f->max_w, (uint32_t)(w * k + 0.5))), cy = max(1, min(f->max_h, (uint32_t)(h * k + 0.5)));
	if ((f->width != cx || f->height != cy) && !make_textures(f, cx, cy)) {
		drop_graphics(f);
		obs_source_release(source);
		return;
	}
	const int n = (f->frame + 1) % KLO_SLOTS;
	gs_texrender_reset(f->render);
	if (gs_texrender_begin_with_color_space(f->render, cx, cy, GS_CS_SRGB)) {
		struct vec4 none;
		vec4_zero(&none);
		gs_clear(GS_CLEAR_COLOR, &none, 0.0f, 0);
		gs_ortho(0.0f, (float)w, 0.0f, (float)h, -100.0f, 100.0f);
		gs_blend_state_push();
		gs_blend_function(GS_BLEND_ONE, GS_BLEND_ZERO);
		obs_source_video_render(source);
		gs_blend_state_pop();
		gs_texrender_end(f->render);
		f->under_way = with_srgb_alpha(f, f->tex[n]);
	}
	f->staged = f->under_way && (f->pixels || !f->done);
	if (f->staged && !f->stage[n])
		f->stage[n] = gs_stagesurface_create(cx, cy, GS_RGBA_UNORM);
	f->staged = f->staged && f->stage[n];
	if (f->staged)
		gs_stage_texture(f->stage[n], f->tex[n]);
	if (f->under_way)
		query_end(f, d3d);
	obs_source_release(source);

	const uint32_t us = (uint32_t)((os_gettime_ns() - t) / 1000);
	f->total += us;
	f->longest = max(f->longest, us);
	if (++f->n == STAT_FRAMES) {
		say(LOG_INFO, "'%s' (%ux%u) for KiaseLive scenes: %u frames, %llu us each, longest %u us%s", f->what.name, cx, cy, f->n,
		    (unsigned long long)(f->total / f->n), f->longest, f->staged ? ", through memory" : "");
		f->n = f->longest = 0;
		f->total = 0;
	}
}

/* ---- every frame ------------------------------------------------------------------------------------------------------- */

static void want(const struct klo_want *what, bool pixels, uint64_t now, uint32_t width, uint32_t height)
{
	int spare = -1;
	for (int i = 0; i < KLO_FEEDS; i++) {
		struct feed *f = &feeds[i];
		if (f->used && strcmp(f->what.uuid, what->uuid) == 0 && strcmp(f->what.name, what->name) == 0) {
			f->wanted = now;
			f->pixels = f->pixels || pixels;
			return;
		}
		if (!f->used && spare < 0)
			spare = i;
	}
	if (spare >= 0 && begin_feed(spare, what, now, width, height))
		feeds[spare].pixels = pixels;
}

static void on_tick(void *unused, float seconds)
{
	UNUSED_PARAMETER(unused);
	UNUSED_PARAMETER(seconds);
	const uint64_t now = os_gettime_ns();
	struct obs_video_info ovi;
	bool any = false, lists = false;
	for (int i = 0; i < KLO_FEEDS; i++)
		feeds[i].pixels = false;

	for (int i = 0; i < KLO_CLIENTS; i++) {
		struct klo_client *c = &board->client[i];
		if (!c->pid) {
			lived[i] = 0;
			continue;
		}
		if (c->beat != beats[i]) {
			beats[i] = c->beat;
			lived[i] = now;
		}
		if (!lived[i] || now - lived[i] > DEAD_NS)
			continue;
		lists = lists || c->lists;
		const uint32_t seq = c->seq;
		if (seq & 1)
			continue; /* (its wants are kept a while: LINGER_NS) */
		struct klo_want wants[KLO_WANTS];
		memcpy(wants, c->want, sizeof(wants));
		if (c->seq != seq)
			continue;
		for (int k = 0; k < KLO_WANTS; k++) {
			wants[k].uuid[sizeof(wants[k].uuid) - 1] = wants[k].name[sizeof(wants[k].name) - 1] = 0;
			if ((!*wants[k].uuid && !*wants[k].name) || !obs_get_video_info(&ovi))
				continue;
			obs_enter_graphics();
			want(&wants[k], c->pixels != 0, now, ovi.base_width, ovi.base_height);
			obs_leave_graphics();
		}
	}
	if (lists && now - listed >= LOOK_NS) {
		listed = now;
		write_list();
	}

	for (int i = 0; i < KLO_FEEDS; i++)
		any = any || feeds[i].used;
	if (!any || !obs_get_video_info(&ovi))
		return;
	obs_enter_graphics();
	ID3D11DeviceContext *d3d = d3d_context();
	for (int i = 0; i < KLO_FEEDS; i++) {
		struct feed *f = &feeds[i];
		if (!f->used)
			continue;
		if (now - f->wanted > LINGER_NS || f->max_w != ovi.base_width || f->max_h != ovi.base_height)
			end_feed(i); /* (another canvas: made anew for it by who still asks) */
		else
			draw_feed(f, now, d3d);
	}
	gs_flush();
	d3d_release(d3d);
	obs_leave_graphics();
}

void feeds_start(void)
{
	char name[PLAT_NAME];
	snprintf(name, PLAT_NAME, "KiaseLive-%lu-obs", plat_id());
	board = plat_mem_make(&board_map, name, sizeof(struct klo_board));
	if (!board) {
		say(LOG_ERROR, "no shared memory for OBS's sources (error %lu)", plat_error());
		return;
	}
	memset(board, 0, sizeof(*board)); /* (Windows gives it empty) */
	board->version = KLO_VERSION;
	board->magic = KLO_MAGIC;
	obs_add_tick_callback(on_tick, NULL);
}

void feeds_stop(void)
{
	if (!board)
		return;
	obs_remove_tick_callback(on_tick, NULL);
	obs_enter_graphics();
	for (int i = 0; i < KLO_FEEDS; i++)
		end_feed(i);
	gs_effect_destroy(to_srgb);
	to_srgb = NULL;
	obs_leave_graphics();
	board = NULL;
	plat_mem_end(&board_map);
}
