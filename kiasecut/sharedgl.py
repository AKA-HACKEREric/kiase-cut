"""A GL context for the player's thread that shares its textures with Qt's own (the preview's).

The player draws a frame into a texture. Normally it reads the pixels back to the CPU and the
preview uploads them again to draw them; here the preview draws that very texture (preview.py), so
nothing crosses to the CPU. That works as the contexts are in one share group: run() sets
Qt.AA_ShareOpenGLContexts (every QOpenGLWidget's context shares with QOpenGLContext.globalShareContext())
and this module makes the player's context share with it too, with moderngl attached to it.

ENABLED: the program wants it (設定 "預覽直接用 GPU 貼圖", set by main_window.run before the window);
nothing else changes while it is off.
"""
import os
import sys
import threading

ENABLED = False
_surface = None                    # the player context's surface: made on the UI thread (prepare)
_kept = {}                         # thread id -> its QOpenGLContext (it must outlive the moderngl context)


def wanted(setting=True):
    """Whether the zero-copy preview is to be tried at all: desktop OpenGL with moderngl, and not switched off."""
    if not setting or os.environ.get("KIASECUT_PREVIEW_DIRECT", "1") == "0":
        return False
    if sys.platform == "android" or os.environ.get("KIASECUT_GLES") == "1":
        return False
    try:
        import moderngl                                          # noqa: F401
    except ImportError:
        return False
    import importlib.util                                        # (QOpenGLWidget is there: looked up, not imported - a core module loads no widgets, LIB.md)
    return importlib.util.find_spec("PySide6.QtOpenGLWidgets") is not None


def widgets_supported():
    """Whether Qt's platform can show a QOpenGLWidget: not offscreen or minimal (tests, headless runs), where Qt says
    "QOpenGLWidget is not supported on this platform" and yet gives the widget a GL context (GLX where there is an X
    display) - one that is never shown, and that the text a QPainter drew in it ties to the program's fonts: when the
    font cache is cleared later (QFontDatabase.addApplicationFont), the GL glyph caches make that context current
    again, and a GLX BadAccess ends the program. Asked before the QApplication too (QT_QPA_PLATFORM then)."""
    from PySide6.QtGui import QGuiApplication
    name = QGuiApplication.platformName() if QGuiApplication.instance() is not None else os.environ.get("QT_QPA_PLATFORM", "")
    return name.split(":")[0].strip().lower() not in ("offscreen", "minimal", "minimalegl", "vnc")


def configure_application():
    """Before the QApplication: one share group for all of Qt's GL contexts, and a core 3.3 default format (what moderngl needs)."""
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtGui import QSurfaceFormat
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)      # (QApplication's setAttribute is this one: no widgets needed, LIB.md)
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    if _on_wayland():
        # (the UI thread does not wait for the screen after each paint of the window: while playing it stood still 11 ms of every
        # 16. Nothing tears on Wayland: the compositor shows whole frames only. Elsewhere the wait stays)
        fmt.setSwapInterval(0)
    QSurfaceFormat.setDefaultFormat(fmt)


def _on_wayland():
    """Whether Qt is going to use Wayland (asked before the QApplication: its platform is not known yet)."""
    if not sys.platform.startswith("linux"):
        return False
    asked = os.environ.get("QT_QPA_PLATFORM", "").split(";")[0].split(":")[0].strip().lower()
    return asked.startswith("wayland") if asked else bool(os.environ.get("WAYLAND_DISPLAY"))


def widget_format():
    """The format of a QOpenGLWidget (4 x multisampling on the default format)."""
    from PySide6.QtGui import QSurfaceFormat
    fmt = QSurfaceFormat(QSurfaceFormat.defaultFormat())
    fmt.setSamples(4)
    return fmt


def prepare():
    """On the UI thread, after the QApplication: the surface the player's context is made current on."""
    global _surface
    from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
    share = QOpenGLContext.globalShareContext()
    if share is None:
        raise RuntimeError("no shared OpenGL context")
    _surface = QOffscreenSurface()
    _surface.setFormat(share.format())
    _surface.create()
    if not _surface.isValid():
        raise RuntimeError("no offscreen surface")


def detect():
    """A moderngl context of its own for the OpenGL context current on this thread (Qt's), EGL (Wayland, xcb with EGL) or
    GLX (X11) alike. moderngl.create_context() was used: it hands every caller after the first the first one's context
    object (one per program, whatever the thread), and asks GLX for the context when it does make one - which under Wayland
    there is none of ("glXGetCurrentContext: cannot detect OpenGL context"), so the preview's textures were never shown
    there. moderngl's own loader (_moderngl.DefaultLoader: EGL's current context first, else GLX's) is used here, for a new
    context each time, the program's default one left as it was."""
    import moderngl
    try:
        from _moderngl import DefaultLoader
        store = moderngl._store
    except (ImportError, AttributeError):                         # (another moderngl: its own way)
        return moderngl.create_context()
    with _detecting:
        before = store.default_context
        try:
            moderngl.init_context(_loader(DefaultLoader))
            return store.default_context
        finally:
            store.default_context = before


_detecting = threading.Lock()
_found = {}                        # library name -> where it is (ctypes.util.find_library's answer)


def _loader(make):
    """make() - moderngl's loader - with the libraries it looks for found once: each loader asked ctypes.util.find_library
    again, which starts ldconfig (a quarter of a second, more on a busy machine) - the player's context at start-up, then
    the timeline's at its first paint, in the middle of opening a project."""
    import ctypes.util
    real = ctypes.util.find_library

    def find(name):
        if name not in _found:
            _found[name] = real(name)
        return _found[name]
    ctypes.util.find_library = find
    try:
        return make()
    finally:
        ctypes.util.find_library = real


def make_context():
    """(moderngl, a moderngl context) made current on this thread, in Qt's share group; raises when that cannot be."""
    import moderngl
    from PySide6.QtGui import QOpenGLContext
    if _surface is None:
        raise RuntimeError("sharedgl.prepare() was not called")
    share = QOpenGLContext.globalShareContext()
    qc = QOpenGLContext()
    qc.setFormat(share.format())
    qc.setShareContext(share)
    if not qc.create() or not qc.makeCurrent(_surface):
        raise RuntimeError("cannot make the shared OpenGL context")
    ctx = detect()
    try:
        ctx.gc_mode = "context_gc"              # (what is dropped without release() is freed at fx.sweep: moderngl's default never frees it)
    except Exception:
        pass
    _kept[threading.get_ident()] = qc
    return moderngl, ctx
