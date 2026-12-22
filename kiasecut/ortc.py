"""onnxruntime without its Python package: the little of it AI 去背 (matting.py) uses, through its C library by ctypes.

There is no onnxruntime for Python on Android; its C library (libonnxruntime.so, from Microsoft's onnxruntime-android package) is
packed with the app instead (android/). The names are the package's own, so matting.py uses whichever is there:

    so = ortc.SessionOptions(); so.intra_op_num_threads = 6
    answer = ortc.InferenceSession(path, so).run(None, {"input_image": array})      # [array, ...]

The C interface is one table of functions, only ever added to at its end: API gives the place of those used here in it.
KIASECUT_ONNXRUNTIME names another library file to load (the tests: the one of the Python package)."""
import ctypes as C
import os
import sys
import threading

import numpy as np

API_VERSION = 25                         # (what matting.ORT_LEAST needs: an older library says no)
P = C.c_void_p
API = {"GetErrorMessage": 2, "CreateEnv": 3, "DisableTelemetryEvents": 6, "CreateSession": 7, "Run": 9, "CreateSessionOptions": 10, "DisableMemPattern": 17,
       "DisableCpuMemArena": 19, "SetSessionLogSeverityLevel": 22, "SetIntraOpNumThreads": 24, "SessionGetInputCount": 30,
       "SessionGetOutputCount": 31, "SessionGetInputName": 36, "SessionGetOutputName": 37, "CreateTensorWithDataAsOrtValue": 49,
       "GetTensorMutableData": 51, "GetTensorElementType": 60, "GetDimensionsCount": 61, "GetDimensions": 62, "GetTensorTypeAndShape": 65,
       "CreateCpuMemoryInfo": 69, "AllocatorFree": 76, "GetAllocatorWithDefaultOptions": 78, "ReleaseStatus": 93, "ReleaseMemoryInfo": 94,
       "ReleaseSession": 95, "ReleaseValue": 96, "ReleaseTensorTypeAndShapeInfo": 99, "ReleaseSessionOptions": 100, "AddSessionConfigEntry": 130}
ARGS = {"GetErrorMessage": (P,), "CreateEnv": (C.c_int, C.c_char_p, P), "CreateSession": (P, P, P, P),
        "Run": (P, P, P, P, C.c_size_t, P, C.c_size_t, P), "CreateSessionOptions": (P,), "DisableMemPattern": (P,), "DisableCpuMemArena": (P,),
        "SetSessionLogSeverityLevel": (P, C.c_int), "SetIntraOpNumThreads": (P, C.c_int), "SessionGetInputCount": (P, P),
        "SessionGetOutputCount": (P, P), "SessionGetInputName": (P, C.c_size_t, P, P), "SessionGetOutputName": (P, C.c_size_t, P, P),
        "CreateTensorWithDataAsOrtValue": (P, P, C.c_size_t, P, C.c_size_t, C.c_int, P), "GetTensorMutableData": (P, P),
        "GetTensorElementType": (P, P), "GetDimensionsCount": (P, P), "GetDimensions": (P, P, C.c_size_t), "GetTensorTypeAndShape": (P, P),
        "CreateCpuMemoryInfo": (C.c_int, C.c_int, P), "AllocatorFree": (P, P), "GetAllocatorWithDefaultOptions": (P,),
        "AddSessionConfigEntry": (P, C.c_char_p, C.c_char_p)}
TYPES = {1: np.float32, 2: np.uint8, 3: np.int8, 6: np.int32, 7: np.int64, 9: np.bool_, 10: np.float16, 11: np.float64}      # ONNXTensorElementDataType
NUMBERS = {np.dtype(t): n for n, t in TYPES.items()}

_lock = threading.Lock()
_lib = None                              # the _Library, once it was asked for
_failed = None                           # why there is none


class OrtError(Exception):
    pass


def _names():
    if os.environ.get("KIASECUT_ONNXRUNTIME"):
        return [os.environ["KIASECUT_ONNXRUNTIME"]]
    return ["libonnxruntime.so"] if sys.platform == "android" else []


class _Library:
    def __init__(self, name):
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"                      # (before it is loaded: matting.runtime)
        dll = C.CDLL(name)
        dll.OrtGetApiBase.restype = P
        base = C.cast(C.c_void_p(dll.OrtGetApiBase()), C.POINTER(P))
        self.version = C.CFUNCTYPE(C.c_char_p)(base[1])().decode()
        table = C.CFUNCTYPE(P, C.c_uint32)(base[0])(API_VERSION)
        if not table:
            raise OrtError(f"onnxruntime {self.version} has no API {API_VERSION}")
        table = C.cast(C.c_void_p(table), C.POINTER(P))
        self.fn = {}
        for name, at in API.items():
            out = None if name.startswith("Release") else C.c_char_p if name == "GetErrorMessage" else P
            self.fn[name] = C.CFUNCTYPE(out, *ARGS.get(name, (P,)))(table[at])
        self.env = self.made("CreateEnv", 3, b"kiasecut")
        self.call("DisableTelemetryEvents", self.env)
        self.memory = self.made("CreateCpuMemoryInfo", 1, 0)           # (OrtArenaAllocator, OrtMemTypeDefault: the CPU's)
        self.allocator = self.made("GetAllocatorWithDefaultOptions")

    def call(self, name, *args):
        """Call a function that answers with a status: nothing when it went well, or an OrtError."""
        status = self.fn[name](*args)
        if status:
            said = (self.fn["GetErrorMessage"](status) or b"").decode("utf-8", "replace")
            self.fn["ReleaseStatus"](status)
            raise OrtError(said)

    def made(self, name, *args, kind=P):
        """What a function gives through its last argument."""
        out = kind()
        self.call(name, *args, C.byref(out))
        return out.value

    def name_of(self, which, session, i):
        got = self.made(which, session, i, self.allocator)
        try:
            return C.string_at(got)
        finally:
            self.call("AllocatorFree", self.allocator, got)


