"""OBS's own sources (a camera, a game, a window...) in KiaseLive's scenes: OBS 物件. The plugin draws those asked for and hands them over in
textures that other programs can open (share.py), or in shared memory for who cannot; the helpers (what OBS shows) and the editor read
them here. plugin/feeds.h is the same layout in C: change both, and VERSION.

    KiaseLive-<OBS's pid>-obs             the board: who asks for what (Client: each reader takes one), which memory each source's pictures
                                          are in (Feed), and the list of OBS's sources (JSON) while a reader wants it
    KiaseLive-<OBS's pid>-feed-<serial>   one source: a ring of SLOTS pictures (where each is), RGBA8 premultiplied, top row first, no larger than
                                          OBS's canvas

Nobody waits for anybody: what is written carries a number that is odd meanwhile, as in wire.py. A reader that dies stops its beat, and
what only it asked for is let go. A source is found by its uuid, else by its name (a scene brought from another computer).
"""
import ctypes as C
import json
import os
import sys
import threading
import time
import tempfile

from PySide6.QtGui import QImage

from .share import Opener
from .wire import attach

MAGIC, VERSION = 0x314F4C4B, 1             # "KLO1"
CLIENTS, WANTS, FEEDS, SLOTS = 16, 8, 16, 3
LIST, PIXELS = 131072, 4096
BEAT_S = 0.5
PIXELS_S = 3.0                             # the pictures are asked for in memory too until this long after they were last needed there


class Want(C.Structure):
    _fields_ = [("uuid", C.c_char * 40), ("name", C.c_char * 216)]


class Client(C.Structure):
    _fields_ = [("pid", C.c_uint32), ("beat", C.c_uint32), ("seq", C.c_uint32), ("lists", C.c_uint32),
                ("pixels", C.c_uint32), ("pad", C.c_uint32), ("want", Want * WANTS)]


class Feed(C.Structure):
    _fields_ = [("what", Want), ("seq", C.c_uint32), ("serial", C.c_uint32), ("pad", C.c_uint32 * 2)]


class Board(C.Structure):
    _fields_ = [("magic", C.c_uint32), ("version", C.c_uint32), ("list_seq", C.c_uint32), ("list_bytes", C.c_uint32),
                ("client", Client * CLIENTS), ("feed", Feed * FEEDS), ("list", C.c_char * LIST)]


class Slot(C.Structure):
    _fields_ = [("seq", C.c_uint64), ("frame", C.c_uint64), ("width", C.c_uint32), ("height", C.c_uint32),
                ("handle", C.c_uint64), ("ring", C.c_uint32), ("pixels", C.c_uint32)]


class Pictures(C.Structure):
    _fields_ = [("magic", C.c_uint32), ("version", C.c_uint32), ("slots", C.c_uint32), ("slot_bytes", C.c_uint32), ("slot", Slot * SLOTS)]


def _text(s, size):
    """s as UTF-8 that fits into size bytes with its end mark."""
    return (s or "").encode("utf-8")[:size - 1].decode("utf-8", "ignore").encode("utf-8")


def key(what):
    """What a clip's "obs" ({"uuid", "name"}) is asked for by."""
    return _text(what.get("uuid"), 40), _text(what.get("name"), 216)


def _alive(pid):
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k = C.WinDLL("kernel32")
    k.OpenProcess.restype = C.c_void_p
    h = k.OpenProcess(0x100000, 0, pid)              # SYNCHRONIZE
    if not h:
        return False
    try:
        return k.WaitForSingleObject(C.c_void_p(h), 0) == 0x102
    finally:
        k.CloseHandle(C.c_void_p(h))


