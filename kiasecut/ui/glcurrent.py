"""Qt's idea of which OpenGL context is current, kept true on the UI thread.

The program's own OpenGL work (filters, the GPU compositor, thumbnails: moderngl contexts of their own) also runs on the UI
thread. Making one of those contexts (create_standalone_context makes it current), entering and leaving one (`with ctx:` ends
with no context current at all) or releasing one changes the thread's current context behind Qt's back: Qt still takes its
own context for current, and its window compositor (QRhi) skips the makeCurrent it thinks needless - the next window update
draws with the wrong context, or none, and the preview and the node editor (QOpenGLWidgets) come out black until something
else happens to make Qt's context current again. On Wayland (EGL) this was the preview going black now and then, with no
error anywhere.

install() wraps those moderngl calls. On the UI thread each marks that Qt may be wrong; leaving and releasing a context then
tell Qt at once that its context is no longer current (doneCurrent: it makes it current again when it next draws), and a
window about to be drawn (UpdateRequest, Expose) does the same if anything else happened since - a context just made stays
current for the code that made it until then. Other threads are left alone (Qt has no context current there)."""
import threading

_installed = False
_stale = False                   # moderngl did something to the UI thread's current context since Qt was last told


def _ui_thread():
    return threading.current_thread() is threading.main_thread()


def forget():
    """On the UI thread: Qt's context is let go of (it makes it current again when it next draws)."""
    global _stale
    if not _ui_thread():
        return
    _stale = False
    from PySide6.QtGui import QOpenGLContext
    cur = QOpenGLContext.currentContext()
    if cur is not None:
        cur.doneCurrent()


def _mark():
    global _stale
    if _ui_thread():
        _stale = True


def install(app):
    """Wrap moderngl's context making, entering, leaving and releasing, and watch app's windows being drawn (once). Without
    moderngl: nothing to do."""
    global _installed
    if _installed:
        return
    try:
        import moderngl
    except ImportError:
        return
    _installed = True
    make, enter, leave, release = (moderngl.create_standalone_context, moderngl.Context.__enter__, moderngl.Context.__exit__,
                                   moderngl.Context.release)

    def create_standalone_context(*a, **kw):
        ctx = make(*a, **kw)
        _mark()
        return ctx

    def __enter__(self):
        _mark()
        return enter(self)

    def __exit__(self, *a):
        out = leave(self, *a)
        forget()
        return out

    def release_(self, *a, **kw):
        out = release(self, *a, **kw)
        forget()
        return out

    moderngl.create_standalone_context = create_standalone_context
    moderngl.Context.__enter__ = __enter__
    moderngl.Context.__exit__ = __exit__
    moderngl.Context.release = release_

    from PySide6.QtCore import QEvent
    from . import appevents

    def drawn(_obj, _e):
        if _stale:
            forget()
        return False
    appevents.watch(app, (QEvent.UpdateRequest, QEvent.Expose), drawn, first=True)
