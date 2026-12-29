"""Locate MLT and expose the few C functions KiaseCut needs through ctypes.

No compiled bindings are needed: libmlt is a plain C library on every platform.
Windows uses the copy bundled with Kdenlive or Shotcut; Linux/macOS the system library.

Two Windows quirks found while wiring this up:
  * MLT ignores MLT_REPOSITORY there, so the plugin folder is passed to mlt_factory_init.
  * MLT and Qt read the environment through their own C runtime, so PATH / QT_* / MLT_DATA
    must be in place before the process starts; engine.py is always spawned with env().

KIASECUT_NO_MLT=1 (anything but nothing and 0), and Android, (ENABLED) do without MLT: a jump is read by videoreader.py, every export is drawn by renderexport.py, and the
engine is never started - whoever still tries is refused (require) and written down in `refused`.
"""
import collections
import ctypes as C
import glob
import os
import sys
import traceback

P = C.c_void_p
# MLT modules the engine never uses and does not load: the LADSPA module looks through every LADSPA, LV2 and VST2 plug-in on
# the system when it registers (1.6 s of the engine's 1.8 s start here, and 6 s with the CPU busy, the first time a jump
# needs a picture from it - the preview waited that long). Its file name without the extension, as MLT_REPOSITORY_DENY wants
DENY = ("libmltladspa",)
ENABLED = sys.platform != "android" and os.environ.get("KIASECUT_NO_MLT", "").strip() in ("", "0")      # whether there is an MLT engine to ask (Android has none)
refused = collections.deque(maxlen=50)                   # with MLT off: the stack of everyone who tried to start it all the same


class Disabled(RuntimeError):
    pass


def require():
    """Before MLT is started or loaded: with it off (ENABLED) that is a mistake of the caller's, which should have asked. Some callers
    swallow errors (a layer without its picture), so it is printed and kept too."""
    if ENABLED:
        return
    where = "".join(traceback.format_stack(limit=12)[:-1])
    refused.append(where)
    print(f"kiasecut: there is no MLT here (KIASECUT_NO_MLT=1, Android), yet this tried to start it:\n{where}", file=sys.stderr)
    raise Disabled("there is no MLT here (KIASECUT_NO_MLT=1, Android), yet something tried to start it")


def locate():
    """dict(lib, repository, data, bin) for the first MLT 7 install found."""
    over = os.environ.get("KIASECUT_MLT") or os.environ.get("TESETOA_MLT")   # (the old name still works)
    roots = [over] if over else []
    if sys.platform == "win32":
        roots += [r"C:\Program Files\Kdenlive", r"C:\Program Files\Shotcut",
                  os.path.expandvars(r"%LOCALAPPDATA%\Programs\Kdenlive")]   # (winget may install per user)
        for root in roots:
            for lib in (os.path.join(root, "bin", "libmlt-7.dll"), os.path.join(root, "libmlt-7.dll")):
                if os.path.exists(lib):
                    return {"lib": lib, "bin": os.path.dirname(lib),
                            "repository": os.path.join(root, "lib", "mlt"),
                            "data": os.path.join(root, "share", "mlt")}
        raise FileNotFoundError("MLT not found: install Kdenlive or Shotcut, or set KIASECUT_MLT")
    import ctypes.util                     # (Android's ctypes.util wants its `android` module, and has no MLT)
    lib = ctypes.util.find_library("mlt-7") or "libmlt-7.so.7"
    repo = next((d for d in glob.glob("/usr/lib*/mlt-7") + glob.glob("/usr/lib/*/mlt-7")
                 + glob.glob("/usr/local/lib*/mlt-7") if os.path.isdir(d)), None)
    data = next((d for d in ("/usr/share/mlt-7", "/usr/local/share/mlt-7") if os.path.isdir(d)), None)
    return {"lib": lib, "bin": None, "repository": repo, "data": data}


