/* KiaseLive's OBS plugin: a source that shows the pictures a hidden helper program (kiaselive/helper.py) draws.
 *
 * It only shows. The graphics thread never waits for the helper: it says which frame it will want, takes the newest whole
 * picture there is, and keeps the last one when there is none (the helper is slow, ended or was killed). A thread per source
 * starts the helper, and starts it again when it ends by itself or hangs.
 *
 * What it shows is a scene of a KiaseLive project (kiaselive/scenes.py), which the user makes in KiaseLive's editor
 * (kiaselive/editor.py): a program too, opened from the source's properties and when a source is added.
 *
 * Copyright (C) 2026 KIASENOLO. GPL-3.0 (LICENSE); built against OBS Studio's libobs (GPL-2.0-or-later). */
#include "plat.h"
#include <stddef.h>
#include <obs-module.h>
#include <obs-frontend-api.h>
#include <util/platform.h>
#include <util/dstr.h>
#include "wire.h"
#include "feeds.h"

OBS_DECLARE_MODULE()
OBS_MODULE_USE_DEFAULT_LOCALE("kiaselive", "en-US")

#define T_(s) obs_module_text(s)
#define say(level, format, ...) blog(level, "[KiaseLive] " format, ##__VA_ARGS__)

#define HANG_MS 10000    /* a helper asked for frames that shows no sign of life for this long is ended */
#define STARTING_MS 120000 /* (reading a big project and its first frames may take a while) */
#define HELPER_FAILED 3  /* its exit code when starting it again would not help (helper.py) */
#define STAT_BUCKETS 200 /* of 50 us */
/* Used in turn, so that the driver need not make another while the GPU draws from one. The memory each is written through is mapped when
 * it is made and touched by the watching thread: its first writing takes Windows 17 ms a picture, which was OBS's graphics thread
 * waiting (two frames lost at 100 fps each time a source appeared). */
#define TEXTURES 4
#define STAT_FRAMES 600  /* told in the log every so many frames */

struct live {
	obs_source_t *source;
	uint32_t width, height;
	bool restart; /* from the beginning each time it is shown */

	struct plat_mem map;
	struct plat_wake wake; /* tells the helper that another frame is wanted */
	struct klv_header *head;
	struct plat_lock hold; /* head is not taken away while OBS's window reads its message */
	char map_name[PLAT_NAME], event_name[PLAT_NAME];
	long serial; /* the number in them */

	struct plat_thread thread;
	struct plat_flag stop;
	bool watched; /* wake, stop and thread are there */
	char *home;

	/* graphics thread only */
	gs_texture_t *tex[TEXTURES]; /* used in turn */
	int on;                      /* the one shown */
	uint8_t *mapped[TEXTURES];   /* since it was made, until its first picture */
	uint32_t line[TEXTURES];
	volatile long touched;       /* the watching thread is done with them */
	uint64_t t0; /* the video time of frame 0 */
	int64_t now, shown;
	bool begin;
	bool ticked; /* a new frame: its picture is not looked for yet */

	/* what is told in the log */
	uint64_t ticks, fresh, held, blank, torn;
	uint32_t up_hist[STAT_BUCKETS], up_max;
};

static volatile long serial;
static volatile uint32_t air = KLV_OFF_AIR; /* whether OBS is streaming or recording: told to every helper (wire.h) */

#define now_ms() (os_gettime_ns() / 1000000)

static int64_t frame_now(struct live *s)
{
	uint64_t t = obs_get_video_frame_time(), step = obs_get_frame_interval_ns();
	if (!s->t0 || t < s->t0 || !step)
		s->t0 = t;
	return step ? (int64_t)((t - s->t0 + step / 2) / step) : 0;
}

/* ---- the helper ------------------------------------------------------------------------------------------------ */

