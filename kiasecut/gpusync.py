"""Waiting for the GPU without holding Python's lock.

moderngl keeps the GIL through every call, so Context.finish() - which blocks until the GPU has drawn what was asked of it - froze
the whole program (the UI thread too) for as long as a heavy frame took. glFinish called through ctypes lets the other threads run
while the render thread waits.
"""
import ctypes
import sys

_finish = None
_flush = None
_tried = False


def _load():
    global _finish, _flush, _tried
    _tried = True
    names = {"win32": ["opengl32"], "darwin": ["/System/Library/Frameworks/OpenGL.framework/OpenGL"],
             "android": ["libGLESv3.so", "libGLESv2.so"]}.get(sys.platform, ["libGL.so.1", "libGLESv2.so.2", "libEGL.so.1"])
    find_library = None
    if sys.platform != "android":              # (Android's ctypes.util wants its `android` module, which the APK does not have; its names are loaded as they are)
        from ctypes.util import find_library   # (not `import ctypes.util`: in a function that makes `ctypes` local, and unbound where this is skipped)
    for n in names:
        try:
            if "/" in n or sys.platform == "android":
                lib = ctypes.CDLL(n)
            else:
                lib = ctypes.CDLL(find_library(n.split(".")[0].replace("lib", "")) or n)
            fn = lib.glFinish
            fn.restype, fn.argtypes = None, []
            _finish = fn
            try:
                # (glFlush comes back at once, so it is called without letting go of Python's lock - ctypes.PyDLL: letting go of
                #  it ten times a frame, the render thread waited each time for a thread that was converting a picture to
                #  finish its piece, and a 20 ms frame took 130 ms while pictures were decoded ahead)
                fl = ctypes.PyDLL(lib._name).glFlush
                fl.restype, fl.argtypes = None, []
                _flush = fl
            except (OSError, AttributeError):
                pass
            return
        except (OSError, AttributeError):
            continue


def finish(ctx):
    """ctx.finish() with the GIL let go while the GPU works (ctx must be current on this thread, as it is for ctx.finish())."""
    if not _tried:
        _load()
    if _finish is None:
        ctx.finish()
    else:
        _finish()


def flush(ctx):
    """What has been asked of the GPU so far is sent to it now (glFlush): it starts on it while the program goes on working out
    what comes next, instead of beginning the whole frame when the frame is waited for (ctx must be current on this thread)."""
    if not _tried:
        _load()
    if _flush is not None:
        _flush()


def read(obj, *args, **kw):
    """obj.read(...) of a texture or framebuffer after waiting for the GPU without the GIL (the read itself then only copies)."""
    finish(obj.ctx)
    return obj.read(*args, **kw)
