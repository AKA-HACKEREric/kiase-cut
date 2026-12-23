/* The OBS sources KiaseLive's scenes show (OBS 物件), the other way round from wire.h: OBS draws, the helpers and the editor read. The same
 * layout as kiaselive/feeds.py, where it is explained. Change both, and KLO_VERSION. */
#pragma once
#include <stddef.h>
#include <stdint.h>

#define KLO_MAGIC 0x314F4C4Bu /* "KLO1" */
#define KLO_VERSION 1u
#define KLO_CLIENTS 16
#define KLO_WANTS 8
#define KLO_FEEDS 16
#define KLO_SLOTS 3
#define KLO_LIST 131072
#define KLO_PIXELS 4096

struct klo_want {
	char uuid[40];
	char name[216];
};

struct klo_client {
	uint32_t pid;           /* 0: free */
	volatile uint32_t beat; /* goes up while it lives */
	volatile uint32_t seq;  /* odd: its wants are being written */
	volatile uint32_t lists; /* it wants the list of sources kept up */
	volatile uint32_t pixels; /* it cannot open OBS's textures: it wants the pictures in memory too */
	uint32_t pad;
	struct klo_want want[KLO_WANTS];
};

struct klo_feed {
	struct klo_want what;
	volatile uint32_t seq;    /* odd: this entry is being written */
	volatile uint32_t serial; /* its pictures are in the memory KiaseLive-<pid>-feed-<serial>; 0: none */
	uint32_t pad[2];
};

struct klo_board {
	uint32_t magic, version;
	volatile uint32_t list_seq, list_bytes; /* list_seq odd: the list is being written */
	struct klo_client client[KLO_CLIENTS];
	struct klo_feed feed[KLO_FEEDS];
	char list[KLO_LIST]; /* {"sources": [{"uuid", "name", "type", "scene", "width", "height"}]} */
};

struct klo_slot {
	volatile uint64_t seq; /* odd: being written; 0: never written */
	volatile uint64_t frame;
	volatile uint32_t width, height; /* 0: the source shows nothing now */
	volatile uint64_t handle;        /* of the Direct3D 11 texture it is in (IDXGIResource::GetSharedHandle); 0: only in memory */
	volatile uint32_t ring;          /* another number: other textures, though a handle be the same */
	volatile uint32_t pixels;        /* it is in memory too */
};

struct klo_pictures {
	uint32_t magic, version, slots, slot_bytes;
	struct klo_slot slot[KLO_SLOTS];
};

/* (tests/test_kiaselive_feeds.py compares these with feeds.py's) */
_Static_assert(sizeof(struct klo_client) == 2072, "client");
_Static_assert(sizeof(struct klo_feed) == 272, "feed");
_Static_assert(offsetof(struct klo_board, feed) == 33168, "feeds");
_Static_assert(offsetof(struct klo_board, list) == 37520, "list");
_Static_assert(offsetof(struct klo_pictures, slot) == 16, "slot");
_Static_assert(sizeof(struct klo_slot) == 40, "slots");

void feeds_start(void);
void feeds_stop(void);