static bool start_helper(struct live *s, struct plat_proc *proc)
{
	char *folder = obs_module_config_path("");
	os_mkdirs(folder);
	char *full = os_get_abs_path_ptr(folder); /* (a portable OBS gives one relative to its own program) */
	struct dstr log = {0};
	dstr_printf(&log, "%s/helper.log", full ? full : folder);
	bfree(full);
	bfree(folder);
	char parent[32];
	snprintf(parent, sizeof(parent), "%lu", plat_id());
	const char *args[] = {"-m", "kiaselive.helper", "--map", s->map_name, "--event", s->event_name,
			      "--parent", parent, "--log", log.array, NULL};
	const bool ok = plat_proc_start(proc, s->home, args, &s->wake);
	dstr_free(&log);
	if (ok)
		say(LOG_INFO, "helper started (pid %lu)", proc->id);
	else
		say(LOG_ERROR, "could not start the helper in '%s' (error %lu)", s->home, proc->error);
	return ok;
}

static void watch(void *data)
{
	struct live *s = data;
	struct klv_header *h = s->head;
	uint32_t pause = 1000;

	/* every page read once here: the first read of a picture's pages cost the graphics thread 1.9 ms */
	volatile uint8_t sum = 0;
	for (size_t i = 0, n = KLV_PIXELS + (size_t)KLV_SLOTS * h->slot_bytes; i < n; i += 4096)
		sum += ((const uint8_t *)h)[i];
	(void)sum;
	/* and every page of the textures' memory written once (see TEXTURES) */
	for (int i = 0; i < TEXTURES && !plat_flag_wait(&s->stop, 0); i++)
		for (size_t at = 0, n = s->mapped[i] ? (size_t)s->line[i] * s->height : 0; at < n; at += 4096)
			((volatile uint8_t *)s->mapped[i])[at] = 0;
	plat_set(&s->touched, 1);

	while (!plat_flag_wait(&s->stop, 0)) {
		struct plat_proc proc = {0};
		h->state = KLV_STARTING;
		const bool started = start_helper(s, &proc);
		uint64_t born = now_ms(), alive = born, beat = h->beat;
		uint32_t state = KLV_STARTING;
		unsigned long code = 0;
		bool ended = !started, stopped = false;

		while (!ended) {
			const int got = plat_proc_wait(&proc, &s->stop, 1000, &code);
			uint64_t t = now_ms();
			if (got == PLAT_STOPPED) {
				stopped = ended = true;
			} else if (got == PLAT_ENDED) {
				ended = true;
			} else if (h->beat != beat) {
				beat = h->beat;
				alive = t;
			} else if (t - alive > (h->state == KLV_READY ? HANG_MS : STARTING_MS)) {
				say(LOG_WARNING, "the helper hangs: ending it");
				ended = true;
			}
			if (h->state != state) {
				state = h->state;
				if (state == KLV_READY)
					say(LOG_INFO, "helper ready after %.1f s", (t - born) / 1000.0);
			}
		}
		plat_proc_end(&proc);
		if (stopped)
			break;
		if (code == HELPER_FAILED) {
			say(LOG_ERROR, "the helper gave up: %.500s", h->message);
			break;
		}
		h->state = KLV_STARTING;
		if (now_ms() - born > 30000)
			pause = 1000;
		say(LOG_WARNING, "the helper ended (code %lu): starting it again in %u ms", code, pause);
		if (plat_flag_wait(&s->stop, pause))
			break;
		pause = min(pause * 2, 30000);
	}
}

static void tell(struct live *s)
{
	if (!s->ticks)
		return;
	uint64_t n = 0, seen = 0;
	uint32_t p99 = 0;
	for (int i = 0; i < STAT_BUCKETS; i++)
		n += s->up_hist[i];
	for (int i = 0; i < STAT_BUCKETS && seen * 100 < n * 99; i++) {
		seen += s->up_hist[i];
		p99 = (i + 1) * 50;
	}
	say(LOG_INFO,
	    "'%s': %llu frames shown: %llu new, %llu held, %llu empty, %llu read again; helper drew %llu, skipped %llu; "
	    "upload p99 <= %u us, longest %u us",
	    obs_source_get_name(s->source), (unsigned long long)s->ticks, (unsigned long long)s->fresh, (unsigned long long)s->held,
	    (unsigned long long)s->blank, (unsigned long long)s->torn, (unsigned long long)(s->head ? s->head->drawn : 0),
	    (unsigned long long)(s->head ? s->head->skipped : 0), p99, s->up_max);
	s->ticks = s->fresh = s->held = s->blank = s->torn = 0;
	s->up_max = 0;
	memset(s->up_hist, 0, sizeof(s->up_hist));
}

