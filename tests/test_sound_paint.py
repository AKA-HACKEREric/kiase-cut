"""The 聲音 page and its pictures when painted again (a splitter or the wheel repaints them at every step): an
effect's curves are worked out once and kept, a spectrum is drawn with two points a pixel at most, not one for every bin,
and the editor under the page never shows through it."""
import gc
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QEventLoop, QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtWidgets import QApplication, QComboBox, QTreeWidget, QVBoxLayout, QWidget  # noqa: E402

from kiasecut import dsp, soundedit, soundfx  # noqa: E402
from kiasecut.ui.meter import Bars  # noqa: E402
from kiasecut.ui import look  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiasecut.ui.sound_visuals import Analysis, Response  # noqa: E402
from kiasecut.ui.sounddialog import BoxSpectrum  # noqa: E402
from test_soundedit import make  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()                       # (never the user's own Library and root folder)
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")


def run_for(seconds):
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()


def settle():
    for _ in range(5):
        APP.processEvents()


def pixels(image):
    im = image.convertToFormat(QImage.Format_RGB32)
    return np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.width(), 4).astype(int).copy()


def where(win, shown, right, wrong):
    """The first few of the wrong pixels: where, the colour shown and the right one, and the widget there."""
    said = []
    for y, x in np.argwhere(wrong)[:6].tolist():
        names, w = [], win.childAt(x, y)
        while w is not None and w is not win:
            names.append(f"{type(w).__name__} {w.objectName()} {w.geometry().getRect()}")
            w = w.parentWidget()
        said.append(f"({x}, {y}) {shown[y, x, :3].tolist()} for {right[y, x, :3].tolist()} in {' < '.join(names[:5])}")
    return "; ".join(said)


@unittest.skipIf(dsp.error(), "the sound effects library is not here")
class CurveTests(unittest.TestCase):
    def setUp(self):
        self.view = Response("eq")
        self.view.resize(400, 210)
        self.view.set_values(soundfx.values(soundfx.new_effect("eq", "e"), 0))
        real = self.view.fx.response
        self.asked = []

        def response(*a):
            self.asked.append(a)
            return real(*a)
        self.view.fx.response = response

    def test_painting_again_works_nothing_out(self):
        self.view.grab()
        first = len(self.asked)
        self.assertGreater(first, 0)
        self.view.feed(np.random.default_rng(1).standard_normal(Analysis.N).astype(np.float32))
        self.view.grab()
        self.assertEqual(len(self.asked), first)

    def test_a_value_or_the_size_does(self):
        self.view.grab()
        before = self.view.curve()
        self.view.set_values(dict(self.view.values, o2=1, g2=9.0))
        self.view.grab()
        self.assertNotEqual(self.view.curve(), before)
        n = len(self.asked)
        self.view.resize(500, 210)
        self.view.grab()
        self.assertGreater(len(self.asked), n)
        self.assertAlmostEqual(self.view.curve().elementAt(self.view.curve().elementCount() - 1).x, 500, delta=1)

    def test_the_curve_goes_where_the_response_says(self):
        self.view.set_values(dict(self.view.values, o2=1, f2=1000.0, g2=12.0))
        path = self.view.curve()
        self.assertEqual(path.elementCount(), len(self.view.hz))
        db = self.view.fx.response(self.view.hz, -1)
        for i in (0, 100, 239):
            self.assertAlmostEqual(path.elementAt(i).y, self.view.y_of(float(db[i])), places=3)


class ClosedShapeTests(unittest.TestCase):
    """What is filled under a curve starts and ends at the bottom: without its start it was filled up to a
    slanting line from the right end to the curve's first point."""

    def ends(self, path, w, h):
        first, last = path.elementAt(0), path.elementAt(path.elementCount() - 1)
        self.assertEqual((first.x, first.y), (0, h))
        self.assertEqual((last.x, last.y), (w, h))

    def test_the_spectrum(self):
        self.ends(Analysis().path(300, 100), 300, 100)

    def test_the_spectrum_of_a_level_node(self):
        w = BoxSpectrum()
        w.setMinimumSize(0, 0)
        w.resize(200, 100)
        self.ends(w._line(np.full(1025, -40.0)), 200, 100)