def preload_openssl():
    """Windows engine only: load Kdenlive's/Shotcut's OpenSSL before Python's own can load.

    Windows keeps one DLL per file name in a process. python-build-standalone (the Python uv
    installs) ships OpenSSL 3.5 as DLLs\\libcrypto-3-x64.dll - the same name as Kdenlive's newer
    one. Once hashlib (multiprocessing.shared_memory -> secrets -> hmac -> _hashlib) has loaded
    Python's, Kdenlive's libssl-3-x64.dll binds to it and misses CRYPTO_calloc (new in OpenSSL
    3.6): a "procedure entry point not found" box and a dead MLT plugin. Loaded first by full
    path, Kdenlive's copy is the one everybody gets; OpenSSL 3.x keeps its ABI within 3.x, so
    Python's _hashlib/_ssl work with the newer one. Must run before anything imports hashlib or
    ssl, and must itself import neither. Returns the paths loaded."""
    if sys.platform != "win32":
        return []
    try:
        folder = locate()["bin"]
    except Exception:                       # no MLT: the engine reports that itself
        return []
    if not folder:
        return []
    loaded = []
    # libcrypto first: libssl needs it. Only OpenSSL 3 names (libcrypto-3-x64.dll, libcrypto-3.dll)
    for pattern in ("libcrypto-3*.dll", "libssl-3*.dll"):
        for path in sorted(glob.glob(os.path.join(folder, pattern))):
            try:
                C.WinDLL(path)
                loaded.append(path)
            except OSError as exc:
                print(f"kiasecut: could not preload {path}: {exc}", file=sys.stderr)
    if loaded and "_hashlib" in sys.modules:
        print("kiasecut: OpenSSL preloaded after hashlib; Python's own may already be in use",
              file=sys.stderr)
    return loaded


def env(base=None):
    """Environment the engine process must start with."""
    loc = locate()
    e = dict(base or os.environ)
    if loc["bin"]:
        e["PATH"] = loc["bin"] + os.pathsep + e.get("PATH", "")
        e["QT_PLUGIN_PATH"] = loc["bin"]
    e["QT_QPA_PLATFORM"] = "offscreen"          # titles/qimage need Qt, but no window
    # Qt 6 does not read a picture that takes more than 256 MB, and MLT makes that 1 GB: 268 million pixels, 134 million of 16 bits. A
    # bigger one went to MLT's reader of videos (Engine.unread refuses that one). 0: any size (build.Builder.readable sees to the biggest)
    e.setdefault("QT_IMAGEIO_MAXALLOC", "0")
    if sys.platform.startswith("linux") and not e.get("DISPLAY"):
        # MLT's Qt module (qimage, qtblend, titles) refuses to load on Linux without $DISPLAY - it does not look at the offscreen
        # platform above (Ubuntu 24.04's MLT 7.22): with no X server (a Wayland-only session, a headless machine, CI) pictures and
        # qtblend's placing were silently left out. Qt draws offscreen and never opens this display; the value only passes the check.
        e["DISPLAY"] = ":0"
    if loc["data"]:
        e["MLT_DATA"] = loc["data"]
        e["MLT_PROFILES_PATH"] = os.path.join(loc["data"], "profiles")
    if loc["repository"]:
        e["MLT_REPOSITORY"] = loc["repository"]
    deny = [d for d in e.get("MLT_REPOSITORY_DENY", "").split(":") if d]
    e["MLT_REPOSITORY_DENY"] = ":".join(deny + [d for d in DENY if d not in deny])
    return e


class Profile(C.Structure):
    _fields_ = [("description", C.c_char_p), ("frame_rate_num", C.c_int), ("frame_rate_den", C.c_int),
                ("width", C.c_int), ("height", C.c_int), ("progressive", C.c_int),
                ("sample_aspect_num", C.c_int), ("sample_aspect_den", C.c_int),
                ("display_aspect_num", C.c_int), ("display_aspect_den", C.c_int),
                ("colorspace", C.c_int), ("is_explicit", C.c_int)]


class EventData(C.Structure):
    """mlt_event_data: a union of an int and a pointer in a struct (ctypes takes no union by value; the pointer alone is passed the same way)."""
    _fields_ = [("p", C.c_void_p)]


LISTENER = C.CFUNCTYPE(None, P, P, EventData)          # mlt_listener: (the object, the listener's data, the event's)
IMAGE_RGBA = 2          # mlt_image_rgba
AUDIO_S16 = 1           # mlt_audio_s16