static void end_helper(struct live *s)
{
	if (s->watched) {
		plat_flag_set(&s->stop);
		plat_thread_join(&s->thread);
	}
	tell(s);
	plat_lock(&s->hold);
	s->head = NULL;
	plat_mem_end(&s->map);
	plat_unlock(&s->hold);
	if (s->watched) {
		plat_wake_end(&s->wake);
		plat_flag_end(&s->stop);
	}
	s->watched = false;
}

static void drop_textures(struct live *s)
{
	obs_enter_graphics();
	for (int i = 0; i < TEXTURES; i++) {
		if (s->mapped[i])
			gs_texture_unmap(s->tex[i]);
		s->mapped[i] = NULL;
		gs_texture_destroy(s->tex[i]);
		s->tex[i] = NULL;
	}
	obs_leave_graphics();
}

/* ---- the project and its editor --------------------------------------------------------------------------------- */

static volatile bool loaded; /* OBS has its scene collection: a source made now is one the user adds */

struct sibling {
	char *project;
};

static bool find_project(void *param, obs_source_t *source)
{
	struct sibling *found = param;
	const char *id = obs_source_get_unversioned_id(source);
	if (id && strcmp(id, "kiaselive_source") == 0) {
		obs_data_t *settings = obs_source_get_settings(source);
		const char *project = obs_data_get_string(settings, "project");
		if (*project)
			found->project = bstrdup(project);
		obs_data_release(settings);
	}
	return !found->project;
}

/* A file name out of a scene collection's. */
static char *plain_name(const char *name)
{
	char *out = bstrdup(name && *name ? name : "KiaseLive");
	for (char *c = out; *c; c++)
		if ((unsigned char)*c < 32 || strchr("\\/:*?\"<>|", *c))
			*c = '_';
	for (size_t n = strlen(out); n && (out[n - 1] == '.' || out[n - 1] == ' '); n--)
		out[n - 1] = '_';
	return out;
}

/* The project of the scene collection: the one its other KiaseLive sources show, else a new one (the editor makes the file). */
static void choose_project(obs_data_t *settings)
{
	if (!*obs_data_get_string(settings, "project")) {
		struct sibling found = {0};
		obs_enum_sources(find_project, &found);
		if (!found.project) {
			char *collection = obs_frontend_get_current_scene_collection();
			char *name = plain_name(collection);
			char *folder = obs_module_config_path("projects");
			os_mkdirs(folder);
			char *full = os_get_abs_path_ptr(folder);
			struct dstr path = {0};
			for (int i = 1; i < 1000; i++) {
				struct dstr one = {0};
				dstr_copy(&one, name);
				if (i > 1)
					dstr_catf(&one, " %d", i);
				dstr_printf(&path, "%s/%s", full ? full : folder, one.array);
				bool taken = os_file_exists(path.array);
				dstr_catf(&path, "/%s.kiasecut.json", one.array);
				dstr_free(&one);
				if (!taken)
					break;
			}
#ifdef _WIN32
			dstr_replace(&path, "\\", "/");
#endif
			found.project = path.array;
			bfree(full);
			bfree(folder);
			bfree(name);
			bfree(collection);
		}
		obs_data_set_string(settings, "project", found.project);
		bfree(found.project);
	}
	if (!*obs_data_get_string(settings, "compound")) {
		char id[40];
		snprintf(id, sizeof(id), "live%llx", (unsigned long long)os_gettime_ns());
		obs_data_set_string(settings, "compound", id);
	}
}

