"""字幕列表 in the window: Enter cuts a line at the cursor, Backspace at its start joins it back, the strip's drag moves a
character's time, 拆成每個字, 重新斷句 and 全部取代 - each one undo step."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, library, project, subtitles, workspace  # noqa: E402
from kiasecut.ui import subtitle_list  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def wait(s=0.2):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class SubtitleListWindow(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="sublist-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        workspace.save(p, self.file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1400, 900)
        w.show()
        self.assertTrue(w.open_path(self.file))
        wait()
        text = "今天天氣很好"
        w.subtitles_made(w.apply("自動字幕", edit.add_subtitles,
                                 [(0, 3 * S, text, [[k * S // 2, (k + 1) * S // 2] for k in range(len(text))])], None))
        wait()
        self.panel = w.subtitle_list

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def words(self):
        return [subtitles.content(c) for c in self.panel.clips]

    def edit_row(self, row, cursor):
        t = self.panel.table
        t.setCurrentCell(row, 2)
        t.editItem(t.item(row, 2))
        wait(0.1)
        ed = self.panel.editor()
        self.assertIsNotNone(ed)
        ed.setCursorPosition(cursor)
        return ed

    def test_shown_after_auto_subtitles(self):
        self.assertTrue(self.panel.isVisible())
        self.assertEqual(self.words(), ["今天天氣很好"])

    def test_enter_cuts_backspace_joins(self):
        ed = self.edit_row(0, 4)
        QTest.keyClick(ed, Qt.Key_Return)
        wait()
        self.assertEqual(self.words(), ["今天天氣", "很好"])
        self.assertEqual(self.panel.clips[1]["start_us"], 2 * S)
        ed = self.panel.editor()          # (editing goes on in the new line, at its start)
        self.assertIsNotNone(ed)
        self.assertEqual(ed.cursorPosition(), 0)
        QTest.keyClick(ed, Qt.Key_Backspace)
        wait()
        self.assertEqual(self.words(), ["今天天氣很好"])
        self.win.do_undo()
        wait()
        self.assertEqual(self.words(), ["今天天氣", "很好"])

    def test_explode_regroup_replace(self):
        self.panel._each([self.panel.clips[0]["id"]], "char")
        wait()
        self.assertEqual(self.words(), list("今天天氣很好"))
        self.win.subtitle_list._run("重新斷句", subtitles.regroup, [c["id"] for c in self.panel.clips], 3, 10 * S)
        wait()
        self.assertEqual(self.words(), ["今天天", "氣很好"])
        self.panel.find_box.setText("氣")
        self.panel.repl.setText("气")
        self.panel.replace(True)
        wait()
        self.assertEqual(self.words(), ["今天天", "气很好"])

    def test_strip_drag(self):
        self.panel.table.setCurrentCell(0, 2)
        wait()
        st = self.panel.strip
        st.resize(600, 60)
        x = int(st.x_of(S // 2))                       # (the edge between 今 and 天)
        QTest.mousePress(st, Qt.LeftButton, pos=QPoint(x, 30))
        QTest.mouseMove(st, QPoint(x + 40, 30))
        QTest.mouseRelease(st, Qt.LeftButton, pos=QPoint(x + 40, 30))
        wait()
        t = subtitles.times(self.panel.clips[0])
        self.assertGreater(t[0][1], S // 2)
        self.assertEqual(t[0][1], t[1][0])

    def test_the_picked_row_is_not_the_accent_colour_and_the_editor_hides_the_words_under_it(self):
        from PySide6.QtGui import QPalette
        from kiasecut import theme
        pal = self.panel.table.palette()
        self.assertEqual(pal.color(QPalette.Highlight).name(), theme.q("panel").name())     # (the sheet's faint fill is all that shows)
        self.assertEqual(pal.color(QPalette.HighlightedText).name(), theme.q("text").name())
        ed = self.edit_row(0, 2)
        self.assertIn("background", ed.styleSheet())
        self.assertNotIn("transparent", ed.styleSheet())


if __name__ == "__main__":
    unittest.main()
