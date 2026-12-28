/* The shared memory between the OBS plugin and the helper: the same layout as kiaselive/wire.py, where it is explained.
 * Change both, and KLV_VERSION. */
#pragma once
#include <stdint.h>

#define KLV_MAGIC 0x31564C4Bu /* "KLV1" */
#define KLV_VERSION 1u
#define KLV_SLOTS 6
#define KLV_LEAD 4
#define KLV_PIXELS 4096

enum { KLV_STARTING = 0, KLV_READY = 1, KLV_FAILED = 2 };
enum { KLV_OFF_AIR = 1, KLV_ON_AIR = 2 };

struct klv_slot {
	volatile uint64_t seq; /* odd: being written; 0: never written */
	volatile int64_t frame;
};

struct klv_header {
	uint32_t magic, version;
	uint32_t width, height;
	uint32_t slots, slot_bytes;
	uint32_t fps_num, fps_den;
	volatile int64_t want;
	volatile int64_t start;
	volatile uint32_t state, draw_us;
	volatile uint64_t beat;
	volatile uint64_t drawn, skipped;
	struct klv_slot slot[KLV_SLOTS];
	char message[512];
	char request[3072];
	/* plugin: one more before and after it writes another request (odd: being written). A plugin of before this has 0 there. */
	volatile uint32_t asks;
	/* plugin: KLV_OFF_AIR or KLV_ON_AIR (OBS is streaming or recording). A plugin of before this has 0 there: not known. */
	volatile uint32_t air;
};

/* (tests/test_kiaselive.py compares these with wire.py's) */
_Static_assert(offsetof(struct klv_header, want) == 32, "want");
_Static_assert(offsetof(struct klv_header, state) == 48, "state");
_Static_assert(offsetof(struct klv_header, slot) == 80, "slot");
_Static_assert(offsetof(struct klv_header, message) == 176, "message");
_Static_assert(offsetof(struct klv_header, request) == 688, "request");
_Static_assert(offsetof(struct klv_header, asks) == 3760, "asks");
_Static_assert(offsetof(struct klv_header, air) == 3764, "air");
_Static_assert(sizeof(struct klv_header) <= KLV_PIXELS, "header");