class _Lock:
    """Only one reader at a time takes a place on the board."""

    def __init__(self, name):
        self.k = self.h = self.file = None
        if sys.platform == "win32":
            self.k = C.WinDLL("kernel32")
            self.k.CreateMutexW.restype = C.c_void_p
            self.h = C.c_void_p(self.k.CreateMutexW(None, 0, name))
        else:
            try:
                self.file = open(os.path.join(tempfile.gettempdir(), "KiaseLive-board.lock"), "a+b")   # (one file for them all)
            except OSError:                          # (then without: two that start in the same instant are rare)
                pass

    def __enter__(self):
        if self.k:
            self.k.WaitForSingleObject(self.h, 2000)
        elif self.file:
            import fcntl
            fcntl.flock(self.file, fcntl.LOCK_EX)

    def __exit__(self, *_):
        if self.k:
            self.k.ReleaseMutex(self.h)
            self.k.CloseHandle(self.h)
        elif self.file:
            self.file.close()                        # (which lets it go)


class Shared:
    """A picture on the graphics card: as much like a QImage as the renderers need (livepicture.py)."""

    def __init__(self, reader, serial, slot):
        self.reader, self.size = reader, (slot.width, slot.height)
        self.at, self.key = (slot.handle, slot.ring, *self.size), (serial, slot.frame)

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]

    def cacheKey(self):
        return self.key

    def copy_into(self, gl, tex):
        """Into tex, a texture of gl (glrender's Gl) as big as it is. Whether it could be: else the next ones come through memory."""
        try:
            if gl.live_share is None:
                gl.live_share = Opener(gl.ctx)
            gl.live_share.copy(self.at, tex)
            return True
        except Exception as exc:                     # (whatever a driver says of it)
            self.reader.unshared(str(exc))
            return False


class _Source:
    """The pictures of one source: its memory, and the newest one read."""

    def __init__(self, name):
        self.mem = attach(name)
        self.head = Pictures.from_buffer(self.mem.buf)
        if self.head.magic != MAGIC or self.head.version != VERSION:
            self.close()
            raise RuntimeError("another layout")
        self.base = C.addressof(self.head)
        self.frame, self.image = 0, None
        self.shared = None

    def on_card(self, reader, serial):
        """The newest picture as it is on the graphics card (Shared); None: it shows nothing, False: it is not there."""
        for _ in range(3):
            s = max(self.head.slot, key=lambda s: 0 if s.seq & 1 else s.frame)
            seq = s.seq
            if not seq or seq & 1:
                return None
            if self.shared is not None and self.shared.key == (serial, s.frame):
                return self.shared
            got = Shared(reader, serial, s)
            if s.seq == seq:
                if not got.size[0]:
                    return None
                if not got.at[0]:
                    return False
                self.shared = got
                return got
        return self.shared

    def newest(self):
        """The newest whole picture in memory (a QImage; the same one until there is another), None: it shows nothing."""
        for _ in range(3):
            got = None
            for k, s in enumerate(self.head.slot):
                seq = s.seq
                if seq and not seq & 1 and (s.pixels or not s.width) and (got is None or s.frame > got[1]):
                    got = k, s.frame, seq, s.width, s.height
            if got is None or got[1] <= self.frame:
                break
            k, frame, seq, w, h = got
            image = None
            if w and h and w * h * 4 <= self.head.slot_bytes:
                image = QImage(w, h, QImage.Format_RGBA8888_Premultiplied)
                C.memmove(C.addressof(C.c_char.from_buffer(image.bits())), self.base + PIXELS + k * self.head.slot_bytes, w * h * 4)
            if self.head.slot[k].seq == seq:         # (else a slow reader: written over meanwhile)
                self.frame, self.image = frame, image
                break
        return self.image

    def close(self):
        self.head = self.base = None
        _shut(self.mem)


def _shut(mem):
    try:
        mem.close()
    except BufferError:                              # (a view of it still about)
        import gc
        gc.collect()
        try:
            mem.close()
        except BufferError:
            pass