def library():
    """The library, loaded the first time; OrtError when it is not there."""
    global _lib, _failed
    with _lock:
        if _lib is None and _failed is None:
            _failed = "no library"
            for name in _names():
                try:
                    _lib, _failed = _Library(name), None
                    break
                except (OSError, AttributeError, OrtError) as exc:
                    _failed = str(exc)
        if _lib is None:
            raise OrtError(_failed)
        return _lib


def available():
    try:
        library()
    except OrtError:
        return False
    return True


def __getattr__(name):
    if name == "__version__":
        return library().version
    raise AttributeError(name)


class SessionOptions:
    log_severity_level = 2
    intra_op_num_threads = 0
    enable_cpu_mem_arena = True
    enable_mem_pattern = True

    def __init__(self):
        self.config = {}

    def add_session_config_entry(self, key, value):
        self.config[key] = value


class InferenceSession:
    """A model; run() may be called from any thread."""

    def __init__(self, path, options=None, providers=None):
        lib = self.lib = library()
        so = options or SessionOptions()
        self.handle = None
        made = lib.made("CreateSessionOptions")
        try:
            lib.call("SetSessionLogSeverityLevel", made, so.log_severity_level)
            lib.call("SetIntraOpNumThreads", made, so.intra_op_num_threads)
            if not so.enable_cpu_mem_arena:
                lib.call("DisableCpuMemArena", made)
            if not so.enable_mem_pattern:
                lib.call("DisableMemPattern", made)
            for k, v in so.config.items():
                lib.call("AddSessionConfigEntry", made, k.encode(), v.encode())
            where = C.create_unicode_buffer(path) if sys.platform == "win32" else C.create_string_buffer(os.fsencode(path))
            self.handle = lib.made("CreateSession", lib.env, where, made)
        finally:
            lib.fn["ReleaseSessionOptions"](made)
        self.inputs = [lib.name_of("SessionGetInputName", self.handle, i)
                       for i in range(lib.made("SessionGetInputCount", self.handle, kind=C.c_size_t))]
        self.outputs = [lib.name_of("SessionGetOutputName", self.handle, i)
                        for i in range(lib.made("SessionGetOutputCount", self.handle, kind=C.c_size_t))]

    def __del__(self):
        handle, self.handle = getattr(self, "handle", None), None
        if handle:
            try:
                self.lib.fn["ReleaseSession"](handle)
            except Exception:                    # (the interpreter is going away)
                pass

    def _array(self, value):
        """A copy of an output."""
        lib = self.lib
        info = lib.made("GetTensorTypeAndShape", value)
        try:
            kind = lib.made("GetTensorElementType", info, kind=C.c_int)
            n = lib.made("GetDimensionsCount", info, kind=C.c_size_t)
            dims = (C.c_int64 * n)()
            lib.call("GetDimensions", info, dims, n)
        finally:
            lib.fn["ReleaseTensorTypeAndShapeInfo"](info)
        if kind not in TYPES:
            raise OrtError(f"an output of type {kind}")
        shape, dtype = tuple(dims), np.dtype(TYPES[kind])
        size = int(np.prod(shape, dtype=np.int64)) * dtype.itemsize
        if not size:
            return np.empty(shape, dtype)
        return np.frombuffer(C.string_at(lib.made("GetTensorMutableData", value), size), dtype).reshape(shape).copy()

    def run(self, names, feeds, _options=None):
        """The outputs named (None: all of them) for feeds {input name: array}."""
        lib = self.lib
        wanted = [n.encode() for n in names] if names else self.outputs
        values, held = [], []
        outs = (P * len(wanted))()
        try:
            for a in feeds.values():
                a = np.ascontiguousarray(a)
                if a.dtype not in NUMBERS:
                    raise OrtError(f"an input of {a.dtype}")
                held.append(a)                       # (the library reads the array's own memory)
                shape = (C.c_int64 * a.ndim)(*a.shape)
                values.append(lib.made("CreateTensorWithDataAsOrtValue", lib.memory, a.ctypes.data, a.nbytes, shape, a.ndim, NUMBERS[a.dtype]))
            keys = (C.c_char_p * len(feeds))(*(k.encode() for k in feeds))
            lib.call("Run", self.handle, None, keys, (P * len(values))(*values), len(values), (C.c_char_p * len(wanted))(*wanted), len(wanted), outs)
            return [self._array(v) for v in outs]
        finally:
            for v in values + [v for v in outs if v]:
                lib.fn["ReleaseValue"](v)
