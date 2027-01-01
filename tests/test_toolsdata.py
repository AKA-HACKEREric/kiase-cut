"""The extra tools' data (toolsdata.py): my cubic-bezier curves, colour cards with Info, and a
card's colours exported / imported as a JSON string[]."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import toolsdata  # noqa: E402


class ToolsDataTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_curves(self):
        self.assertEqual(toolsdata.load_curves(self.root), [])
        toolsdata.save_curves(self.root, [{"name": "彈跳", "value": [0.34, 1.56, 0.64, 1]}])
        self.assertTrue(toolsdata.curves_file(self.root).endswith(os.path.join("preset", "curve", "curves.json")))
        self.assertEqual(toolsdata.load_curves(self.root), [{"name": "彈跳", "value": [0.34, 1.56, 0.64, 1.0]}])
        self.assertEqual(toolsdata.bezier_text([0.34, 1.56, 0.64, 1.0]), "cubic-bezier(0.34, 1.56, 0.64, 1)")

    def test_cards(self):
        path = toolsdata.save_card(self.root, {"name": "海邊", "info": "夏天", "colors": ["#1E90FF", "nope", "#ffd70080"]})
        self.assertEqual(os.path.dirname(path), toolsdata.palette_dir(self.root))
        card, = toolsdata.load_cards(self.root)
        self.assertEqual((card["name"], card["info"], card["colors"]), ("海邊", "夏天", ["#1e90ff", "#ffd70080"]))
        out = os.path.join(self.root, "x.json")
        toolsdata.export_colors(card, out)
        with open(out, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), ["#1e90ff", "#ffd70080"])
        self.assertEqual(toolsdata.import_colors(out), ["#1e90ff", "#ffd70080"])
        toolsdata.save_card(self.root, {"name": "海邊", "info": "", "colors": []})       # a second of the same name
        self.assertEqual(len(toolsdata.load_cards(self.root)), 2)
        with open(out, "w") as fh:
            json.dump([1, 2], fh)
        with self.assertRaises(ValueError):
            toolsdata.import_colors(out)


class MovedTests(unittest.TestCase):
    """What was kept in tools/ is copied into preset/ once, and stays in tools/ as well."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.put("tools/cubic-bezier-tools/curves.json", [{"name": "舊曲線", "value": [0.1, 0.2, 0.3, 1.0]}])
        self.put("tools/lfo/presets.json", [])
        self.put("tools/palette/海.json", {"name": "海", "info": "", "colors": ["#1e90ff"]})
        self.put("tools/palette/山.json", {"name": "山", "info": "", "colors": ["#228822"]})

    def put(self, rel, data):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        return path

    def again(self):
        toolsdata._used.clear()                                    # (the program started again)

    def test_copied_once_and_left_there(self):
        self.assertEqual([c["name"] for c in toolsdata.load_curves(self.root)], ["舊曲線"])
        cards = toolsdata.load_cards(self.root)
        self.assertEqual({c["name"] for c in cards}, {"海", "山"})
        self.assertTrue(all(os.path.join("preset", "palette") in c["file"] for c in cards))
        self.assertTrue(os.path.exists(os.path.join(self.root, "tools", "palette", "海.json")))
        toolsdata.delete_card(next(c for c in cards if c["name"] == "海"))
        self.again()
        self.assertEqual([c["name"] for c in toolsdata.load_cards(self.root)], ["山"])        # (what was deleted does not come back)

    def test_what_is_new_is_not_written_over(self):
        self.put("preset/palette/海.json", {"name": "海", "info": "new", "colors": []})
        self.assertEqual([(c["name"], c["info"]) for c in toolsdata.load_cards(self.root)], [("海", "new")])

    def test_a_first_save_keeps_the_old_ones(self):
        toolsdata.save_curves(self.root, toolsdata.load_curves(self.root) + [{"name": "新", "value": [0, 0, 1, 1]}])
        self.again()
        self.assertEqual([c["name"] for c in toolsdata.load_curves(self.root)], ["舊曲線", "新"])
        path = toolsdata.save_card(self.root, {"name": "天", "info": "", "colors": []})
        self.assertEqual(len(toolsdata.load_cards(self.root)), 3)
        self.assertTrue(os.path.exists(path))

    def test_a_copy_that_failed_is_tried_again(self):
        from unittest import mock
        with mock.patch("shutil.copytree", side_effect=OSError("disk full")):
            self.assertEqual([c["name"] for c in toolsdata.load_curves(self.root)], ["舊曲線"])       # (the old ones are used)
        self.assertFalse(os.path.exists(os.path.join(self.root, "preset", "curve")))
        self.again()
        self.assertEqual([c["name"] for c in toolsdata.load_curves(self.root)], ["舊曲線"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "preset", "curve", "curves.json")))

    def test_saved_after_a_copy_that_failed(self):
        """(On Windows a virus scanner that holds the copy just made has its rename refused.)"""
        from unittest import mock
        with mock.patch("os.replace", side_effect=PermissionError(13, "held")):
            cards = toolsdata.load_cards(self.root)
            toolsdata.load_curves(self.root)
        toolsdata.save_curves(self.root, toolsdata.load_curves(self.root) + [{"name": "新", "value": [0, 0, 1, 1]}])
        toolsdata.save_card(self.root, dict(next(c for c in cards if c["name"] == "海"), info="改過"))
        toolsdata.save_card(self.root, {"name": "天", "info": "", "colors": []})
        self.again()
        self.assertEqual([c["name"] for c in toolsdata.load_curves(self.root)], ["舊曲線", "新"])
        cards = toolsdata.load_cards(self.root)
        self.assertEqual({(c["name"], c["info"]) for c in cards}, {("海", "改過"), ("山", ""), ("天", "")})
        self.assertTrue(all(os.path.join("preset", "palette") in c["file"] for c in cards))

    def test_nothing_there(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.assertEqual((toolsdata.load_curves(root), toolsdata.load_lfos(root), toolsdata.load_cards(root)), ([], [], []))
        self.assertEqual(os.listdir(root), [])


class BezierPlayTests(unittest.TestCase):
    def test_nothing_moves_until_play_is_pressed(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from kiasecut.ui.tools import BezierTool
        APP = QApplication.instance() or QApplication([])
        tool = BezierTool(lambda: tempfile.mkdtemp())
        pv = tool.preview
        self.assertFalse(pv.timer.isActive())                       # (at rest at the start, no timer running)
        self.assertEqual((pv.k, pv.playing()), (0.0, False))
        QTest.qWait(60)
        self.assertEqual(pv.k, 0.0)
        tool.seconds.setValue(0.2)
        self.assertEqual(pv.seconds, 0.2)
        done = []
        pv.finished.connect(lambda: done.append(1))
        tool.play_btn.click()
        self.assertTrue(pv.playing())
        QTest.qWait(80)
        self.assertTrue(0.0 < pv.k < 1.0)                           # (on its way)
        QTest.qWait(400)
        self.assertEqual((pv.k, pv.playing(), done, pv.timer.isActive()), (1.0, False, [1], False))
        tool.play_btn.click()                                       # (again from the start)
        self.assertLess(pv.k, 0.5)
        pv.reset()
        self.assertEqual((pv.k, pv.timer.isActive()), (0.0, False))
        tool.close()


class BezierDragTests(unittest.TestCase):
    def test_shift_turns_a_handle_in_steps_of_45_degrees(self):
        from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from kiasecut.ui.tools import BezierField
        APP = QApplication.instance() or QApplication([])
        f = BezierField()
        f.resize(300, 600)
        f.set_value([0.42, 0.0, 0.58, 1.0])
        start = f.at(0.42, 0.0).toPoint()

        def move(to, mods=Qt.NoModifier):
            f.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(to), f.mapToGlobal(QPointF(to)), Qt.NoButton,
                                         Qt.LeftButton, mods))
        QTest.mousePress(f, Qt.LeftButton, Qt.NoModifier, start)
        move(start + QPoint(30, -10), Qt.ShiftModifier)                    # nearly level: level with the start
        self.assertGreater(f.v[0], 0.42)
        self.assertEqual(f.v[1], 0.0)
        move(f.at(0.5, 0.4), Qt.ShiftModifier)
        self.assertGreater(f.v[0], 0.4)
        self.assertAlmostEqual(f.v[0], f.v[1], places=2)
        move(f.at(0.1, 0.7), Qt.ShiftModifier)                             # nearly up: right over it
        self.assertEqual(f.v[0], 0.0)
        self.assertGreater(f.v[1], 0.6)
        move(f.at(0.95, -1.4), Qt.ShiftModifier)                           # past the bottom: shorter, still at 45 degrees
        self.assertEqual(f.v[:2], [0.5, -0.5])
        move(start + QPoint(30, -60))                                      # no Shift: free
        self.assertGreater(f.v[0], 0.42)
        self.assertGreater(f.v[1], 0.0)
        QTest.mouseRelease(f, Qt.LeftButton, Qt.NoModifier, start)
        self.assertEqual(f.v[2:], [0.58, 1.0])                             # (the other handle did not move)
        QTest.mousePress(f, Qt.LeftButton, Qt.NoModifier, f.at(0.58, 1.0).toPoint())
        move(f.at(0.5, 0.6), Qt.ShiftModifier)                             # the other one: round the end
        self.assertAlmostEqual(1 - f.v[2], 1 - f.v[3], places=2)
        self.assertGreater(1 - f.v[2], 0.4)
        QTest.mouseRelease(f, Qt.LeftButton, Qt.NoModifier, start)


if __name__ == "__main__":
    unittest.main()