/* KiaseLive's editor on the source's scene (one that is open already comes forward: kiaselive/editor.py). */
static void open_editor(obs_data_t *settings, const char *name)
{
	const char *home = obs_data_get_string(settings, "home");
	struct obs_video_info ovi;
	if (!*home || !obs_get_video_info(&ovi))
		return;
	obs_data_t *ask = obs_data_create();
	obs_data_set_string(ask, "project", obs_data_get_string(settings, "project"));
	obs_data_set_string(ask, "scene", obs_data_get_string(settings, "compound"));
	obs_data_set_string(ask, "name", name);
	obs_data_set_int(ask, "width", ovi.base_width);
	obs_data_set_int(ask, "height", ovi.base_height);
	obs_data_set_double(ask, "fps", (double)ovi.fps_num / ovi.fps_den);
	obs_data_set_int(ask, "obs", plat_id()); /* (whose sources its OBS 物件 are: feeds.h) */

	struct dstr hex = {0};
	for (const unsigned char *c = (const unsigned char *)obs_data_get_json(ask); *c; c++) /* (hex: nothing to quote) */
		dstr_catf(&hex, "%02x", *c);
	obs_data_release(ask);

	const char *args[] = {"-m", "kiaselive.editor", "--ask", hex.array, NULL};
	if (plat_open(home, args))
		say(LOG_INFO, "editor started");
	else
		say(LOG_ERROR, "could not start the editor in '%s' (error %lu)", home, plat_error());
	dstr_free(&hex);
}

static void on_frontend(enum obs_frontend_event event, void *unused)
{
	UNUSED_PARAMETER(unused);
	if (event == OBS_FRONTEND_EVENT_FINISHED_LOADING || event == OBS_FRONTEND_EVENT_SCENE_COLLECTION_CHANGED)
		loaded = true;
	else if (event == OBS_FRONTEND_EVENT_SCENE_COLLECTION_CHANGING || event == OBS_FRONTEND_EVENT_EXIT)
		loaded = false;
	if (event == OBS_FRONTEND_EVENT_STREAMING_STARTED || event == OBS_FRONTEND_EVENT_STREAMING_STOPPED ||
	    event == OBS_FRONTEND_EVENT_RECORDING_STARTED || event == OBS_FRONTEND_EVENT_RECORDING_STOPPED ||
	    event == OBS_FRONTEND_EVENT_FINISHED_LOADING)
		air = obs_frontend_streaming_active() || obs_frontend_recording_active() ? KLV_ON_AIR : KLV_OFF_AIR;
	if (event == OBS_FRONTEND_EVENT_EXIT)
		feeds_stop(); /* (while there are still graphics and sources) */
}

/* ---- the source -------------------------------------------------------------------------------------------------- */

static const char *live_name(void *unused)
{
	UNUSED_PARAMETER(unused);
	return T_("KiaseLive");
}

