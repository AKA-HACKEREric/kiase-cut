"""The preview by finger: a clip is picked and dragged only once it has been held (white from the hold); a finger that moves first
moves the view; a tap still clicks."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut.ui import touch  # noqa: E402
from kiasecut.ui.preview import Preview  # noqa: E402
from test_edit import S, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


class PreviewTouchTests(unittest.TestCase):
    def setUp(self):
        self.pv = Preview()
        self.pv.resize(960, 540)
        self.pv.set_scene(proj(), S // 2, None)
        self.pv.show()
        QTest.qWait(40)
        self.addCleanup(self.pv.close)
        self.g = self.pv.findChild(touch._Gestures)
        self.dev = QTest.createTouchDevice()
        self.seq = QTest.touchEvent(self.pv, self.dev)
        box = self.pv.visible_boxes()[0]
        self.cid = box.clip["id"]
        c = box.corners()
        mid = (c[0] + c[2]) / 2
        r = self.pv._rect()
        self.on = QPoint(round(r.x() + mid.x() / self.pv.W * r.width()), round(r.y() + mid.y() / self.pv.H * r.height()))

    def test_held_on_a_clip_it_goes_white_picks_and_a_move_drags_it(self):
        self.seq.press(0, self.on, self.pv).commit()
        self.assertIsNone(self.pv.lit_id)
        self.assertIsNone(self.pv.selected_id)
        self.g._held()
        self.assertEqual(self.pv.lit_id, self.cid)
        self.assertEqual(self.pv.selected_id, self.cid)
        self.seq.move(0, self.on + QPoint(40, 0), self.pv).commit()
        QTest.qWait(10)
        self.assertEqual(self.pv.drag["kind"], "move")
        self.seq.release(0, self.on + QPoint(40, 0), self.pv).commit()
        self.assertIsNone(self.pv.lit_id)

    def test_a_finger_that_moves_first_picks_nothing_and_moves_the_view(self):
        self.seq.press(0, self.on, self.pv).commit()
        pan = QPointF(self.pv.pan)
        self.seq.move(0, self.on + QPoint(60, 30), self.pv).commit()
        QTest.qWait(10)
        self.seq.release(0, self.on + QPoint(60, 30), self.pv).commit()
        self.assertIsNone(self.pv.selected_id)
        self.assertIsNone(self.pv.drag)
        self.assertNotEqual(self.pv.pan, pan)

    def test_a_handle_is_taken_at_once_without_a_hold(self):
        self.pv.selected_id, self.pv.selected_ids = self.cid, {self.cid}
        box = self.pv.selected_box()
        r, k = self.pv._rect(), self.pv._k()
        pt = box.rot_handle(k)
        at = QPoint(round(r.x() + pt.x() / self.pv.W * r.width()), round(r.y() + pt.y() / self.pv.H * r.height()))
        self.assertFalse(self.g.hold_left(at))
        self.assertTrue(self.g.hold_left(self.on))

    def test_a_tap_still_picks(self):
        self.seq.press(0, self.on, self.pv).commit()
        self.seq.release(0, self.on, self.pv).commit()
        QTest.qWait(20)
        self.assertEqual(self.pv.selected_id, self.cid)

    def screen(self, p):
        r = self.pv._rect()
        return QPointF(r.x() + p.x() / self.pv.W * r.width(), r.y() + p.y() / self.pv.H * r.height())

    def grip(self, moves):
        """Hold the clip, put a second finger 100 px to the right, move both as moves say ([(first, second) offsets]), lift: the edits committed."""
        got = []
        self.pv.paramsCommitted.connect(lambda cid, group, vals: got.append((cid, group, vals)))
        a, b = self.on, self.on + QPoint(100, 0)
        self.seq.press(0, a, self.pv).commit()
        self.g._held()
        self.assertEqual(self.pv.lit_id, self.cid)
        self.seq.press(1, b, self.pv).commit()
        self.assertEqual(self.pv.drag["kind"], "grip")
        for da, db in moves:
            self.seq.move(0, a + QPoint(*da), self.pv).move(1, b + QPoint(*db), self.pv).commit()
        self.seq.stationary(0).release(1, b + QPoint(*moves[-1][1]), self.pv).commit()
        self.seq.release(0, a + QPoint(*moves[-1][0]), self.pv).commit()
        QTest.qWait(10)
        self.assertIsNone(self.pv.drag)
        return got

    def test_two_fingers_on_the_held_clip_scale_it_as_one_edit_and_leave_the_view(self):
        zoom, pan = self.pv.zoom, QPointF(self.pv.pan)
        self.seq.press(0, self.on, self.pv).commit()                    # (selected first, for its size before)
        self.seq.release(0, self.on, self.pv).commit()
        QTest.qWait(400)
        box = self.pv.selected_box()
        got = self.grip([((-20, 0), (20, 0)), ((-50, 0), (50, 0))])                                # 100 -> 200 px apart
        self.assertEqual(len(got), 1)
        cid, group, vals = got[0]
        self.assertEqual((cid, group), (self.cid, "transform"))
        self.assertAlmostEqual(vals["scale"], box.s * 2, 2)
        self.assertAlmostEqual(vals["scale_y"], box.sy * 2, 2)
        self.assertEqual(vals["rotation"], round(box.deg, 2))
        self.assertEqual((self.pv.zoom, self.pv.pan), (zoom, pan))

    def test_the_middle_between_the_fingers_goes_with_them(self):
        d = {"kind": "grip", "angle": 0.0}
        self.pv.selected_id, self.pv.selected_ids = self.cid, {self.cid}
        d["box"] = box = self.pv.selected_box()
        a, b = QPointF(300, 200), QPointF(500, 200)
        d["from"], d["to"] = (a, b), (QPointF(350, 150), QPointF(350, 550))               # twice as far apart, turned by 90 degrees, moved
        vals = self.pv._grip_values(d)
        turn = vals["rotation"] - box.deg
        self.assertAlmostEqual(turn, 90 - self.pv.GRIP_TURN, 0)                            # (it starts to turn that much later, without a jump)
        clip = dict(box.clip, transform=dict(box.clip["transform"], **vals))
        xf0, xf1 = box.xf(), type(box)(clip, self.pv.W, self.pv.H, box.t).xf()
        inv, _ = xf0.inverted()
        mid0, mid1 = (a + b) / 2, (d["to"][0] + d["to"][1]) / 2
        at = xf1.map(inv.map(mid0))
        self.assertAlmostEqual(at.x(), mid1.x(), 0)
        self.assertAlmostEqual(at.y(), mid1.y(), 0)

    def test_a_pinch_alone_does_not_tilt_it_and_a_turn_goes_on_past_half_a_turn(self):
        self.pv.selected_id, self.pv.selected_ids = self.cid, {self.cid}
        box = self.pv.selected_box()
        d = {"kind": "grip", "angle": 0.0, "box": box, "from": (QPointF(300, 200), QPointF(500, 200))}
        d["to"] = (QPointF(300, 200), QPointF(500, 215))                                    # about 4 degrees
        self.assertEqual(self.pv._grip_values(d)["rotation"], round(box.deg, 2))
        import math
        for deg in range(10, 260, 10):
            r = math.radians(deg)
            d["to"] = (QPointF(400 - 100 * math.cos(r), 200 - 100 * math.sin(r)), QPointF(400 + 100 * math.cos(r), 200 + 100 * math.sin(r)))
            got = self.pv._grip_values(d)["rotation"]
        self.assertAlmostEqual(abs(got - box.deg), 242, 0)

    def test_the_middle_of_a_small_clip_is_the_clip_not_a_handle(self):
        self.pv.selected_id, self.pv.selected_ids = self.cid, {self.cid}
        box = self.pv.selected_box()
        self.pv.zoom = self.pv.zoom * 30 / max(1.0, min(abs(box.corners()[0].x() - box.corners()[2].x()),
                                                        abs(box.corners()[0].y() - box.corners()[2].y())) / self.pv._k())      # 30 px on the screen
        c = self.pv.selected_box().corners()
        mid, corner = self.screen((c[0] + c[2]) / 2), self.screen(c[0])
        touch._finger = True
        self.addCleanup(setattr, touch, "_finger", False)
        self.assertTrue(self.g.hold_left(mid.toPoint()), "held and moved")
        self.assertFalse(self.g.hold_left(corner.toPoint()), "the corner is still taken at once")

    def test_the_fullscreen_canvas_is_not_gated(self):
        pv = Preview(interactive=False)
        self.addCleanup(pv.close)
        g = pv.findChild(touch._Gestures)
        self.assertIsNone(g.hold_left)


if __name__ == "__main__":
    unittest.main()
