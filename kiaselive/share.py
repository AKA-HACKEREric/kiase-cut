"""OBS's pictures (Direct3D 11 textures it shares: plugin/feeds.c) opened in OpenGL, on the graphics card all the way: WGL_NV_DX_interop,
which NVIDIA's, AMD's and Intel's drivers have. Through the computer's memory a 1080p picture took 4 ms each way on a slow bus.

Opener belongs to one OpenGL context and is used in its thread only. Whatever does not work - OBS draws with another graphics card, no
such extension - raises Unshared: the pictures then come through memory (feeds.py)."""
import ctypes as C
import sys
import uuid

GONE_AFTER = 120                           # (copies made: textures not used for so many of them are let go)
TEXTURE_2D = 0x0DE1


class Unshared(Exception):
    pass


def _guid(s):
    return (C.c_ubyte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)


def method(obj, index, *types):
    """Method `index` of a COM object."""
    table = C.cast(C.cast(obj, C.POINTER(C.c_void_p))[0], C.POINTER(C.c_void_p))
    return C.WINFUNCTYPE(C.c_long, C.c_void_p, *types)(table[index])


def release(obj):
    method(obj, 2)(obj)


def device():
    """A Direct3D 11 device on the first graphics card, and its context."""
    dev, context = C.c_void_p(), C.c_void_p()
    HARDWARE, BGRA, SDK = 1, 0x20, 7
    got = C.WinDLL("d3d11").D3D11CreateDevice(None, HARDWARE, None, BGRA, None, 0, SDK, C.byref(dev), None, C.byref(context))
    if got < 0:
        raise Unshared(f"D3D11CreateDevice {got & 0xffffffff:#x}")
    return dev, context


class Opener:
    def __init__(self, ctx):
        """(ctx: moderngl's, current.)"""
        if sys.platform != "win32":
            raise Unshared("Windows only")
        self.ctx, self.open_, self.used = ctx, {}, 0
        gl = self.gl = C.WinDLL("opengl32")
        gl.wglGetProcAddress.restype, gl.wglGetProcAddress.argtypes = C.c_void_p, [C.c_char_p]
        P, I, U = C.c_void_p, C.c_int, C.c_uint

        def fn(name, result, *types):
            at = gl.wglGetProcAddress(name)
            if not at:
                raise Unshared(f"no {name.decode()}")
            return C.WINFUNCTYPE(result, *types)(at)
        self.register = fn(b"wglDXRegisterObjectNV", P, P, P, U, U, U)
        self.unregister = fn(b"wglDXUnregisterObjectNV", I, P, P)
        self.lock = fn(b"wglDXLockObjectsNV", I, P, I, P)
        self.unlock = fn(b"wglDXUnlockObjectsNV", I, P, I, P)
        self.shut = fn(b"wglDXCloseDeviceNV", I, P)
        opened = fn(b"wglDXOpenDeviceNV", P, P)
        self.dev, self.context = device()
        self.interop = opened(self.dev)
        if not self.interop:
            raise Unshared("wglDXOpenDeviceNV")

    def _open(self, key):
        """The OpenGL side of a shared texture: (its handle for lock, a framebuffer to read it from, what to give back)."""
        handle, _, w, h = key
        there = C.c_void_p()
        got = method(self.dev, 28, C.c_void_p, C.c_void_p, C.c_void_p)(                       # OpenSharedResource, as an ID3D11Texture2D
            self.dev, C.c_void_p(handle), _guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c"), C.byref(there))
        if got < 0 or not there:
            raise Unshared(f"OpenSharedResource {got & 0xffffffff:#x}")
        name = C.c_uint()
        self.gl.glGenTextures(1, C.byref(name))
        ours = self.register(self.interop, there, name.value, TEXTURE_2D, 0)                  # (0: only read)
        if not ours:
            self.gl.glDeleteTextures(1, C.byref(name))
            release(there)
            raise Unshared("wglDXRegisterObjectNV")
        many = (C.c_void_p * 1)(ours)
        try:
            if not self.lock(self.interop, 1, many):
                raise Unshared("wglDXLockObjectsNV")
            tex = self.ctx.external_texture(name.value, (w, h), 4, 0, "f1")
            fbo = self.ctx.framebuffer(tex)
            self.unlock(self.interop, 1, many)
        except Exception as exc:
            self.unregister(self.interop, ours)
            self.gl.glDeleteTextures(1, C.byref(name))
            release(there)
            raise Unshared(str(exc)) from exc
        return [many, fbo, tex, name, there, 0]

    def _drop(self, key):
        many, fbo, tex, name, there, _ = self.open_.pop(key)
        fbo.release()
        self.unregister(self.interop, many[0])
        self.gl.glDeleteTextures(1, C.byref(name))
        release(there)

    def copy(self, key, tex):
        """The shared texture key (handle, ring, width, height) into tex, one of ctx's own of that size."""
        got = self.open_.get(key)
        if got is None:
            got = self.open_[key] = self._open(key)
        self.used += 1
        got[5] = self.used
        if not self.lock(self.interop, 1, got[0]):
            raise Unshared("wglDXLockObjectsNV")
        into = self.ctx.framebuffer(tex)
        try:
            self.ctx.copy_framebuffer(into, got[1])
        finally:
            into.release()
            self.unlock(self.interop, 1, got[0])
        for k in [k for k, v in self.open_.items() if self.used - v[5] > GONE_AFTER]:
            self._drop(k)

    def close(self):
        """(Its context current.)"""
        for k in list(self.open_):
            self._drop(k)
        self.shut(self.interop)
        release(self.context)
        release(self.dev)