class Mlt:
    def __init__(self):
        require()
        loc = locate()
        if loc["bin"]:
            os.add_dll_directory(loc["bin"])
            if getattr(sys, "frozen", False):
                # built (build_exec.bat), the launcher's DLL folder holds the built-in Python's
                # DLLs: MLT loading its plugins must find Kdenlive's own first
                C.windll.kernel32.SetDllDirectoryW(loc["bin"])
        self.lib = C.CDLL(loc["lib"])
        L = self.lib

        def fn(name, res, *args):
            f = getattr(L, name)
            f.restype, f.argtypes = res, list(args)
            return f

        self.factory_init = fn("mlt_factory_init", P, C.c_char_p)
        self.profile_init = fn("mlt_profile_init", C.POINTER(Profile), C.c_char_p)
        self.factory_producer = fn("mlt_factory_producer", P, C.POINTER(Profile), C.c_char_p, C.c_char_p)
        self.factory_consumer = fn("mlt_factory_consumer", P, C.POINTER(Profile), C.c_char_p, C.c_char_p)
        self.producer_seek = fn("mlt_producer_seek", C.c_int, P, C.c_int)
        self.producer_position = fn("mlt_producer_position", C.c_int, P)
        self.producer_get_length = fn("mlt_producer_get_length", C.c_int, P)
        self.producer_close = fn("mlt_producer_close", None, P)
        self.service_get_frame = fn("mlt_service_get_frame", C.c_int, P, C.POINTER(P), C.c_int)
        self.frame_get_image = fn("mlt_frame_get_image", C.c_int, P, C.POINTER(C.POINTER(C.c_uint8)),
                                  C.POINTER(C.c_int), C.POINTER(C.c_int), C.POINTER(C.c_int), C.c_int)
        self.frame_get_audio = fn("mlt_frame_get_audio", C.c_int, P, C.POINTER(P), C.POINTER(C.c_int),
                                  C.POINTER(C.c_int), C.POINTER(C.c_int), C.POINTER(C.c_int))
        self.frame_close = fn("mlt_frame_close", None, P)
        self.audio_samples = fn("mlt_audio_calculate_frame_samples", C.c_int, C.c_float, C.c_int, C.c_int64)
        self.properties_get = fn("mlt_properties_get", C.c_char_p, P, C.c_char_p)
        self.cut_parent = fn("mlt_producer_cut_parent", P, P)
        self.playlist_count = fn("mlt_playlist_count", C.c_int, P)
        self.playlist_get_clip = fn("mlt_playlist_get_clip", P, P, C.c_int)
        self.tractor_multitrack = fn("mlt_tractor_multitrack", P, P)
        self.multitrack_count = fn("mlt_multitrack_count", C.c_int, P)
        self.multitrack_track = fn("mlt_multitrack_track", P, P, C.c_int)
        self.properties_set = fn("mlt_properties_set", C.c_int, P, C.c_char_p, C.c_char_p)
        self.consumer_connect = fn("mlt_consumer_connect", C.c_int, P, P)
        self.consumer_start = fn("mlt_consumer_start", C.c_int, P)
        self.consumer_stop = fn("mlt_consumer_stop", C.c_int, P)
        self.consumer_is_stopped = fn("mlt_consumer_is_stopped", C.c_int, P)
        self.consumer_close = fn("mlt_consumer_close", None, P)
        self.events_listen = fn("mlt_events_listen", P, P, P, C.c_char_p, LISTENER)
        self.event_block = fn("mlt_event_block", None, P)
        if not self.factory_init(loc["repository"].encode() if loc["repository"] else None):
            raise RuntimeError("mlt_factory_init failed")

    def get(self, obj, key):
        return (self.properties_get(obj, key.encode()) or b"").decode("utf-8", "replace")

    def files(self, tractor):
        """The producers that read something, wherever they are in the tractor (each once)."""
        out, seen, todo = [], set(), [(tractor, "<tractor>")]        # (one loaded from XML has that file as its resource)
        while todo:
            producer, kind = todo.pop()
            producer = self.cut_parent(producer)
            if producer in seen:
                continue
            seen.add(producer)
            kind = kind or self.get(producer, "resource")
            if kind == "<tractor>":
                tracks = self.tractor_multitrack(producer)
                todo += [(self.multitrack_track(tracks, i), None) for i in range(self.multitrack_count(tracks))]
            elif kind == "<playlist>":
                todo += [(self.playlist_get_clip(producer, i), None) for i in range(self.playlist_count(producer))]
            else:
                out.append(producer)
        return out

    def set(self, obj, **props):
        for k, v in props.items():
            self.properties_set(obj, k.encode(), str(v).encode())