class Reader:
    """One program's side: what it asks OBS for, and the pictures that come. pid: OBS's. lists: it also wants the list of sources.
    Nothing there (OBS gone, a plugin of before this): no pictures. Used from any thread."""

    def __init__(self, pid, lists=False):
        self.pid, self.lock, self.sources = int(pid), threading.RLock(), {}
        self.mem = self.board = self.me = None
        self.wants = ()
        self.trouble = ""                            # why the textures cannot be opened
        self.pixels_at = None                        # when a picture was last needed in memory
        self._stop = threading.Event()
        try:
            self.mem = attach(f"KiaseLive-{self.pid}-obs")
        except OSError:
            return
        board = Board.from_buffer(self.mem.buf)
        if board.magic != MAGIC or board.version != VERSION:
            board = None
            _shut(self.mem)
            self.mem = None
            return
        with _Lock(f"KiaseLive-{self.pid}-obs-lock"):
            for c in board.client:
                if not c.pid or not _alive(c.pid):
                    c.seq |= 1
                    C.memset(c.want, 0, C.sizeof(c.want))
                    c.lists, c.pixels = int(lists), 0
                    c.beat += 1
                    c.pid = os.getpid()
                    c.seq += 1
                    self.board, self.me = board, c
                    break
        if self.me is not None:
            threading.Thread(target=self._beat, name="OBS's sources", daemon=True).start()

    @property
    def there(self):
        """Whether OBS can be asked."""
        return self.me is not None

    def _beat(self):
        while not self._stop.wait(BEAT_S):
            with self.lock:
                if self.me is None:
                    return
                self.me.beat += 1
                if self.pixels_at is not None and time.monotonic() - self.pixels_at > PIXELS_S:
                    self.pixels_at, self.me.pixels = None, 0

    def unshared(self, why):
        """OBS's textures cannot be opened here: through memory from now on."""
        self.trouble = why or "?"

    def want(self, whats):
        """Ask for these sources ([{"uuid", "name"}], a clip's "obs") from now on, and no others."""
        keys = tuple(dict.fromkeys(k for k in map(key, whats) if any(k)))[:WANTS]
        with self.lock:
            if self.me is None or keys == self.wants:
                return
            self.wants = keys
            c = self.me
            c.seq |= 1
            C.memset(c.want, 0, C.sizeof(c.want))
            for w, (uuid, name) in zip(c.want, keys):
                w.uuid, w.name = uuid, name
            c.seq += 1
            for k in [k for k in self.sources if k not in keys]:
                self._drop(k)

    def _drop(self, k):
        serial, source = self.sources.pop(k)
        if source is not None:
            source.close()

    def picture(self, what, gl=None):
        """The newest picture of source what, or None: there is none (yet, or OBS shows nothing for it). For the OpenGL renderer gl
        (glrender's Gl) one on the graphics card (Shared), when that works; else a QImage."""
        k = key(what)
        with self.lock:
            if self.board is None or k not in self.wants:
                return None
            serial = next((f.serial for f in self.board.feed if f.serial and not f.seq & 1 and (f.what.uuid, f.what.name) == k), 0)
            if not serial:
                return None
            if self.sources.get(k, (0, None))[0] != serial:
                if k in self.sources:
                    self._drop(k)
                try:
                    self.sources[k] = serial, _Source(f"KiaseLive-{self.pid}-feed-{serial}")
                except (OSError, RuntimeError):
                    return None
            source = self.sources[k][1]
            if gl is not None and not self.trouble:
                got = source.on_card(self, serial)
                if got is not False:
                    return got
            self.pixels_at, self.me.pixels = time.monotonic(), 1
            return source.newest()

    def listed(self):
        """[{"uuid", "name", "type", "scene", "width", "height"}] of what OBS has."""
        with self.lock:
            if self.board is None:
                return []
            for _ in range(5):
                seq, n = self.board.list_seq, self.board.list_bytes
                if seq & 1 or n >= LIST:
                    continue
                data = C.string_at(C.addressof(self.board) + Board.list.offset, n)
                if self.board.list_seq == seq:
                    try:
                        return json.loads(data.decode("utf-8")).get("sources") or [] if n else []
                    except ValueError:
                        return []
        return []

    def close(self):
        self._stop.set()
        with self.lock:
            for k in list(self.sources):
                self._drop(k)
            if self.me is not None:
                self.me.seq |= 1
                C.memset(self.me.want, 0, C.sizeof(self.me.want))
                self.me.lists = self.me.pixels = 0
                self.me.seq += 1
                self.me.pid = 0
            self.me = self.board = None
            self.wants = ()
            if self.mem is not None:
                _shut(self.mem)
                self.mem = None