/* On the graphics thread (OBS puts a video source's updates off to its tick), and once from live_create. */
static void live_update(void *data, obs_data_t *settings)
{
	struct live *s = data;
	struct obs_video_info ovi;
	const bool video = obs_get_video_info(&ovi);
	const char *home = obs_data_get_string(settings, "home"), *project = obs_data_get_string(settings, "project");
	s->restart = obs_data_get_bool(settings, "restart");

	obs_data_t *ask = obs_data_create();
	obs_data_set_string(ask, "project", project);
	obs_data_set_string(ask, "compound", obs_data_get_string(settings, "compound"));
	const char *json = obs_data_get_json(ask);

	/* a helper that runs is told, not started again: no gap, and nothing for the graphics thread to wait for */
	struct klv_header *h = s->head;
	if (h && video && *project && strcmp(home, s->home) == 0 && h->width == ovi.base_width && h->height == ovi.base_height &&
	    h->fps_num == ovi.fps_num && h->fps_den == ovi.fps_den && strlen(json) < sizeof(h->request) &&
	    plat_thread_alive(&s->thread)) {
		if (strcmp(h->request, json) != 0) {
			bump32(&h->asks);
			strcpy(h->request, json);
			bump32(&h->asks);
			plat_wake_set(&s->wake);
		}
		obs_data_release(ask);
		return;
	}

	end_helper(s);
	drop_textures(s);
	s->shown = -1;
	s->begin = true;
	bfree(s->home);
	s->home = bstrdup(home);
	if (!video || !*project || !*s->home) {
		s->width = s->height = 0;
		obs_data_release(ask);
		return;
	}
	s->width = ovi.base_width; /* (as large as OBS's canvas; the scene is fitted into it) */
	s->height = ovi.base_height;

	h = NULL;
	uint64_t bytes = (uint64_t)s->width * s->height * 4, size = KLV_PIXELS + KLV_SLOTS * bytes;
	if (strlen(json) >= sizeof(h->request)) {
		say(LOG_ERROR, "the settings are too long");
	} else {
		s->serial = plat_count(&serial);
		snprintf(s->map_name, PLAT_NAME, "KiaseLive-%lu-%ld", plat_id(), s->serial);
		h = plat_mem_make(&s->map, s->map_name, size);
		if (!h)
			say(LOG_ERROR, "no shared memory of %llu bytes (error %lu)", (unsigned long long)size, plat_error());
	}
	if (h) {
		h->width = s->width;
		h->height = s->height;
		h->slots = KLV_SLOTS;
		h->slot_bytes = (uint32_t)bytes;
		h->fps_num = ovi.fps_num;
		h->fps_den = ovi.fps_den;
		h->want = -1;
		for (int i = 0; i < KLV_SLOTS; i++)
			h->slot[i].frame = -1;
		strcpy(h->request, json);
		h->version = KLV_VERSION;
		h->magic = KLV_MAGIC;
		s->head = h;
		obs_enter_graphics();
		for (int i = 0; i < TEXTURES; i++) {
			s->tex[i] = gs_texture_create(s->width, s->height, GS_RGBA, 1, NULL, GS_DYNAMIC);
			if (!s->tex[i] || !gs_texture_map(s->tex[i], &s->mapped[i], &s->line[i]))
				s->mapped[i] = NULL;
		}
		s->touched = 0;
		obs_leave_graphics();
		plat_wake_make(&s->wake, s->event_name, s->serial);
		plat_flag_make(&s->stop);
		s->watched = true;
		plat_thread_make(&s->thread, watch, s);
	}
	obs_data_release(ask);
}

static void *live_create(obs_data_t *settings, obs_source_t *source)
{
	struct live *s = bzalloc(sizeof(*s));
	s->source = source;
	plat_lock_make(&s->hold);
	if (loaded && !*obs_data_get_string(settings, "project")) { /* the user just added it */
		choose_project(settings);
		open_editor(settings, obs_source_get_name(source));
	}
	live_update(s, settings);
	return s;
}

static void live_destroy(void *data)
{
	struct live *s = data;
	end_helper(s);
	drop_textures(s);
	plat_lock_end(&s->hold);
	bfree(s->home);
	bfree(s);
}

static uint32_t live_width(void *data)
{
	return ((struct live *)data)->width;
}

static uint32_t live_height(void *data)
{
	return ((struct live *)data)->height;
}

static void live_show(void *data)
{
	struct live *s = data;
	if (s->restart)
		s->begin = true;
}

static void live_tick(void *data, float seconds)
{
	UNUSED_PARAMETER(seconds);
	struct live *s = data;
	struct klv_header *h = s->head;
	if (!h)
		return;
	h->air = air;
	s->now = frame_now(s);
	if (!obs_source_showing(s->source)) {
		h->want = -1; /* (hidden: the helper rests) */
		return;
	}
	if (h->state != KLV_READY) {
		s->ticked = !s->begin; /* (the picture is kept, and counted as held) */
		return;
	}
	if (s->begin) {
		s->begin = false;
		s->shown = -1;
		h->start = s->now + KLV_LEAD;
	}
	h->want = s->now + KLV_LEAD;
	s->ticked = true;
	plat_wake_set(&s->wake);
}

