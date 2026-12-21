"""touch.py: one finger is the mouse, two fingers pinch and scroll, a held finger lifted in place is a right click."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from kiasecut.ui import touch, wheel  # noqa: E402

APP = QApplication.instance() or QApplication([])


class Probe(QWidget):
    def __init__(self):
        super().__init__()
        self.resize(400, 300)
        self.log = []
        self.move_buttons = []

    def event(self, e):
        t = e.type()
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            self.log.append(("press" if t == QEvent.MouseButtonPress else "release", e.button()))
        elif t == QEvent.ContextMenu:
            self.log.append(("menu",))
        elif t == QEvent.Wheel:
            self.log.append(("wheel", e.pixelDelta().x(), e.pixelDelta().y(), wheel.touchpad(e)))
        elif wheel.pinch(e) is not None:
            self.log.append(("pinch", round(wheel.pinch(e), 2)))
        elif t == QEvent.MouseMove:
            self.log.append(("move", e.position().x(), e.position().y()))
            self.move_buttons.append(e.buttons())
        return super().event(e)


class TouchTest(unittest.TestCase):
    def setUp(self):
        self.w = Probe()
        self.w.show()
        self.g = touch.enable(self.w)
        self.dev = QTest.createTouchDevice()

    def tearDown(self):
        self.g.glide.stop()
        self.w.removeEventFilter(self.g)
        self.w.close()
        self.w.deleteLater()

    def seq(self):
        return QTest.touchEvent(self.w, self.dev)

    def test_two_fingers_apart_pinch_out_and_together_scroll(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).press(1, QPoint(200, 100), self.w).commit()
        s.move(0, QPoint(80, 100), self.w).move(1, QPoint(220, 100), self.w).commit()        # 100 px -> 140 px: 1.4x
        pinches = [x for x in self.w.log if x[0] == "pinch"]
        self.assertEqual(len(pinches), 1)
        self.assertAlmostEqual(pinches[0][1], 1.4, places=1)
        self.w.log.clear()
        s.move(0, QPoint(80, 130), self.w).move(1, QPoint(220, 130), self.w).commit()        # both fingers 30 px down
        scrolls = [x for x in self.w.log if x[0] == "wheel"]
        self.assertEqual(scrolls, [("wheel", 0, 30, True)])
        self.assertEqual([x for x in self.w.log if x[0] == "pinch"], [])
        s.release(0, QPoint(80, 130), self.w).release(1, QPoint(220, 130), self.w).commit()
        self.assertEqual(self.g.mode, "idle")

    def test_a_second_finger_soon_after_the_first_clicks_nothing(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.press(1, QPoint(200, 100), self.w).commit()
        self.assertEqual([x for x in self.w.log if x[0] in ("press", "release")], [])
        self.assertEqual(self.g.mode, "multi")

    def test_a_second_finger_ends_the_first_ones_mouse_press(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.g._press()                                         # (the timer's work: the press was due)
        s.press(1, QPoint(200, 100), self.w).commit()
        self.assertEqual([x for x in self.w.log if x[0] in ("press", "release")],
                         [("press", Qt.LeftButton), ("release", Qt.LeftButton)])
        self.assertEqual(self.g.mode, "multi")

    def test_a_tremble_moves_nothing_but_a_tap_is_a_click(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.move(0, QPoint(103, 102), self.w).commit()
        s.release(0, QPoint(103, 102), self.w).commit()
        self.assertEqual([x[0] for x in self.w.log if x[0] in ("press", "release", "move")], ["press", "release"])

    def test_two_taps_are_a_double_click(self):
        s = self.seq()
        kinds = []
        orig = self.w.event

        def watch(e):
            if e.type() == QEvent.MouseButtonDblClick:
                kinds.append("dbl")
            return orig(e)
        self.w.event = watch
        for _ in range(2):
            s.press(0, QPoint(100, 100), self.w).commit()
            s.release(0, QPoint(100, 100), self.w).commit()
        self.assertEqual(kinds, ["dbl"])
        s.press(0, QPoint(100, 100), self.w).commit()           # (a third tap starts over)
        s.release(0, QPoint(100, 100), self.w).commit()
        self.assertEqual(kinds, ["dbl"])

    def test_taps_far_apart_are_not_a_double_click(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.release(0, QPoint(100, 100), self.w).commit()
        s.press(0, QPoint(300, 200), self.w).commit()
        self.assertFalse(self.g.double)

    def test_two_and_three_finger_taps_call_what_was_set(self):
        got = []
        touch.on_tap(2, lambda: got.append(2))
        touch.on_tap(3, lambda: got.append(3))
        try:
            s = self.seq()
            s.press(0, QPoint(100, 100), self.w).press(1, QPoint(200, 100), self.w).commit()
            s.release(0, QPoint(100, 100), self.w).release(1, QPoint(200, 100), self.w).commit()
            s.press(0, QPoint(100, 100), self.w).press(1, QPoint(200, 100), self.w).press(2, QPoint(150, 150), self.w).commit()
            s.release(0, QPoint(100, 100), self.w).release(1, QPoint(200, 100), self.w).release(2, QPoint(150, 150), self.w).commit()
            self.assertEqual(got, [2, 3])
            s.press(0, QPoint(100, 100), self.w).press(1, QPoint(200, 100), self.w).commit()      # fingers that moved are no tap
            s.move(0, QPoint(100, 140), self.w).move(1, QPoint(200, 140), self.w).commit()
            s.release(0, QPoint(100, 140), self.w).release(1, QPoint(200, 140), self.w).commit()
            self.assertEqual(got, [2, 3])
        finally:
            touch._taps.clear()

    def test_a_scroll_that_ends_moving_glides_and_dies_away(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).press(1, QPoint(200, 100), self.w).commit()
        for y in (130, 160, 190, 220):
            s.move(0, QPoint(100, y), self.w).move(1, QPoint(200, y), self.w).commit()
        s.release(0, QPoint(100, 220), self.w).release(1, QPoint(200, 220), self.w).commit()
        self.assertTrue(self.g.glide.isActive())
        self.w.log.clear()
        for _ in range(400):
            if not self.g.glide.isActive():
                break
            QTest.qWait(16)
        self.assertFalse(self.g.glide.isActive())
        moved = [x for x in self.w.log if x[0] == "wheel" and x[2] > 0]
        self.assertTrue(moved)

    def test_fingers_make_the_targets_bigger_and_a_mouse_makes_them_small_again(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.assertEqual(touch.scale(), touch.FINGER_SCALE)
        s.release(0, QPoint(100, 100), self.w).commit()
        QTest.mouseMove(self.w, QPoint(50, 50))
        QTest.mousePress(self.w, Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
        QTest.mouseRelease(self.w, Qt.LeftButton, Qt.NoModifier, QPoint(50, 50))
        self.assertEqual(touch.scale(), 1.0)

    def test_one_finger_is_press_move_release(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.move(0, QPoint(130, 105), self.w).commit()
        s.release(0, QPoint(130, 105), self.w).commit()
        self.assertEqual([x for x in self.w.log if x[0] in ("press", "release", "move")],
                         [("press", Qt.LeftButton), ("move", 130.0, 105.0), ("release", Qt.LeftButton)])
        self.assertEqual(self.g.mode, "idle")

    def test_a_finger_held_still_and_lifted_is_a_right_click(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.g._held()                                          # (the timer's work, without waiting for it)
        self.assertNotIn(("menu",), self.w.log)                 # (nothing yet: the finger is still down)
        s.move(0, QPoint(104, 101), self.w).commit()            # (a tremble is not a drag)
        self.assertEqual([x for x in self.w.log if x[0] == "move"], [])
        s.release(0, QPoint(104, 101), self.w).commit()
        kinds = [x for x in self.w.log if x[0] in ("press", "release", "menu")]
        self.assertEqual(kinds[-3:], [("press", Qt.RightButton), ("menu",), ("release", Qt.RightButton)])
        self.assertEqual(self.g.mode, "idle")

    def test_a_finger_held_and_moved_is_a_drag(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.g._held()
        s.move(0, QPoint(160, 100), self.w).commit()
        s.move(0, QPoint(180, 100), self.w).commit()
        s.release(0, QPoint(180, 100), self.w).commit()
        self.assertEqual([x[0] for x in self.w.log if x[0] in ("press", "move", "release", "menu")],
                         ["press", "move", "move", "release"])
        self.assertNotIn(("menu",), self.w.log)

    def test_moves_that_pile_up_while_the_program_is_busy_are_sent_as_one_to_where_the_finger_is(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.g._held()
        s.move(0, QPoint(130, 100), self.w).commit()
        QTest.qWait(10)
        before = len([x for x in self.w.log if x[0] == "move"])
        for x in (140, 150, 160, 170):                          # (the finger's moves, with no turn of the event loop between)
            self.g._drag(QPointF(x, 100))
        self.assertEqual(len([x for x in self.w.log if x[0] == "move"]), before)
        QTest.qWait(10)
        moves = [x for x in self.w.log if x[0] == "move"]
        self.assertEqual(len(moves), before + 1)
        self.assertEqual(moves[-1], ("move", 170.0, 100.0))
        s.release(0, QPoint(170, 100), self.w).commit()

    def test_a_move_not_yet_sent_goes_before_the_release(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.g._held()
        s.move(0, QPoint(130, 100), self.w).commit()
        QTest.qWait(10)
        self.g._drag(QPointF(190, 100))
        self.g._up(0.0)
        self.g._release()
        kinds = [x[0] for x in self.w.log if x[0] in ("move", "release")]
        self.assertEqual(kinds[-2:], ["move", "release"])
        self.assertEqual([x for x in self.w.log if x[0] == "move"][-1], ("move", 190.0, 100.0))

    def test_the_release_is_sent_after_the_touch_event(self):
        """Not from inside it: what the release clicks may open a dialog and wait there, and Android's Qt, still in that
        TouchEnd, then lost the TouchEnd of the next finger."""
        self.g._begin(QPointF(100, 100), 0.0)
        self.g._up(0.1)
        self.assertNotIn("release", [x[0] for x in self.w.log])
        self.assertEqual(self.g.mode, "lifting")
        QTest.qWait(10)
        self.assertEqual([x[0] for x in self.w.log][-2:], ["press", "release"])
        self.assertEqual(self.g.mode, "idle")

    def test_the_next_finger_sends_a_release_still_waiting(self):
        self.g._begin(QPointF(100, 100), 0.0)
        self.g._up(0.1)
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.assertEqual([x[0] for x in self.w.log][:2], ["press", "release"])
        s.release(0, QPoint(100, 100), self.w).commit()

    def test_moving_finger_is_not_a_hold(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.move(0, QPoint(140, 100), self.w).commit()
        self.assertFalse(self.g.hold.isActive())
        self.g._held()
        self.assertFalse(self.g.held)


class HoldRightTest(unittest.TestCase):
    """The timeline: a finger held and then moved drags with the right button (it selects time) - below the ruler only."""

    def setUp(self):
        self.w = Probe()
        self.w.show()
        self.g = touch.enable(self.w, hold_right=lambda p: p.y() >= 40)
        self.dev = QTest.createTouchDevice()
        self.addCleanup(self.w.close)

    def seq(self):
        return QTest.touchEvent(self.w, self.dev)

    def kinds(self):
        return [x for x in self.w.log if x[0] in ("press", "release", "move", "menu")]

    def test_held_below_the_ruler_then_moved_is_a_right_button_drag(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.assertEqual(self.kinds(), [])                       # (nothing is pressed while the hold may still say what it is)
        self.g._held()
        s.move(0, QPoint(150, 100), self.w).commit()
        s.move(0, QPoint(200, 102), self.w).commit()
        QTest.qWait(10)
        s.release(0, QPoint(200, 102), self.w).commit()
        got = [(x[0], x[1]) if x[0] != "move" else "move" for x in self.kinds()]
        self.assertEqual(got, [("press", Qt.RightButton), "move", "move", ("release", Qt.RightButton)])
        self.assertTrue(all(b == Qt.RightButton for b in self.w.move_buttons))
        self.assertNotIn(("menu",), self.w.log)
        self.assertEqual(self.g.mode, "idle")

    def test_held_on_the_ruler_then_moved_is_the_left_button_as_before(self):
        s = self.seq()
        s.press(0, QPoint(100, 20), self.w).commit()
        self.g._held()
        s.move(0, QPoint(150, 20), self.w).commit()
        s.release(0, QPoint(150, 20), self.w).commit()
        got = [x[1] for x in self.kinds() if x[0] in ("press", "release")]
        self.assertEqual(got, [Qt.LeftButton, Qt.LeftButton])
        self.assertTrue(all(b == Qt.LeftButton for b in self.w.move_buttons))

    def test_moved_at_once_without_the_hold_swipes_and_drags_nothing(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.move(0, QPoint(150, 100), self.w).commit()
        s.move(0, QPoint(190, 100), self.w).commit()
        s.release(0, QPoint(190, 100), self.w).commit()
        self.assertEqual([x for x in self.kinds()], [])                       # (nothing pressed)
        self.assertTrue(any(x[0] == "wheel" for x in self.w.log))              # (the view is scrolled instead)

    def test_on_the_ruler_a_move_at_once_is_still_the_left_button_drag(self):
        s = self.seq()
        s.press(0, QPoint(100, 20), self.w).commit()
        s.move(0, QPoint(150, 20), self.w).commit()
        s.release(0, QPoint(150, 20), self.w).commit()
        self.assertEqual([x[1] for x in self.kinds() if x[0] in ("press", "release")], [Qt.LeftButton, Qt.LeftButton])

    def test_held_still_and_lifted_is_a_click_and_the_menu(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.g._held()
        s.release(0, QPoint(100, 100), self.w).commit()
        got = [(x[0], x[1]) if len(x) > 1 else x for x in self.kinds()]
        self.assertEqual(got[-3:], [("press", Qt.RightButton), ("menu",), ("release", Qt.RightButton)])

    def test_a_plain_tap_is_still_a_click(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.release(0, QPoint(100, 100), self.w).commit()
        self.assertEqual([x for x in self.kinds()], [("press", Qt.LeftButton), ("release", Qt.LeftButton)])


class HoldLateTest(unittest.TestCase):
    """The timeline's ruler: held then moved selects (right button); a finger that moves first is the left button's drag at once;
    nothing is pressed while the hold may still come."""

    def setUp(self):
        self.w = Probe()
        self.w.show()
        self.g = touch.enable(self.w, hold_right=lambda p: "late" if p.y() < 40 else p.y() >= 40)
        self.dev = QTest.createTouchDevice()
        self.addCleanup(self.w.close)

    def seq(self):
        return QTest.touchEvent(self.w, self.dev)

    def kinds(self):
        return [(x[0], x[1]) if x[0] != "move" else "move" for x in self.w.log if x[0] in ("press", "release", "move")]

    def test_nothing_is_pressed_at_the_touch(self):
        s = self.seq()
        s.press(0, QPoint(100, 20), self.w).commit()
        QTest.qWait(150)
        self.assertEqual(self.kinds(), [])
        s.release(0, QPoint(100, 20), self.w).commit()
        self.assertEqual(self.kinds(), [("press", Qt.LeftButton), ("release", Qt.LeftButton)])      # (a tap: when it is lifted)

    def test_moved_first_it_is_the_left_drag_from_where_it_came_down(self):
        s = self.seq()
        s.press(0, QPoint(100, 20), self.w).commit()
        s.move(0, QPoint(150, 20), self.w).commit()
        s.move(0, QPoint(190, 20), self.w).commit()
        QTest.qWait(10)
        s.release(0, QPoint(190, 20), self.w).commit()
        self.assertEqual(self.kinds()[0], ("press", Qt.LeftButton))
        self.assertEqual(self.kinds()[-1], ("release", Qt.LeftButton))
        self.assertIn("move", self.kinds())

    def test_held_then_moved_it_is_the_right_drag(self):
        s = self.seq()
        s.press(0, QPoint(100, 20), self.w).commit()
        self.g._held()
        s.move(0, QPoint(150, 20), self.w).commit()
        s.move(0, QPoint(190, 20), self.w).commit()
        QTest.qWait(10)
        s.release(0, QPoint(190, 20), self.w).commit()
        got = [x for x in self.kinds() if x != "move"]
        self.assertEqual(got, [("press", Qt.RightButton), ("release", Qt.RightButton)])


class HoldLeftTest(unittest.TestCase):
    """The timeline's clips: they are dragged only once the finger has been held (and then they are white); a finger that moves
    first swipes the view."""

    def setUp(self):
        self.w = Probe()
        self.w.show()
        self.lit = []
        self.g = touch.enable(self.w, hold_left=lambda p: p.y() >= 40 and p.x() < 250, lit=lambda p, on: self.lit.append(on))
        self.dev = QTest.createTouchDevice()
        self.addCleanup(self.w.close)

    def seq(self):
        return QTest.touchEvent(self.w, self.dev)

    def kinds(self):
        return [(x[0], x[1]) if x[0] != "move" else "move" for x in self.w.log if x[0] in ("press", "release", "move")]

    def test_held_it_lights_and_is_then_dragged_and_lights_off_when_lifted(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.assertEqual((self.kinds(), self.lit), ([], []))
        self.g._held()
        self.assertEqual(self.lit, [True])                       # (white from the hold)
        self.assertEqual(self.kinds(), [("press", Qt.LeftButton)])
        s.move(0, QPoint(150, 100), self.w).commit()
        s.move(0, QPoint(190, 100), self.w).commit()
        QTest.qWait(10)
        s.release(0, QPoint(190, 100), self.w).commit()
        self.assertEqual(self.kinds(), [("press", Qt.LeftButton), "move", "move", ("release", Qt.LeftButton)])
        self.assertEqual(self.lit, [True, False])

    def test_a_finger_that_moves_before_the_hold_swipes_and_lights_nothing(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.move(0, QPoint(150, 100), self.w).commit()
        s.move(0, QPoint(190, 100), self.w).commit()
        s.release(0, QPoint(190, 100), self.w).commit()
        self.assertEqual(self.kinds(), [])
        self.assertEqual(self.lit, [])
        self.assertTrue(any(x[0] == "wheel" for x in self.w.log))

    def test_where_nothing_waits_for_the_hold_the_drag_is_at_once(self):
        s = self.seq()
        s.press(0, QPoint(300, 100), self.w).commit()                          # (outside what is let go by a hold)
        s.move(0, QPoint(340, 100), self.w).commit()
        s.release(0, QPoint(340, 100), self.w).commit()
        self.assertEqual(self.kinds()[0], ("press", Qt.LeftButton))
        self.assertEqual(self.lit, [])

    def test_a_tap_is_a_click_and_lights_nothing(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        s.release(0, QPoint(100, 100), self.w).commit()
        self.assertEqual(self.kinds(), [("press", Qt.LeftButton), ("release", Qt.LeftButton)])
        self.assertEqual(self.lit, [])

    def test_a_second_finger_while_lit_puts_the_light_out(self):
        s = self.seq()
        s.press(0, QPoint(100, 100), self.w).commit()
        self.g._held()
        s.press(1, QPoint(200, 100), self.w).commit()
        self.assertEqual(self.lit[-1], False)


class ScrollAreaTest(unittest.TestCase):
    """A list: one finger swipes it; held first, it drags (the press is made at the hold)."""

    def setUp(self):
        from PySide6.QtWidgets import QListWidget
        self.list = QListWidget()
        for i in range(200):
            self.list.addItem(f"item {i}")
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)       # (as wheel.Style makes every list)
        self.list.resize(200, 300)
        self.list.show()
        self.view = self.list.viewport()
        self.g = touch.enable(self.view, scroll=True)
        self.dev = QTest.createTouchDevice()
        self.log = []
        log = self.log

        class Watch(QObject):
            def eventFilter(self, obj, e):
                if e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseMove, QEvent.ContextMenu):
                    log.append(e.type())
                return False
        self.watch = Watch(self.view)
        self.view.installEventFilter(self.watch)

    def tearDown(self):
        self.g.glide.stop()
        self.view.removeEventFilter(self.g)
        self.list.close()
        self.list.deleteLater()

    def seq(self):
        return QTest.touchEvent(self.view, self.dev)

    def test_a_swipe_scrolls_and_presses_nothing(self):
        s = self.seq()
        bar = self.list.verticalScrollBar()
        s.press(0, QPoint(100, 250), self.view).commit()
        for y in (230, 200, 150, 100):
            s.move(0, QPoint(100, y), self.view).commit()
        s.release(0, QPoint(100, 100), self.view).commit()
        self.assertGreater(bar.value(), 100)
        self.assertEqual(self.log, [])

    def test_a_tap_is_a_click(self):
        s = self.seq()
        at = self.list.visualItemRect(self.list.item(2)).center()      # (the rows' height is the style's: not a fixed y)
        at = QPoint(100, at.y())
        s.press(0, at, self.view).commit()
        s.release(0, at, self.view).commit()
        self.assertEqual(self.log, [QEvent.MouseButtonPress, QEvent.MouseButtonRelease])
        self.assertEqual(self.list.currentRow(), 2)

    def test_hold_then_move_is_a_drag_not_a_scroll(self):
        s = self.seq()
        bar = self.list.verticalScrollBar()
        s.press(0, QPoint(100, 250), self.view).commit()
        self.g._held()                                          # (the timer's work)
        s.move(0, QPoint(100, 200), self.view).commit()
        s.move(0, QPoint(100, 150), self.view).commit()
        self.assertEqual(bar.value(), 0)
        self.assertEqual(self.log[0], QEvent.MouseButtonPress)
        self.assertIn(QEvent.MouseMove, self.log)

    def test_hold_then_lift_is_a_right_click(self):
        s = self.seq()
        s.press(0, QPoint(100, 50), self.view).commit()
        self.g._held()
        s.release(0, QPoint(100, 50), self.view).commit()
        self.assertEqual(self.log, [QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonPress,
                                    QEvent.ContextMenu, QEvent.MouseButtonRelease])

    def test_a_flick_glides(self):
        s = self.seq()
        bar = self.list.verticalScrollBar()
        s.press(0, QPoint(100, 280), self.view).commit()
        for y in (250, 220, 190, 160, 130):
            s.move(0, QPoint(100, y), self.view).commit()
        s.release(0, QPoint(100, 130), self.view).commit()
        at_lift = bar.value()
        self.assertTrue(self.g.glide.isActive())
        for _ in range(400):
            if not self.g.glide.isActive():
                break
            QTest.qWait(16)
        self.assertGreater(bar.value(), at_lift)

    def test_a_list_that_cannot_scroll_leaves_it_to_the_area_around_it(self):
        from PySide6.QtWidgets import QListWidget, QScrollArea, QVBoxLayout, QWidget
        outer = QScrollArea()
        outer.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        inner = QListWidget()
        for i in range(30):
            inner.addItem(f"item {i}")
        inner.setFixedHeight(900)                               # (as tall as its items: it has nothing to scroll)
        inner.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(inner)
        outer.setWidget(body)
        outer.resize(300, 300)
        outer.show()
        g = touch.enable(inner.viewport(), scroll=True)
        view = inner.viewport()
        s = QTest.touchEvent(view, self.dev)
        s.press(0, QPoint(100, 250), view).commit()
        for y in (230, 200, 150, 100):
            s.move(0, QPoint(100, y), view).commit()
        s.release(0, QPoint(100, 100), view).commit()
        g.glide.stop()
        self.assertGreater(outer.verticalScrollBar().value(), 100)
        view.removeEventFilter(g)
        outer.close()

    def test_install_scrolling_covers_lists_shown_later_but_not_popups(self):
        from PySide6.QtWidgets import QListWidget
        touch.install_scrolling()
        late = QListWidget()
        late.show()
        self.assertTrue(late.viewport().property("kcTouch"))
        popup = QListWidget()
        popup.setWindowFlags(Qt.Popup)
        popup.show()
        self.assertFalse(popup.viewport().property("kcTouch"))
        late.close()
        popup.close()


class OnTheViews(unittest.TestCase):
    """The real views read what the helper sends."""

    def test_pinch_zooms_the_preview_and_two_fingers_move_it(self):
        from kiasecut.ui.preview import Preview
        pv = Preview()
        pv.resize(640, 360)
        pv.show()
        dev = QTest.createTouchDevice()
        s = QTest.touchEvent(pv, dev)
        z0 = pv.zoom
        s.press(0, QPoint(250, 180), pv).press(1, QPoint(350, 180), pv).commit()
        s.move(0, QPoint(200, 180), pv).move(1, QPoint(400, 180), pv).commit()               # twice as far apart
        self.assertAlmostEqual(pv.zoom / z0, 2.0, places=1)
        pan = QPointF(pv.pan)                                                                  # (+= changes a QPointF in place)
        s.move(0, QPoint(200, 230), pv).move(1, QPoint(400, 230), pv).commit()               # 50 px down
        self.assertEqual(pv.pan.y() - pan.y(), 50)
        s.release(0, QPoint(200, 230), pv).release(1, QPoint(400, 230), pv).commit()


class HeldKeys(unittest.TestCase):
    def tearDown(self):
        touch.set_modifiers(Qt.NoModifier)

    def test_the_bars_keys_go_with_the_fingers_clicks(self):
        from PySide6.QtWidgets import QMainWindow
        from kiasecut.ui.androidbar import AndroidBar
        win = QMainWindow()
        win.resize(1358, 907)
        bar = AndroidBar(win)
        self.addCleanup(win.close)
        self.assertTrue(all(b.isVisibleTo(bar) for b in bar.keys.values()))
        bar.keys["ctrl"].click()
        bar.keys["shift"].click()
        self.assertEqual(touch.modifiers(), Qt.ControlModifier | Qt.ShiftModifier)
        w = Probe()
        got = []
        w.mousePressEvent = lambda e: got.append(e.modifiers())
        w.show()
        self.addCleanup(w.close)
        touch.enable(w)
        s = QTest.touchEvent(w, QTest.createTouchDevice())
        s.press(0, QPoint(50, 50), w).commit()
        s.release(0, QPoint(50, 50), w).commit()
        QTest.qWait(10)
        self.assertEqual(got, [Qt.ControlModifier | Qt.ShiftModifier])
        bar.keys["shift"].click()
        self.assertEqual(touch.modifiers(), Qt.ControlModifier)
        win.resize(500, 907)                                      # (too narrow for them: none stays held unseen)
        bar.fit()
        self.assertEqual(touch.modifiers(), Qt.NoModifier)


class GripTest(unittest.TestCase):
    def setUp(self):
        self.w = Probe()
        self.w.show()
        self.addCleanup(self.w.close)
        self.told, self.takes = [], True

        def grip(what, a, b):
            self.told.append((what, a.x(), b.x()))
            return self.takes
        self.g = touch.enable(self.w, hold_left=lambda p: True, lit=lambda p, on: None, grip=grip)
        self.s = QTest.touchEvent(self.w, QTest.createTouchDevice())

    def hold(self):
        self.s.press(0, QPoint(100, 100), self.w).commit()
        self.g._held()

    def test_a_second_finger_on_what_is_held_takes_hold_of_it_and_the_view_stays(self):
        self.hold()
        self.s.press(1, QPoint(200, 100), self.w).commit()
        self.s.move(0, QPoint(80, 100), self.w).move(1, QPoint(240, 100), self.w).commit()
        self.s.stationary(0).release(1, QPoint(240, 100), self.w).commit()
        self.s.move(0, QPoint(20, 100), self.w).commit()                      # (the finger left does nothing more)
        self.s.release(0, QPoint(20, 100), self.w).commit()
        self.assertEqual([t[0] for t in self.told], ["begin", "move", "end"])
        self.assertEqual(self.told[1], ("move", 80, 240))
        self.assertFalse([x for x in self.w.log if x[0] in ("pinch", "wheel")])
        self.assertEqual(self.g.mode, "idle")

    def test_without_the_hold_or_when_it_is_not_taken_two_fingers_pinch_the_view(self):
        self.s.press(0, QPoint(100, 100), self.w).press(1, QPoint(200, 100), self.w).commit()
        self.s.move(0, QPoint(50, 100), self.w).move(1, QPoint(250, 100), self.w).commit()
        self.s.release(0, QPoint(50, 100), self.w).release(1, QPoint(250, 100), self.w).commit()
        self.assertEqual(self.told, [])
        self.takes = False
        self.hold()
        self.s.press(1, QPoint(200, 100), self.w).commit()
        self.s.move(0, QPoint(50, 100), self.w).move(1, QPoint(250, 100), self.w).commit()
        self.assertEqual([t[0] for t in self.told], ["begin"])
        self.assertEqual(len([x for x in self.w.log if x[0] == "pinch"]), 2)
        self.s.release(0, QPoint(50, 100), self.w).release(1, QPoint(250, 100), self.w).commit()


if __name__ == "__main__":
    unittest.main()
