"""The program's own file picker (ui/filepicker.py, Android's in place of QFileDialog): picking one file, many, filtering,
a save name and a folder; androidfiles' four functions hand it over on Android only."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

APP = QApplication.instance() or QApplication([])

from kiasecut.ui import androidfiles, filepicker  # noqa: E402
from kiasecut.ui.filepicker import FOLDER, MANY, OPEN, SAVE, FilePicker  # noqa: E402

VIDEO_FILTER = "影片 (*.mp4 *.mov);;圖片 (*.png *.jpg);;所有檔案 (*)"


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "Camera"))
        for name in ("b.mp4", "a.MOV", "c.png", "notes.txt", ".hidden.mp4"):
            open(os.path.join(self.root, name), "wb").close()
        img = QImage(400, 300, QImage.Format_RGB32)
        img.fill(QColor("red"))
        img.save(os.path.join(self.root, "c.png"))
        QSettings(*filepicker.SETTINGS).remove(filepicker.RECENT_KEY)
        self.addCleanup(QSettings(*filepicker.SETTINGS).remove, filepicker.RECENT_KEY)
        self.addCleanup(shutil.rmtree, self.root, True)

    def picker(self, mode=OPEN, name_filter=VIDEO_FILTER, name=""):
        p = FilePicker(None, "", self.root, name_filter, mode, name)
        p.resize(900, 600)
        p.show()
        APP.processEvents()
        self.addCleanup(p.close)
        return p

    def names(self, p):
        return [p.model.item(r).text() for r in range(p.model.rowCount())]

    def index(self, p, name):
        return next(p.model.index(r, 0) for r in range(p.model.rowCount()) if p.model.item(r).text() == name)

    def test_folders_first_then_the_filters_files_by_name_no_hidden(self):
        p = self.picker()
        self.assertEqual(self.names(p), ["Camera", "a.MOV", "b.mp4"])

    def test_the_filter_box_changes_what_is_shown(self):
        p = self.picker()
        p.filter_box.setCurrentIndex(1)
        self.assertEqual(self.names(p), ["Camera", "c.png"])
        p.filter_box.setCurrentIndex(2)
        self.assertEqual(self.names(p), ["Camera", "a.MOV", "b.mp4", "c.png", "notes.txt"])
        self.assertEqual(p.selected_filter(), "所有檔案 (*)")

    def test_one_tap_on_a_file_picks_it(self):
        p = self.picker()
        p._tapped(self.index(p, "b.mp4"))
        self.assertEqual(p.result(), QDialog.Accepted)
        self.assertEqual(p.selected_files(), [os.path.join(self.root, "b.mp4")])
        self.assertEqual(filepicker.recent()[0], self.root)            # (the folder is offered on the left next time)

    @unittest.skipIf(os.name == "nt", "the picker's folders are Android's (/storage/...): no drive letters")
    def test_a_tap_on_a_folder_goes_in_and_the_crumbs_go_back(self):
        p = self.picker()
        p._tapped(self.index(p, "Camera"))
        self.assertEqual(p.folder, os.path.join(self.root, "Camera"))
        self.assertEqual(p.result(), 0)
        p.go_up()
        self.assertEqual(p.folder, self.root)
        self.assertEqual(filepicker.crumbs(os.path.join(self.root, "Camera"))[-1], ("Camera", os.path.join(self.root, "Camera")))

    def test_many_a_long_press_starts_ticking(self):
        p = self.picker(MANY)
        self.assertFalse(p.ok_btn.isVisible())
        rect = p.view.visualRect(self.index(p, "b.mp4"))
        p._held(rect.center())                                          # (a held finger: a right click)
        self.assertTrue(p.picking)
        self.assertTrue(p.many_btn.isChecked())
        p._tapped(self.index(p, "a.MOV"))
        self.assertEqual(p.result(), 0)                                 # (a tap ticks now, it does not pick)
        self.assertEqual(p.ok_btn.text(), "匯入 2 個")
        self.assertEqual(self.index(p, "a.MOV").data(Qt.CheckStateRole), Qt.Checked.value)
        p._tapped(self.index(p, "b.mp4"))                               # (untick)
        p.finish()
        self.assertEqual(p.selected_files(), [os.path.join(self.root, "a.MOV")])

    def test_many_the_button_starts_ticking_and_ticks_stay_across_folders(self):
        p = self.picker(MANY)
        p.many_btn.click()
        p.tick(os.path.join(self.root, "b.mp4"))
        p.go(os.path.join(self.root, "Camera"))
        p.go_up()
        self.assertEqual(self.index(p, "b.mp4").data(Qt.CheckStateRole), Qt.Checked.value)
        p.many_btn.click()                                              # (off: nothing ticked)
        self.assertEqual(p.chosen, [])

    def test_a_held_finger_is_not_a_tap(self):
        p = self.picker(MANY)
        idx = self.index(p, "b.mp4")
        with mock.patch.object(filepicker.touch, "scale", return_value=2.0):
            p.pressed_at = filepicker.time.monotonic() - 1.0             # (held a second: touch.py's click, then its right click)
            p._clicked(idx)
            self.assertEqual(p.result(), 0)
            p._held(p.view.visualRect(idx).center())
            self.assertEqual(p.chosen, [os.path.join(self.root, "b.mp4")])
            p.pressed_at = filepicker.time.monotonic()                  # (a quick tap ticks one more)
            p._clicked(self.index(p, "a.MOV"))
        self.assertEqual(len(p.chosen), 2)

    def test_the_filter_box_shows_the_names_only(self):
        p = self.picker()
        self.assertEqual([p.filter_box.itemText(i) for i in range(3)], ["影片", "圖片", "所有檔案"])

    def test_open_one_has_no_ticking(self):
        p = self.picker(OPEN)
        p._held(p.view.visualRect(self.index(p, "b.mp4")).center())
        self.assertFalse(p.picking)

    def test_save_a_name_with_the_filters_ending(self):
        p = self.picker(SAVE, "專案 (*.kiasecut.json)", name="我的專案")
        self.assertTrue(p.name_edit.isVisible())
        self.assertEqual(p.save_path(), os.path.join(self.root, "我的專案.kiasecut.json"))
        p.finish()
        self.assertEqual(p.selected_files(), [os.path.join(self.root, "我的專案.kiasecut.json")])

    def test_save_over_a_file_asks_first(self):
        p = self.picker(SAVE, VIDEO_FILTER)
        p._tapped(self.index(p, "b.mp4"))                               # (a tap gives its name)
        self.assertEqual(p.name_edit.text(), "b.mp4")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No) as asked:
            p.finish()
        asked.assert_called_once()
        self.assertEqual(p.result(), 0)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            p.finish()
        self.assertEqual(p.selected_files(), [os.path.join(self.root, "b.mp4")])

    def test_folder_shows_only_folders_and_picks_the_one_shown(self):
        p = self.picker(FOLDER, "")
        self.assertEqual(self.names(p), ["Camera"])
        p._tapped(self.index(p, "Camera"))
        p.finish()
        self.assertEqual(p.selected_files(), [os.path.join(self.root, "Camera")])

    def test_grid_and_list(self):
        p = self.picker()
        self.assertEqual(p.view.iconSize(), filepicker.CARD)
        p.view_btn.click()
        self.assertEqual(p.view.iconSize(), filepicker.ROW)
        self.assertEqual(self.names(p), ["Camera", "a.MOV", "b.mp4"])

    def test_a_pictures_card_is_made(self):
        img = filepicker.picture_of(os.path.join(self.root, "c.png"))
        self.assertFalse(img.isNull())
        self.assertLessEqual(img.width(), filepicker.CARD.width())
        self.assertTrue(filepicker.picture_of(os.path.join(self.root, "notes.txt")).isNull())

    @unittest.skipIf(os.name == "nt", "the picker's folders are Android's (/storage/...): no drive letters")
    def test_storage_that_cannot_be_listed_has_no_sd_cards(self):
        with mock.patch.object(filepicker.os, "listdir", side_effect=PermissionError(13, "denied")):
            self.assertEqual(filepicker.cards(), [])                   # (Android 16: /storage is not readable)
            self.assertEqual(filepicker.crumbs("/a/b")[-1], ("b", "/a/b"))

    def test_kinds(self):
        self.assertEqual([filepicker.kind(n) for n in ("a.MP4", "b.jpg", "c.wav", "d.ttf", "e.kiasecut.json", "f.txt")],
                         ["video", "picture", "sound", "font", "project", "file"])

    def test_filter_text(self):
        self.assertEqual(filepicker.parse_filter("影片 (*.mp4 *.MOV);;*.png"),
                         [("影片 (*.mp4 *.MOV)", ["*.mp4", "*.mov"]), ("*.png", ["*.png"])])


class HandOverTests(unittest.TestCase):
    def test_the_desktop_keeps_its_dialog(self):
        with mock.patch.dict(os.environ, {"KIASECUT_PICKER": ""}), mock.patch.object(sys, "platform", "linux"):
            self.assertFalse(androidfiles.own())

    def test_android_uses_the_picker(self):
        with mock.patch.object(sys, "platform", "android"):
            self.assertTrue(androidfiles.own())
            with mock.patch.object(androidfiles, "_pick", return_value=(["/x/a.mp4", "/x/b.mp4"], "影片")) as pick:
                self.assertEqual(androidfiles.open_file(None, "", "/x", VIDEO_FILTER), ("/x/a.mp4", "影片"))
                self.assertEqual(androidfiles.open_files(None, "", "/x", VIDEO_FILTER), (["/x/a.mp4", "/x/b.mp4"], "影片"))
                self.assertEqual(androidfiles.existing_directory(None, "", "/x"), "/x/a.mp4")
            self.assertEqual([c.args[4] for c in pick.call_args_list], ["open", "many", "folder"])
            with mock.patch.object(androidfiles, "_pick", return_value=([], "")):
                self.assertEqual(androidfiles.save_file(None, "", "/x/p.kiasecut.json", ""), ("", ""))


if __name__ == "__main__":
    unittest.main()
