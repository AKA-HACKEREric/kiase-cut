"""AI 降噪: Intel Open Image Denoise (OIDN, Apache-2.0) - the neural network Blender's Denoise node uses - on a picture, on the CPU (or
the card OIDN finds). It is not packed with the app: the library is looked for where the system keeps it (Blender's packages bring it)
and in the app's data folder. Pure numpy + ctypes; a picture worked out is kept (by what it holds), so a stopped playhead, a frame
seen again, or the same picture under another effect is not worked out again."""
import ctypes
import glob
import hashlib
import os
import sys
import threading
from collections import OrderedDict

import numpy as np

QUALITY = {"快": 4, "平衡": 5, "高": 6}          # OIDN_QUALITY_FAST / BALANCED / HIGH
KEEP = 6                                       # pictures kept (a 1080p one: 25 MB in, 25 MB out)
_lock = threading.Lock()
_lib = []
_device = []
_kept = OrderedDict()


def _names():
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.join(os.path.expanduser("~"), ".local", "share", "KiaseCut", "oidn")
    if sys.platform == "win32":
        pats = [os.path.join(d, "OpenImageDenoise.dll") for d in (here, data, os.path.join(data, "bin"))]
    elif sys.platform == "darwin":
        pats = [os.path.join(d, "libOpenImageDenoise*.dylib") for d in (here, data, os.path.join(data, "lib"))]
    else:
        pats = [os.path.join(d, "libOpenImageDenoise.so*") for d in (here, data, os.path.join(data, "lib"))]
    found = [p for pat in pats for p in sorted(glob.glob(pat))]
    sys_name = None
    if sys.platform != "android":              # (Android's ctypes.util wants its `android` module, which the APK does not have)
        from ctypes.util import find_library
        sys_name = find_library("OpenImageDenoise")
    return found + ([sys_name] if sys_name else [])


def library():
    """The loaded OIDN library, or None when there is none."""
    if not _lib:
        lib = None
        for name in _names():
            try:
                lib = ctypes.CDLL(name)
                break
            except OSError:
                continue
        if lib is not None:
            lib.oidnNewDevice.restype = ctypes.c_void_p
            lib.oidnNewDevice.argtypes = [ctypes.c_int]
            lib.oidnCommitDevice.argtypes = [ctypes.c_void_p]
            lib.oidnNewFilter.restype = ctypes.c_void_p
            lib.oidnNewFilter.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            lib.oidnSetSharedFilterImage.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t,
                                                     ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t]
            lib.oidnSetFilterBool.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_bool]
            lib.oidnSetFilterInt.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            lib.oidnCommitFilter.argtypes = [ctypes.c_void_p]
            lib.oidnExecuteFilter.argtypes = [ctypes.c_void_p]
            lib.oidnReleaseFilter.argtypes = [ctypes.c_void_p]
            lib.oidnGetDeviceError.restype = ctypes.c_int
            lib.oidnGetDeviceError.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
        _lib.append(lib)
    return _lib[0]


def available():
    return library() is not None


def _dev():
    if not _device:
        lib = library()
        dev = lib.oidnNewDevice(0)                     # (OIDN_DEVICE_TYPE_DEFAULT: the fastest it finds)
        lib.oidnCommitDevice(dev)
        _device.append(dev)
    return _device[0]


def denoise(rgb, quality="平衡", linear=False):
    """rgb (H x W x 3 float32, 0 - 1 sRGB-encoded; linear: linear light, may pass 1) with the noise taken out; rgb itself when there
    is no library. Kept by what it holds (KEEP of them)."""
    lib = library()
    if lib is None:
        return rgb
    rgb = np.ascontiguousarray(rgb, np.float32)
    key = (hashlib.blake2b(rgb.data, digest_size=16).digest(), rgb.shape, quality, linear)
    with _lock:
        got = _kept.get(key)
        if got is not None:
            _kept.move_to_end(key)
            return got
        h, w = rgb.shape[:2]
        out = np.empty_like(rgb)
        dev = _dev()
        f = lib.oidnNewFilter(dev, b"RT")
        try:
            for name, arr in ((b"color", rgb), (b"output", out)):
                lib.oidnSetSharedFilterImage(f, name, arr.ctypes.data, 3, w, h, 0, 12, w * 12)        # (OIDN_FORMAT_FLOAT3)
            lib.oidnSetFilterBool(f, b"hdr", bool(linear))
            lib.oidnSetFilterBool(f, b"srgb", False)
            lib.oidnSetFilterInt(f, b"quality", QUALITY.get(quality, 5))
            lib.oidnCommitFilter(f)
            lib.oidnExecuteFilter(f)
            msg = ctypes.c_char_p()
            if lib.oidnGetDeviceError(dev, ctypes.byref(msg)):
                raise RuntimeError((msg.value or b"").decode("utf-8", "replace"))
        finally:
            lib.oidnReleaseFilter(f)
        _kept[key] = out
        while len(_kept) > KEEP:
            _kept.popitem(last=False)
        return out


def denoise_rgba8(arr, quality="平衡"):
    """denoise on a premultiplied RGBA uint8 picture (H x W x 4): a new one."""
    a = arr[..., 3:].astype(np.float32) / 255.0
    rgb = arr[..., :3].astype(np.float32) / 255.0 / np.maximum(a, 1e-6)
    out = denoise(np.clip(rgb, 0.0, 1.0), quality)
    res = arr.copy()
    res[..., :3] = (np.clip(out, 0.0, 1.0) * a * 255.0 + 0.5).astype(np.uint8)
    return res