/* The slot of the newest whole picture up to now that is not shown yet, or -1. */
static int newest(struct live *s, int64_t *frame, uint64_t *seq)
{
	struct klv_header *h = s->head;
	int best = -1;
	*frame = s->shown;
	for (int i = 0; i < KLV_SLOTS; i++) {
		uint64_t q = h->slot[i].seq;
		int64_t f = h->slot[i].frame;
		if (q && !(q & 1) && f > *frame && f >= h->start && f <= s->now) {
			best = i;
			*frame = f;
			*seq = q;
		}
	}
	return best;
}

/* That picture into the texture. */
static void take(struct live *s)
{
	struct klv_header *h = s->head;
	int64_t frame;
	uint64_t seq = 0;
	int k = newest(s, &frame, &seq);
	s->ticks++;
	if (k < 0) {
		if (s->shown < 0)
			s->blank++;
		else
			s->held++;
		return;
	}
	const int next = (s->on + 1) % TEXTURES;
	if (!s->tex[next] || !s->touched)
		return;
	uint64_t t = os_gettime_ns();
	if (!s->mapped[next] && !gs_texture_map(s->tex[next], &s->mapped[next], &s->line[next])) {
		s->mapped[next] = NULL;
		return;
	}
	for (int tries = 0; tries < 3 && k >= 0; tries++) {
		const uint8_t *from = (const uint8_t *)h + KLV_PIXELS + (size_t)k * h->slot_bytes;
		const uint32_t row = s->width * 4, line = s->line[next];
		if (line == row)
			memcpy(s->mapped[next], from, (size_t)row * s->height);
		else
			for (uint32_t y = 0; y < s->height; y++)
				memcpy(s->mapped[next] + (size_t)y * line, from + (size_t)y * row, row);
		s->shown = frame;
		if (h->slot[k].seq == seq)
			break;
		/* a helper catching up wrote a later picture over it meanwhile: half of each was read, so once more */
		s->torn++;
		s->shown--;
		k = newest(s, &frame, &seq);
	}
	gs_texture_unmap(s->tex[next]);
	s->mapped[next] = NULL;
	s->on = next;
	uint32_t us = (uint32_t)((os_gettime_ns() - t) / 1000);
	s->up_hist[min(us / 50, STAT_BUCKETS - 1)]++;
	s->up_max = max(s->up_max, us);
	s->fresh++;
}

static void live_render(void *data, gs_effect_t *effect)
{
	UNUSED_PARAMETER(effect);
	struct live *s = data;
	if (s->ticked && s->head) { /* (once a frame, however many views draw the source) */
		s->ticked = false;
		take(s);
		if (s->ticks >= STAT_FRAMES)
			tell(s);
	}
	gs_texture_t *tex = s->tex[s->on];
	if (!tex || s->shown < 0)
		return;

	/* KiaseCut mixes colours as they are stored (sRGB values), premultiplied: shown the same way over what is below */
	const bool previous = gs_framebuffer_srgb_enabled();
	gs_enable_framebuffer_srgb(false);
	gs_effect_t *plain = obs_get_base_effect(OBS_EFFECT_DEFAULT);
	gs_blend_state_push();
	gs_blend_function(GS_BLEND_ONE, GS_BLEND_INVSRCALPHA);
	gs_effect_set_texture(gs_effect_get_param_by_name(plain, "image"), tex);
	while (gs_effect_loop(plain, "Draw"))
		gs_draw_sprite(tex, 0, s->width, s->height);
	gs_blend_state_pop();
	gs_enable_framebuffer_srgb(previous);
}

static void live_defaults(obs_data_t *settings)
{
	obs_data_set_default_bool(settings, "restart", true);

	/* where KiaseCut is: written beside the plugin's data when it is installed */
	char *file = obs_module_file("home.txt");
	char *home = file ? os_quick_read_utf8_file(file) : NULL;
	if (home) {
		struct dstr path = {0};
		dstr_copy(&path, home);
		dstr_depad(&path);
		obs_data_set_default_string(settings, "home", path.array);
		dstr_free(&path);
	}
	bfree(home);
	bfree(file);
}

