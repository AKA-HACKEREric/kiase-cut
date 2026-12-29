"""The shared memory between the OBS plugin and the helper. plugin/wire.h is the same layout in C: change both, and VERSION.

The plugin makes the memory and says which frame it will want (`want`); the helper draws ahead of it into a ring of SLOTS pictures
(frame f lives in slot f % SLOTS). Neither ever waits for the other: each slot carries a sequence number, odd while it is being
written, so a reader that finds it odd or changed simply keeps the picture it has. Pictures are RGBA8, premultiplied, top row first.

The numbers are plain aligned 32 / 64 bit stores in the order written, which is all x86-64 needs. (ARM would need barriers.)

Where the memory is: on Windows a mapping with a name. Elsewhere a file of that name in a folder that is kept in memory, /dev/shm, or
the one the plugin names in KIASELIVE_SHM (an OBS from Flatpak sees another /dev/shm than the programs it starts: plugin/plat.h).
"""
import ctypes as C
import mmap
import os
import sys
from multiprocessing import shared_memory

MAGIC = 0x31564C4B                         # "KLV1"
VERSION = 1
SLOTS = 6                                  # (LEAD + 2: the frames ahead, the one shown, and the one before it that may still be read)
LEAD = 4                                   # frames the plugin asks ahead of the one it shows
PIXELS = 4096                              # where the pictures start
STARTING, READY, FAILED = 0, 1, 2          # state
OFF_AIR, ON_AIR = 1, 2                     # air


class Slot(C.Structure):
    _fields_ = [("seq", C.c_uint64), ("frame", C.c_int64)]


class Header(C.Structure):
    _fields_ = [
        ("magic", C.c_uint32), ("version", C.c_uint32),
        ("width", C.c_uint32), ("height", C.c_uint32),
        ("slots", C.c_uint32), ("slot_bytes", C.c_uint32),
        ("fps_num", C.c_uint32), ("fps_den", C.c_uint32),
        ("want", C.c_int64),               # plugin: the newest frame to draw (the one on screen is want - LEAD); -1: none, it is hidden
        ("start", C.c_int64),              # plugin: the frame at which the content is at its beginning
        ("state", C.c_uint32), ("draw_us", C.c_uint32),      # helper: STARTING...; what the last frame took
        ("beat", C.c_uint64),              # helper: goes up all the time while it lives
        ("drawn", C.c_uint64), ("skipped", C.c_uint64),
        ("slot", Slot * SLOTS),
        ("message", C.c_char * 512),       # helper: what went wrong (UTF-8)
        ("request", C.c_char * 3072),      # plugin: what to show (JSON, UTF-8)
        ("asks", C.c_uint32),              # plugin: one more before and after it writes another request (odd: being written)
        ("air", C.c_uint32),               # plugin: whether OBS is streaming or recording (OFF_AIR, ON_AIR; 0: one that does not say)
    ]


assert C.sizeof(Header) <= PIXELS


def size(width, height):
    return PIXELS + SLOTS * width * height * 4


class _File:
    """A file in memory, as much like a SharedMemory as is used here."""

    def __init__(self, path):
        with open(path, "r+b") as f:
            self.buf = mmap.mmap(f.fileno(), 0)
        self.size = len(self.buf)

    def close(self):
        self.buf.close()


def attach(name):
    """The memory of that name, which another program made and takes away again. (Not SharedMemory outside Windows: Python would
    delete the file when this program ends.)"""
    if sys.platform == "win32":
        return shared_memory.SharedMemory(name=name)
    return _File(os.path.join(os.environ.get("KIASELIVE_SHM") or "/dev/shm", name))


class Wire:
    """One side's view of the memory. name: it exists already (the plugin made it)."""

    def __init__(self, name=None, create=None):
        if create:
            w, h, fps_num, fps_den = create
            self.mem = shared_memory.SharedMemory(create=True, size=size(w, h))
        else:
            self.mem = attach(name)
        self.head = Header.from_buffer(self.mem.buf)
        h_ = self.head
        if create:
            h_.width, h_.height, h_.slots, h_.slot_bytes = w, h, SLOTS, w * h * 4
            h_.fps_num, h_.fps_den, h_.want, h_.start = fps_num, fps_den, -1, 0
            for s in h_.slot:
                s.frame = -1
            h_.version, h_.magic = VERSION, MAGIC
        elif h_.magic != MAGIC or h_.version != VERSION:
            found = h_.version if h_.magic == MAGIC else None
            self.close()
            raise RuntimeError(f"共享記憶體格式不對（要 {VERSION}，拿到 {found}）：插件和 KiaseCut 版本不同")
        elif self.mem.size < size(h_.width, h_.height) or h_.slots != SLOTS:
            self.close()
            raise RuntimeError("共享記憶體的大小不對")
        self.base = C.addressof(self.head)

    def pixels(self, slot):
        """The address of a slot's picture."""
        return self.base + PIXELS + slot * self.head.slot_bytes

    def publish(self, frame, fill):
        """Hand over frame's picture: fill(buffer of slot_bytes) writes it."""
        k = frame % SLOTS
        s = self.head.slot[k]
        seq = s.seq | 1                    # (odd already: a helper that died while writing it)
        s.seq = seq
        fill((C.c_uint8 * self.head.slot_bytes).from_address(self.pixels(k)))
        s.frame = frame
        s.seq = seq + 1

    def newest(self, frame):
        """(slot, its frame) of the newest whole picture from the content's start up to frame, or None: what the plugin does."""
        best = None
        for k, s in enumerate(self.head.slot):
            if s.seq & 1 or s.seq == 0 or not self.head.start <= s.frame <= frame:
                continue
            if best is None or s.frame > best[1]:
                best = (k, s.frame)
        return best

    def close(self, unlink=False):
        self.head = None
        self.base = None
        import gc
        try:
            self.mem.close()
        except BufferError:                # (a view of the header still about)
            gc.collect()
            self.mem.close()
        if unlink:
            self.mem.unlink()


def next_frame(last, want, cost):
    """The frame to draw next, or None when there is nothing to do yet. last: the one drawn last; cost: how many frames' time one
    takes. After a short hitch every frame is still made in time (the lead is for that); a content too heavy for the frame rate goes
    straight to one that can still be ready when its moment comes."""
    if want < 0 or last >= want:
        return None
    now = want - LEAD                      # on screen at this moment
    ahead = 1 if cost < 1 else int(cost) + 1
    return min(want, max(last + 1, now + ahead))