class SpectrumLineTests(unittest.TestCase):
    def test_two_points_a_pixel_at_most_and_the_loudest_of_it(self):
        w = BoxSpectrum()
        w.setMinimumSize(0, 0)
        w.resize(200, 100)
        levels = np.full(1025, -80.0)
        levels[600] = -3.0                          # (one loud bin among many that share its pixel)
        path = w._line(levels)
        self.assertLessEqual(path.elementCount(), 2 * 200 + 4)
        tops = [path.elementAt(i).y for i in range(path.elementCount())]
        self.assertAlmostEqual(min(tops), w.y_of(-3.0), places=3)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):                    # (the program's own look: without it Qt clips what the real window does not)
        look.apply(APP)

    def test_effect_library_puts_presets_on_the_selection(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1400, 900)
        win.show()
        win.set_project(make())
        win.set_audio_page(True)
        settle()
        page = win.audio_page
        page.select(("track", "t0"))
        lib = page.library
        top = [lib.tree.topLevelItem(i).text(0) for i in range(lib.tree.topLevelItemCount())]
        self.assertEqual(len(top), 3)
        built = lib.tree.topLevelItem(1).child(0).child(0)          # (the first built-in preset)
        lib.use(built)
        names = [e["effect"] for e in soundedit.chain(page.level(), ("track", "t0"))]
        self.assertEqual(names, [k for k, _v in soundfx.PRESETS[0][1][0][1]])
        lib.use(lib.tree.topLevelItem(2).child(0).child(0))         # (an effect)
        self.assertEqual(len(soundedit.chain(page.level(), ("track", "t0"))), len(names) + 1)
        page.save_preset(page.library_root(), "my one")
        self.assertEqual(lib.tree.topLevelItem(0).child(0).text(0), "my one")
        lib.search.setText("電話")
        self.assertTrue(any(not lib.tree.topLevelItem(1).child(0).child(i).isHidden() for i in range(6)))

    def test_a_sound_clip_has_its_effects_on_the_editor_page(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1400, 900)
        win.show()
        win.set_project(make())
        settle()
        clip = win.proj["tracks"][0]["clips"][0]
        win.timeline.select(clip)
        settle()
        cs = win.clip_sound
        self.assertEqual(cs.target, ("clip", "c1"))
        self.assertEqual(win.panels.docks["effects"].stack.currentIndex(), 0)
        self.assertEqual(win.effects_host.kind, "sound")
        cs.library.use(cs.library.tree.topLevelItem(1).child(0).child(0))      # (a built-in preset)
        settle()
        self.assertEqual(len(soundedit.chain(win.container(), ("clip", "c1"))), len(soundfx.PRESETS[0][1][0][1]))
        self.assertEqual(len(cs.chain.boxes), len(soundfx.PRESETS[0][1][0][1]))
        self.assertEqual(win.panels.docks["soundlib"].stack.currentIndex(), 0)   # (the presets show whatever is selected: they are dragged from)
        win.timeline.select(win.proj["tracks"][1]["clips"][0])                  # (a picture: nothing to show)
        settle()
        self.assertIsNone(cs.target)
        self.assertEqual(win.effects_host.kind, "visual")                     # (the same panel shows the picture's effects)
        self.assertEqual(win.panels.docks["soundlib"].stack.currentIndex(), 0)
        self.assertFalse(win.effects_host.bar.isVisible() and not win.effects_host.both)

    def test_library_items_can_be_dropped(self):
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from kiasecut.ui import sound_library as sl
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1400, 900)
        win.show()
        win.set_project(make())
        settle()
        win.timeline.select(win.proj["tracks"][0]["clips"][0])
        settle()
        lib = win.clip_sound.library
        item = lib.tree.topLevelItem(1).child(0).child(1)                  # (a built-in preset)
        entries = sl.entries_of(item.data(0, sl.KIND), item.data(0, sl.DATA))
        self.assertEqual(len(entries), len(soundfx.PRESETS[0][1][1][1]))
        md = QMimeData()
        md.setData(sl.SFXLIB_MIME, __import__("json").dumps(entries).encode())
        e = QDropEvent(QPointF(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
        win.clip_sound.chain.dropEvent(e)                                  # (on the chain)
        settle()
        self.assertEqual(len(soundedit.chain(win.container(), ("clip", "c1"))), len(entries))
        win.on_sound_fx_dropped(md.data(sl.SFXLIB_MIME).data().decode(), "c1")      # (on a clip of the timeline)
        self.assertEqual(len(soundedit.chain(win.container(), ("clip", "c1"))), 2 * len(entries))
        win.on_sound_fx_dropped(md.data(sl.SFXLIB_MIME).data().decode(), "p1")      # (on a picture: nothing)
        self.assertEqual(len(soundedit.chain(win.container(), ("clip", "c1"))), 2 * len(entries))

    def test_a_second_project_manager_is_not_opened_over_the_first(self):
        from unittest import mock
        from PySide6.QtWidgets import QDialog
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        first = QDialog()
        self.addCleanup(first.deleteLater)
        win._manager = first                                # (a manager is open: the editor window closed by hand asks for another)
        with mock.patch("kiasecut.ui.window_project.ProjectManager", side_effect=AssertionError("a second manager")):
            win.show_project_manager()
        self.assertTrue(first.isVisible())

    def test_nothing_of_the_editor_under_the_page_shows_through_it(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1400, 900)
        win.show()
        win.set_project(make())
        win.set_audio_page(True)
        settle()
        page = win.audio_page
        under = [w for w in win.findChildren(QWidget) if w is not page and not page.isAncestorOf(w)
                 and not w.isWindow() and w.isVisible()
                 and not any(w is bar or bar.isAncestorOf(w) for bar in (win.menuBar(), win.statusBar()))]
        self.assertGreater(len(under), 50)
        for w in under:                     # (each asks to be painted again, as it does when what it shows changes)
            w.update()
            settle()
        shown = pixels(win.screen().grabWindow(win.winId()).toImage())      # (what the window holds)
        right = pixels(win.grab().toImage())                                # (all of it painted anew, in order)
        top, bottom = page.y(), page.y() + page.height()
        wrong = (np.abs(shown - right).max(axis=2) > 12)[top:bottom]
        self.assertEqual(int(wrong.sum()), 0)
        quiet = list(page._quiet)
        self.assertTrue(quiet)
        win.set_audio_page(False)           # (back on the editor's page they are painted again)
        settle()
        self.assertEqual([type(w).__name__ for w in quiet if not w.updatesEnabled()], [])
        shown = pixels(win.screen().grabWindow(win.winId()).toImage())
        right = pixels(win.grab().toImage())
        self.assertEqual(int((np.abs(shown - right).max(axis=2) > 12)[top:bottom].sum()), 0)


class DragTests(unittest.TestCase):
    """A value dragged on the 聲音 page sends the project to the player at every move, and each time the page is
    shown again: nothing of the mixer, which did not change, may be styled or painted for that."""

    def test_a_tick_of_a_drag_leaves_the_mixer_alone(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1400, 900)
        win.show()
        win.set_project(make())
        win.set_audio_page(True)
        run_for(0.5)
        page = win.audio_page
        page.add_effect("eq", ("track", "t0"))
        page.select(("track", "t0"))            # (selected: its lines show)
        run_for(1.0)
        mixer = page.mixer_box
        seen = []

        class Watch(QObject):
            def eventFilter(self, obj, e):
                if e.type() in (QEvent.Paint, QEvent.StyleChange) and isinstance(obj, QWidget) \
                        and (obj is mixer or mixer.isAncestorOf(obj)) and not isinstance(obj, Bars):
                    seen.append((e.type().name, type(obj).__name__))
                return False
        watch = Watch()
        APP.installEventFilter(watch)
        self.addCleanup(APP.removeEventFilter, watch)
        shown = []
        real = page.refresh
        page.refresh = lambda: (shown.append(1), real())
        effect = page.chain.boxes and next(iter(page.chain.boxes))
        for i in range(10):
            page.live(soundedit.set_params, effect, {"g2": 1.0 + i}, page.time())
            run_for(0.05)
        self.assertGreaterEqual(len(shown), 5)          # (the page was shown again, as it is while dragging)
        self.assertEqual(sorted(set(seen)), [], str(sorted(set(seen))))


class PictureTests(unittest.TestCase):
    """The page's picture is a small one: the player draws it at that size, or not at all while it is hidden - not at
    the project's size, to be uploaded and read back for a view a few hundred pixels wide."""

    def test_pictures_are_drawn_for_the_small_view_alone(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1400, 900)
        win.show()
        proj = make()
        proj["duration_us"] = 4_000_000
        win.set_project(proj)
        worker = win.player.worker
        sizes = []
        worker.frameReady.connect(lambda img, pos: sizes.append(img.width()))
        win.set_audio_page(True)
        page = win.audio_page
        page.panels.show("picture")
        run_for(0.5)
        wide = page.picture_width()
        self.assertGreater(wide, 0)
        self.assertLessEqual(wide, page.picture.width() * page.picture.devicePixelRatioF() + 16)
        self.assertEqual(worker.small, max(160, wide))
        del sizes[:]
        win.seek(3)
        run_for(0.5)
        self.assertEqual(set(sizes), {min(worker.small, win.proj["width"])})
        page.panels.close("picture")
        settle()
        self.assertEqual(worker.small, 0)
        self.assertTrue(worker.frozen())
        del sizes[:]
        win.seek(7)
        run_for(0.5)
        self.assertEqual(sizes, [])
        self.assertEqual(win.pos, 7)                    # (the playhead goes on without one)
        page.panels.show("picture")
        run_for(0.3)
        self.assertTrue(sizes)
        win.set_audio_page(False)
        run_for(0.3)
        self.assertIsNone(worker.small)
        self.assertFalse(worker.frozen())


class StillShownTests(unittest.TestCase):
    """What is painted only when it changed must still be painted when it does: what the window holds is compared
    with all of it painted anew, after each kind of change."""

    @classmethod
    def setUpClass(cls):
        look.apply(APP)

    def test_every_change_reaches_the_screen(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1400, 900)
        win.show()
        win.set_project(make())
        win.set_audio_page(True)
        run_for(0.5)
        page = win.audio_page
        page.select(("track", "t0"))
        # the status bar changes by the clock - an edit's name goes after 2 s, the memory and a frame's time are read four times a
        # second - and what changed just as a wait here ends is painted a moment after the picture of the window was taken
        win.status.timer.stop()
        run_for(0.8)

        def check(what):
            win.statusBar().clearMessage()
            run_for(0.4)
            shown = pixels(win.screen().grabWindow(win.winId()).toImage())
            right = pixels(win.grab().toImage())
            wrong = np.abs(shown - right).max(axis=2) > 12
            if wrong.any():
                self.fail(f"{what}: {int(wrong.sum())} pixels not as painted anew: {where(win, shown, right, wrong)}")
            return shown

        def changes(what, do):
            before = check("before " + what)
            do()
            after = check(what)
            self.assertGreater(int((np.abs(after - before).max(axis=2) > 12).sum()), 10, what + ": nothing changed")

        strip = lambda: page.strips[("track", "t0")]
        changes("pan", lambda: win.apply("pan", soundedit.nudge_pan, [("track", "t0")], 0.4))
        self.assertEqual(strip().pan.value(), 40)
        self.assertEqual(strip().pan.text(), "聲像 40")
        changes("volume", lambda: win.apply("volume", soundedit.nudge_gain, [("track", "t0")], -12.0))
        changes("mute", lambda: win.apply("mute", soundedit.set_flags, [("track", "t0")], "muted", True))
        win.apply("bus", soundedit.add_bus)
        run_for(0.5)
        bus = next(t for t in page.strips if t[0] == "bus")
        changes("a line made", lambda: page.toggle_wire(bus))
        changes("a line taken away", lambda: page.toggle_wire(bus))
        changes("another strip selected", lambda: page.select(("master", "")))
        green = QImage(320, 180, QImage.Format_RGB32)
        green.fill(0xff00c040)
        changes("a picture", lambda: page.picture.show_image(green))
        centre = page.picture.grab().toImage().pixelColor(page.picture.width() // 2, page.picture.height() // 2)
        self.assertEqual((centre.red(), centre.green(), centre.blue()), (0, 192, 64))


    def test_a_message_that_goes_leaves_nothing_in_the_status_bar(self):
        """(Only where letters are smoothed in colour, as on the CI's machine, does one reach out of the message's room.)"""
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.resize(1400, 900)
        win.show()
        run_for(0.3)
        win.status.timer.stop()
        for text in ("拔掉接線", "檔案", "預覽", "Wave"):
            win.statusBar().showMessage(text)
            run_for(0.1)
            win.statusBar().clearMessage()
            run_for(0.1)
            shown = pixels(win.screen().grabWindow(win.winId()).toImage())
            right = pixels(win.grab().toImage())
            wrong = np.abs(shown - right).max(axis=2) > 12
            wrong[:win.statusBar().y()] = False
            self.assertFalse(wrong.any(), text + ": " + where(win, shown, right, wrong))


class CollectorTests(unittest.TestCase):
    """What the program puts on the widgets Qt makes itself (a tree's header, a combo box's list, their scroll bars) lives as long as
    the widget: Python's collector took it from a widget still there, and when it ran while the style was put on, a scroll bar was
    "already deleted" in the middle of being given its thumb - and the program crashed there or at a later collection."""

    def build(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        for _ in range(4):
            combo, tree = QComboBox(), QTreeWidget()
            combo.addItems(["a", "b"])
            lay.addWidget(combo)
            lay.addWidget(tree)
        w.show()
        settle()
        self.addCleanup(w.close)
        return w

    def test_a_collection_leaves_the_helpers_of_a_live_widget(self):
        look.apply(APP)
        w = self.build()
        gc.collect()
        for tree in w.findChildren(QTreeWidget):
            head = tree.header()
            self.assertTrue(hasattr(head.property("kcGlide"), "area"))
            for bar in (head.verticalScrollBar(), head.horizontalScrollBar()):
                thumb = bar.property("kcThumb")
                if thumb is not None:
                    self.assertTrue(shiboken6.isValid(getattr(thumb, "bar", None)))

    def test_a_collection_while_the_style_is_put_on(self):
        """In a process of its own: without the fix it does not only fail, it crashes."""
        code = """if 1:
            import gc, sys
            from PySide6.QtWidgets import QApplication, QComboBox, QTreeWidget, QVBoxLayout, QWidget
            app = QApplication([])
            from kiasecut.ui import look, motion
            failed = []
            sys.excepthook = lambda kind, value, tb: failed.append(str(value))
            real = motion.Thumb.setAttribute
            def set_attribute(self, *a):
                gc.collect()                    # (at the worst moment: a thumb half made)
                return real(self, *a)
            motion.Thumb.setAttribute = set_attribute
            gc.collect()
            gc.freeze()                         # (the modules need not be looked through each time)
            for _ in range(3):
                app.setStyleSheet("")
                app.setStyle("Fusion")          # (widgets made in another style, as a test's window is)
                w = QWidget()
                lay = QVBoxLayout(w)
                for _i in range(4):
                    lay.addWidget(QComboBox())
                    lay.addWidget(QTreeWidget())
                w.show()
                app.processEvents()
                try:
                    look.apply(app)
                except RuntimeError as exc:
                    failed.append(str(exc))
                w.close()
            print("failed" if failed else "fine", failed[:1])
        """
        env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((out.returncode, out.stdout.strip()[-300:]), (0, "fine []"), out.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