static bool edit_clicked(obs_properties_t *props, obs_property_t *button, void *data)
{
	UNUSED_PARAMETER(props);
	UNUSED_PARAMETER(button);
	struct live *s = data;
	obs_data_t *settings = obs_source_get_settings(s->source);
	const bool fresh = !*obs_data_get_string(settings, "project") || !*obs_data_get_string(settings, "compound");
	if (fresh)
		choose_project(settings);
	open_editor(settings, obs_source_get_name(s->source));
	if (fresh)
		obs_source_update(s->source, NULL);
	obs_data_release(settings);
	return fresh;
}

/* The project's scenes (scenes.json, written by the editor), and the source's own when it is not among them yet. */
static void fill_scenes(obs_property_t *list, obs_data_t *settings, const char *name)
{
	const char *project = obs_data_get_string(settings, "project"), *mine = obs_data_get_string(settings, "compound");
	const char *end = strrchr(project, '/');
	bool found = false;
	if (end) {
		struct dstr path = {0};
		dstr_ncopy(&path, project, end - project + 1);
		dstr_cat(&path, "scenes.json");
		obs_data_t *index = os_file_exists(path.array) ? obs_data_create_from_json_file(path.array) : NULL;
		obs_data_array_t *scenes = index ? obs_data_get_array(index, "scenes") : NULL;
		for (size_t i = 0; scenes && i < obs_data_array_count(scenes); i++) {
			obs_data_t *one = obs_data_array_item(scenes, i);
			const char *id = obs_data_get_string(one, "id");
			obs_property_list_add_string(list, obs_data_get_string(one, "name"), id);
			found = found || strcmp(id, mine) == 0;
			obs_data_release(one);
		}
		obs_data_array_release(scenes);
		obs_data_release(index);
		dstr_free(&path);
	}
	if (!found && *mine)
		obs_property_list_add_string(list, name, mine);
}

static obs_properties_t *live_properties(void *data)
{
	struct live *s = data;
	obs_properties_t *p = obs_properties_create();
	if (!s)
		return p;
	char message[sizeof(s->head->message)] = "";
	plat_lock(&s->hold);
	if (s->head)
		memcpy(message, s->head->message, sizeof(message) - 1);
	plat_unlock(&s->hold);
	if (*message) {
		obs_property_t *why = obs_properties_add_text(p, "why", message, OBS_TEXT_INFO);
		obs_property_text_set_info_type(why, OBS_TEXT_INFO_WARNING);
	}
	obs_properties_add_button2(p, "edit", T_("Edit"), edit_clicked, s);
	obs_data_t *settings = obs_source_get_settings(s->source);
	fill_scenes(obs_properties_add_list(p, "compound", T_("Scene"), OBS_COMBO_TYPE_LIST, OBS_COMBO_FORMAT_STRING), settings,
		    obs_source_get_name(s->source));
	obs_data_release(settings);
	obs_properties_add_bool(p, "restart", T_("Restart"));
	return p;
}

static struct obs_source_info live_source = {
	.id = "kiaselive_source",
	.type = OBS_SOURCE_TYPE_INPUT,
	.output_flags = OBS_SOURCE_VIDEO | OBS_SOURCE_CUSTOM_DRAW,
	.get_name = live_name,
	.create = live_create,
	.destroy = live_destroy,
	.get_width = live_width,
	.get_height = live_height,
	.get_defaults = live_defaults,
	.get_properties = live_properties,
	.update = live_update,
	.show = live_show,
	.video_tick = live_tick,
	.video_render = live_render,
	.icon_type = OBS_ICON_TYPE_MEDIA,
};

const char *obs_module_description(void)
{
	return "KiaseCut's components, live";
}

bool obs_module_load(void)
{
	plat_id(); /* (looked up once, before any thread asks) */
	plat_sweep();
	obs_register_source(&live_source);
	obs_frontend_add_event_callback(on_frontend, NULL);
	feeds_start();
	return true;
}

void obs_module_unload(void)
{
	obs_frontend_remove_event_callback(on_frontend, NULL);
	feeds_stop();
	plat_leave();
}
