"""glcurrent: the program's own GL work on the UI thread (moderngl contexts) leaves Qt knowing that its context is no longer
current - else Qt's window compositor skips making it current and draws the preview black."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtGui import QOffscreenSurface, QOpenGLContext  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut.ui import glcurrent  # noqa: E402

try:
    import moderngl
except ImportError:
    moderngl = None


class Current(unittest.TestCase):
    def setUp(self):
        if moderngl is None:
            self.skipTest("no moderngl")
        glcurrent.install(APP)
        self.qt = QOpenGLContext()
        self.surf = QOffscreenSurface()
        self.surf.create()
        if not self.qt.create() or not self.qt.makeCurrent(self.surf):
            self.skipTest("no OpenGL context of Qt's here")
        try:
            self.m = moderngl.create_standalone_context(backend="egl")
        except Exception as exc:
            self.skipTest(f"no EGL context: {exc}")

    def tearDown(self):
        if getattr(self, "m", None) is not None:
            self.m.release()

    def test_a_context_just_made_stays_usable_and_a_window_update_tells_qt(self):
        self.m.buffer(reserve=16)                                   # (used at once, without `with`, as GL() does)
        self.assertTrue(glcurrent._stale)
        self.assertIsNotNone(QOpenGLContext.currentContext())
        APP.sendEvent(APP, QEvent(QEvent.UpdateRequest))            # (a window about to be drawn)
        self.assertIsNone(QOpenGLContext.currentContext())
        self.assertFalse(glcurrent._stale)

    def test_leaving_a_context_tells_qt_at_once(self):
        self.qt.makeCurrent(self.surf)
        with self.m:
            self.m.buffer(reserve=16)
        self.assertIsNone(QOpenGLContext.currentContext())
        self.assertTrue(self.qt.makeCurrent(self.surf))             # (Qt makes its own current again, as it draws)


if __name__ == "__main__":
    unittest.main()


class Detect(unittest.TestCase):
    def test_a_context_of_its_own_for_qts_current_one(self):
        """sharedgl.detect: moderngl for the context current on this thread - EGL or GLX - a new one each time, the
        program's default context left alone."""
        if moderngl is None:
            self.skipTest("no moderngl")
        from kiasecut import sharedgl
        qt, surf = QOpenGLContext(), QOffscreenSurface()
        surf.create()
        if not qt.create() or not qt.makeCurrent(surf):
            self.skipTest("no OpenGL context of Qt's here")
        before = moderngl._store.default_context
        a, b = sharedgl.detect(), sharedgl.detect()
        self.assertIsNot(a, b)
        self.assertIs(moderngl._store.default_context, before)
        tex = a.texture((4, 4), 4)
        tex.write(bytes(range(64)))
        self.assertEqual(tex.read(), bytes(range(64)))
