"""KiaseDesign's gradients on the canvas: the handles (gradienthandles) of the gradient the colour picker shows - the ends
dragged, a stop dragged along the line, a double click adding one; the picker following."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasedesign import document, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


class GradientHandleTests(unittest.TestCase):
    def setUp(self):
        self.w = DesignWindow(*document.demo())
        self.w.resize(1600, 960)
        self.w.show()
        shots.settle(10)
        self.w.fit_all()
        shots.settle()
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def open(self, kind, layer="Rectangle", key="color"):
        w = self.w
        self.clip = w.pick(layer)
        shots.settle()
        pick = w.design.pick(key, w.design.fields[key])
        shots.settle()
        pick.types[kind].click()
        shots.settle()
        return pick

    def asset(self):
        return self.w.session.clip(self.clip["id"])["asset"]

    def drag(self, a, b, mods=Qt.NoModifier):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QMouseEvent
        pv = self.w.preview
        QTest.mousePress(pv, Qt.LeftButton, mods, QPoint(round(a.x()), round(a.y())))
        for q in (QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2), QPointF(round(b.x()), round(b.y()))):
            QApplication.sendEvent(pv, QMouseEvent(QEvent.MouseMove, q, pv.mapToGlobal(q), Qt.NoButton, Qt.LeftButton, mods))
        QTest.mouseRelease(pv, Qt.LeftButton, mods, QPoint(round(b.x()), round(b.y())))
        shots.settle()

    def test_handles_only_while_a_gradient_is_edited(self):
        h = self.w.canvas.gradient
        self.assertIsNone(h.state())
        pick = self.open("linear")
        self.assertIsNotNone(h.state())
        pick.types["solid"].click()
        shots.settle()
        self.assertIsNone(h.state())

    def test_dragging_the_ends_of_a_linear_gradient(self):
        self.open("linear")
        h = self.w.canvas.gradient
        _t, _g, _geo, _st, pts = h.state()
        a, b = pts["from"], pts["to"]
        mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
        self.drag(b, mid)
        geo = self.asset()["fill_ggeo"]
        self.assertAlmostEqual(geo[2], 0.5, delta=0.02)
        self.assertAlmostEqual(geo[0], 0.0, delta=0.02)
        self.assertEqual(self.w.design.picker.gradient()[1][2], geo[2])           # (the picker follows)
        _t, _g, _geo, _st, pts = h.state()
        self.drag(pts["from"], QPointF(pts["from"].x(), pts["from"].y() + 30))
        self.assertGreater(self.asset()["fill_ggeo"][1], 0.55)

    def test_a_stop_dragged_and_one_added(self):
        pick = self.open("linear")
        h = self.w.canvas.gradient
        _t, _g, _geo, st, pts = h.state()
        a, b = pts["from"], pts["to"]
        at = lambda u: QPointF(a.x() + (b.x() - a.x()) * u, a.y() + (b.y() - a.y()) * u)      # noqa: E731
        QTest.mouseDClick(self.w.preview, Qt.LeftButton, Qt.NoModifier, at(0.5).toPoint())
        shots.settle()
        stops = self.asset()["fill_stops"]
        self.assertEqual(len(stops), 3)
        self.assertAlmostEqual(stops[1][0], 0.5, delta=0.02)
        self.assertEqual(pick.bar.sel, 1)
        self.drag(at(0.5), at(0.25))
        self.assertAlmostEqual(self.asset()["fill_stops"][1][0], 0.25, delta=0.02)

    def test_a_radial_gradient_moves_turns_and_squashes(self):
        self.open("radial")
        h = self.w.canvas.gradient
        _t, _g, geo0, _st, pts = h.state()
        self.drag(pts["from"], pts["from"] + QPointF(20, 0))
        geo = self.asset()["fill_ggeo"]
        self.assertGreater(geo[0], geo0[0])
        self.assertAlmostEqual(geo[2] - geo[0], geo0[2] - geo0[0], delta=0.01)     # (all of it moved)
        _t, _g, geo1, _st, pts = h.state()
        side = pts["side"]
        half = QPointF((side.x() + pts["from"].x()) / 2, (side.y() + pts["from"].y()) / 2)
        self.drag(side, half, Qt.ShiftModifier)                                 # (Shift: that axis alone)
        geo = self.asset()["fill_ggeo"]
        self.assertAlmostEqual(geo[5] - geo[1], (geo1[5] - geo1[1]) / 2, delta=0.02)
        self.assertAlmostEqual(geo[2] - geo[0], geo1[2] - geo1[0], delta=0.005)

    def test_shift_in_the_middle_of_a_drag_counts_from_where_it_began(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QMouseEvent
        self.open("radial")
        h, pv = self.w.canvas.gradient, self.w.preview
        _t, _g, geo0, _st, pts = h.state()
        got = []
        for keys in ((1, 1, 1), (0, 0, 1), (0, 0, 0), (0, 1, 0)):                # (Shift held at each move)
            for name in ("side", "to"):
                a, c = pts[name], pts["from"]
                QTest.mousePress(pv, Qt.LeftButton, Qt.NoModifier, a.toPoint())
                for f, held in zip((0.9, 0.7, 0.5), keys):
                    q = c + (a - c) * f
                    QApplication.sendEvent(pv, QMouseEvent(QEvent.MouseMove, q, pv.mapToGlobal(q), Qt.NoButton, Qt.LeftButton,
                                                           Qt.ShiftModifier if held else Qt.NoModifier))
                got.append([round(v, 6) for v in h.drag["geo"]])
                h.drag["geo"] = list(geo0)
                h._write(h.drag["target"], geo0, h.drag["stops"], h.drag["gtype"])
                QTest.mouseRelease(pv, Qt.LeftButton, Qt.NoModifier, a.toPoint())
                shots.settle()
        self.assertEqual(got[2:4], got[:2])
        self.assertEqual(got[6:], got[4:6])
        self.assertNotEqual(got[0], got[4])

    def test_a_radial_gradient_sizes_as_a_whole(self):
        """Without Shift, a radius handle sizes both axes together: the ellipse keeps its shape."""
        self.open("radial")
        h = self.w.canvas.gradient
        _t, _g, geo0, _st, pts = h.state()
        side = pts["side"]
        self.drag(side, QPointF((side.x() + pts["from"].x()) / 2, (side.y() + pts["from"].y()) / 2))
        geo = self.asset()["fill_ggeo"]
        self.assertAlmostEqual(geo[5] - geo[1], (geo0[5] - geo0[1]) / 2, delta=0.02)
        self.assertAlmostEqual(geo[2] - geo[0], (geo0[2] - geo0[0]) / 2, delta=0.02)
        _t, _g, geo1, _st, pts = h.state()
        to = pts["to"]
        self.drag(to, QPointF(pts["from"].x() + (to.x() - pts["from"].x()) * 1.5, to.y()))
        geo = self.asset()["fill_ggeo"]
        self.assertAlmostEqual(geo[2] - geo[0], (geo1[2] - geo1[0]) * 1.5, delta=0.02)
        self.assertAlmostEqual(geo[5] - geo[1], (geo1[5] - geo1[1]) * 1.5, delta=0.02)
        _t, _g, geo2, _st, pts = h.state()
        to = pts["to"]
        self.drag(to, QPointF(pts["from"].x() + (to.x() - pts["from"].x()) * 0.5, to.y()), Qt.ShiftModifier)
        geo = self.asset()["fill_ggeo"]
        self.assertAlmostEqual(geo[5] - geo[1], geo2[5] - geo2[1], delta=0.01)    # (Shift: side as it was)


if __name__ == "__main__":
    unittest.main()
