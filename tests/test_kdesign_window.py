"""KiaseDesign's files in the window: it starts on the home tab; 新增 / 開啟 / 儲存 / 另存新檔 with Lunacy's keys; a tab
shows its file's name and an unsaved mark; a document with unsaved changes is asked about before it closes (儲存 / 不儲存 /
取消); the home tab lists the recent files, kept in KiaseDesign's own settings; a .kdesign given on the command line opens;
a document made, edited, saved, closed and opened again from the recent list looks the same."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, QRectF, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, project, shortcuts  # noqa: E402
from kiasedesign import __main__ as entry, document, kdesign, prefs, shots  # noqa: E402
from kiasedesign.window import UNSAVED, DesignWindow  # noqa: E402


def pixels(img):
    img = img.convertToFormat(QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4).copy()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-window-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        prefs.own().clear()
        self.w = None

    def window(self, *args, win=None):
        w = self.w = win or DesignWindow(*args)
        w.asked, w.warned = [], []
        w.answer = "cancel"
        w.ask_unsaved = lambda doc: w.asked.append(doc.title) or w.answer
        w.warn = lambda text, detail="": w.warned.append(text)
        w.pick_open = lambda: self.fail("a file dialog nobody answers")
        w.pick_save = lambda doc: self.fail("a file dialog nobody answers")
        w.show()
        shots.settle(10)
        self.addCleanup(self.close, w)
        return w

    def close(self, w):
        w.shutdown()
        w.close()
        w.deleteLater()
        shots.settle()

    def path(self, name="a.kdesign"):
        return os.path.join(self.dir, name).replace("\\", "/")

    def tab(self, i=None):
        return self.w.topbar.tabs.tabText(self.w.current if i is None else i)

    def draw(self, w, key="shape.star"):
        w.add_shape(key, QRectF(100, 100, 300, 200))
        shots.settle()


class HomeTests(Base):
    def test_the_program_starts_on_the_home_tab(self):
        w = self.window()
        self.assertTrue(w.at_home)
        self.assertEqual((len(w.docs), w.topbar.tabs.count()), (0, 0))
        self.assertTrue(w.home.isVisible())
        self.assertEqual(w.home.geometry(), w.stage.rect())                  # it covers the stage, cards and all
        self.assertTrue(w.topbar.home.isChecked())
        self.assertEqual(w.home.files.count(), 0)
        self.assertEqual(w.windowTitle(), "KiaseDesign")
        for key in (Qt.Key_R, Qt.Key_V, Qt.Key_Delete, Qt.Key_Space):       # keys that work on a document do nothing here
            QTest.keyClick(w, key)
        QTest.keyClick(w, Qt.Key_Z, Qt.ControlModifier)
        QTest.keyClick(w, Qt.Key_S, Qt.ControlModifier)                      # (儲存: nothing to save, nothing asked)
        QTest.keyClick(w, Qt.Key_W, Qt.ControlModifier)
        QTest.keyClick(w, Qt.Key_Tab, Qt.ControlModifier)
        w.topbar.theme_btn.click()                                           # (淺色 and back: no document needed)
        w.topbar.theme_btn.click()
        w.resize(1200, 800)
        shots.settle()
        self.assertTrue(w.at_home)

    def test_new_from_the_home_tab_and_back(self):
        w = self.window()
        QTest.mouseClick(w.home.new_btn, Qt.LeftButton)
        shots.settle()
        self.assertFalse(w.at_home)
        self.assertFalse(w.home.isVisible())
        self.assertEqual((len(w.docs), w.current, self.tab()), (1, 0, "未命名 1"))
        self.assertEqual(w.windowTitle(), "未命名 1 - KiaseDesign")
        QTest.keyClick(w, Qt.Key_N, Qt.ControlModifier)                      # Ctrl+N: another one
        shots.settle()
        self.assertEqual((len(w.docs), w.current, self.tab()), (2, 1, "未命名 2"))
        QTest.mouseClick(w.topbar.home, Qt.LeftButton)                       # ⌂: the home tab; the documents stay open
        shots.settle()
        self.assertTrue(w.at_home and w.home.isVisible())
        self.assertEqual(len(w.docs), 2)
        self.assertFalse(w.topbar.zoom.isEnabled())
        bar = w.topbar.tabs
        QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(1).center())    # the tab that was in front, clicked: back to it
        shots.settle()
        self.assertFalse(w.at_home)
        self.assertEqual(w.current, 1)
        self.assertTrue(w.topbar.zoom.isEnabled())
        QTest.keyClick(w, Qt.Key_R)                                          # (and its keys work again)
        self.assertEqual(w.tool, "rect")

    def test_closing_the_last_tab_leaves_the_home_tab(self):
        w = self.window()
        w.new_document()
        QTest.keyClick(w, Qt.Key_W, Qt.ControlModifier)
        shots.settle()
        self.assertEqual(len(w.docs), 0)
        self.assertTrue(w.at_home and w.home.isVisible())
        self.assertEqual(w.asked, [])                                        # (nothing was changed: nothing asked)

    def test_a_tab_closed_while_the_home_tab_shows(self):
        w = self.window()
        w.new_document()
        w.new_document()
        w.show_home()
        w.topbar.tabs.tabCloseRequested.emit(0)
        shots.settle()
        self.assertTrue(w.at_home)
        self.assertEqual([d.title for d in w.docs], ["未命名 2"])
        w.switch(0)
        self.assertEqual(self.tab(), "未命名 2")

    def test_tabs_dragged_along_the_bar_keep_their_documents(self):
        w = self.window()
        a, b, c = w.new_document(), w.new_document(), w.new_document()
        w.topbar.tabs.moveTab(2, 0)
        self.assertEqual(w.docs, [c, a, b])
        self.assertIs(w.doc, c)
        self.assertEqual([self.tab(i) for i in range(3)], [d.title for d in w.docs])
        w.switch(1)
        self.assertIs(w.doc, a)
        self.assertIs(w.stage.canvases.currentWidget(), a.canvas.preview)

    def test_an_edit_that_brings_back_what_was_saved_loses_the_mark_once_the_document_rests(self):
        from kiasedesign import window
        w = self.window()
        doc = w.new_document()
        self.draw(w)
        self.assertTrue(w.save_as(path=self.path("back")))
        cid = w.session.primary
        x = w.session.clip(cid)["transform"]["x"]
        w.session.apply("移動", lambda lvl: edit.set_param(lvl, cid, "transform", "x", x + 0.1))
        self.assertEqual(self.tab(), "back" + UNSAVED)
        w.session.apply("移動", lambda lvl: edit.set_param(lvl, cid, "transform", "x", x))      # (as saved, in another step)
        self.assertEqual(self.tab(), "back" + UNSAVED)                       # (a guess meanwhile)
        QTest.qWait(window.BOARD_THUMB_MS + 150)
        self.assertEqual(self.tab(), "back")
        self.assertFalse(doc.dirty(exact=True))


class SaveTests(Base):
    def test_lunacy_keys(self):
        prefs.register()
        self.assertEqual([list(shortcuts.keys(c)) for c in ("design.new", "design.open", "design.save", "design.save_as")],
                         [["Ctrl+N"], ["Ctrl+O"], ["Ctrl+S"], ["Ctrl+Shift+S"]])
        w = self.window()
        w.new_document()
        self.draw(w)
        asked = []
        w.pick_save = lambda doc: asked.append("save") or self.path("keys.kdesign")
        QTest.keyClick(w, Qt.Key_S, Qt.ControlModifier)                      # never saved: asks a name
        self.assertEqual(asked, ["save"])
        self.assertTrue(os.path.isfile(self.path("keys.kdesign")))
        self.draw(w, "shape.circle")
        QTest.keyClick(w, Qt.Key_S, Qt.ControlModifier)                      # then it does not
        self.assertEqual(asked, ["save"])
        self.assertFalse(w.doc.dirty())
        w.pick_save = lambda doc: asked.append("as") or self.path("copy.kdesign")
        QTest.keyClick(w, Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier)   # 另存新檔
        self.assertEqual(asked, ["save", "as"])
        self.assertEqual(self.tab(), "copy")
        w.pick_open = lambda: asked.append("open") or self.path("keys.kdesign")
        QTest.keyClick(w, Qt.Key_O, Qt.ControlModifier)
        shots.settle()
        self.assertEqual(asked, ["save", "as", "open"])
        self.assertEqual([d.title for d in w.docs], ["copy", "keys"])
        menu = w.topbar.menus.actions()[0].menu()
        self.assertEqual([a.text() for a in menu.actions() if a.text()][:6], ["新增", "開啟…", "最近開啟", "儲存", "另存新檔…", "關閉分頁"])

    def test_the_tab_shows_the_name_and_the_unsaved_mark(self):
        w = self.window()
        doc = w.new_document()
        self.assertEqual(self.tab(), "未命名 1")
        self.assertFalse(doc.dirty())
        self.draw(w)
        self.assertTrue(doc.dirty())
        self.assertEqual(self.tab(), "未命名 1" + UNSAVED)
        self.assertEqual(w.windowTitle(), "未命名 1" + UNSAVED + " - KiaseDesign")
        w.undo()
        self.assertEqual(self.tab(), "未命名 1")                             # (undone again: nothing to save)
        w.redo()
        self.assertEqual(self.tab(), "未命名 1" + UNSAVED)
        self.assertTrue(w.save_as(path=self.path("poster")))                 # (the ending is added)
        self.assertEqual(doc.path, self.path("poster.kdesign"))
        self.assertEqual(self.tab(), "poster")
        self.assertEqual(w.topbar.tabs.tabToolTip(0), self.path("poster.kdesign"))
        self.assertEqual(w.windowTitle(), "poster - KiaseDesign")
        self.draw(w, "shape.circle")
        self.assertEqual(self.tab(), "poster" + UNSAVED)
        w.undo()
        self.assertEqual(self.tab(), "poster")                               # back to what the file holds
        w.undo()
        self.assertEqual(self.tab(), "poster" + UNSAVED)                     # (before it: differs from the file)
        self.assertTrue(w.save())
        self.assertEqual(self.tab(), "poster")
        other = w.new_document()                                             # a tab not in front shows its own mark
        w.switch(0)
        other.session.add_page()
        self.assertEqual(self.tab(1), "未命名 2" + UNSAVED)
        self.assertEqual(self.tab(0), "poster")

    def test_made_edited_saved_closed_and_opened_again_from_the_recent_list_looks_the_same(self):
        w = self.window()
        QTest.mouseClick(w.home.new_btn, Qt.LeftButton)
        self.draw(w, "shape.star")
        self.draw(w, "shape.circle")
        w.add_text((300, 500))
        star = next(c for c in w.session.level_clips() if (c.get("asset") or {}).get("family") == "star")
        w.session.select({star["id"]}, star["id"])
        w.add_effect("builtin:blur")
        w.on_backdrop([star["id"]], True, None)
        w.session.select_artboard()
        w.session.apply("fill", lambda lvl: lvl.update(design_fill="#203040"))
        shots.settle()
        ids = [c["id"] for c in w.session.level_clips()]
        before = pixels(document.picture(w.session.root, w.session.kid))
        w.fit_all()
        shots.settle(10)
        shown = pixels(w.preview.grab().toImage())
        self.assertTrue(w.save_as(path=self.path("made.kdesign")))
        self.assertTrue(w.close_document(0))
        shots.settle()
        self.assertTrue(w.at_home)
        self.assertEqual(w.home.paths(), [self.path("made.kdesign")])        # the home tab lists it, with its preview
        item = w.home.files.item(0)
        self.assertEqual(item.text(), "made")
        self.assertFalse(item.icon().isNull())
        shutil.rmtree(document.cache_dir(), ignore_errors=True)              # (nothing but the file itself)
        rect = w.home.files.visualItemRect(item)
        QTest.mouseClick(w.home.files.viewport(), Qt.LeftButton, pos=rect.center())
        shots.settle(10)
        self.assertFalse(w.at_home)
        self.assertEqual((len(w.docs), self.tab(), w.doc.path), (1, "made", self.path("made.kdesign")))
        self.assertFalse(w.doc.dirty())
        self.assertEqual([c["id"] for c in w.session.level_clips()], ids)
        after = pixels(document.picture(w.session.root, w.session.kid))
        self.assertGreater(before[..., :3].std(), 5)
        self.assertEqual(int(np.abs(before.astype(int) - after).max()), 0)
        w.fit_all()
        shots.settle(10)
        again = pixels(w.preview.grab().toImage())                           # and the canvas shows the same
        self.assertEqual(shown.shape, again.shape)
        self.assertLess(float(np.abs(shown.astype(int) - again).mean()), 0.5)
        self.draw(w, "shape.rect")                             # it is edited and saved on
        self.assertEqual(self.tab(), "made" + UNSAVED)
        self.assertTrue(w.save())
        self.assertEqual(len(kdesign.read(self.path("made.kdesign"))[0]["compounds"][w.session.kid]["tracks"]),
                         len(w.session.level()["tracks"]))

    def test_a_page_of_several_artboards_and_its_pasteboard_opens_as_it_was_saved(self):
        w = self.window()
        QTest.mouseClick(w.home.new_btn, Qt.LeftButton)
        s = w.session
        first = s.kid
        self.draw(w, "shape.star")
        star = s.primary
        phone = w.new_artboard((393, 852))
        s.select_artboard(phone)
        w.design.set_value("fill", False)                                    # (see-through)
        w.design.set_value("clip_content", False)
        s.set_level(first)
        s.select({star})
        s.move_selection_to(None)                                            # (the star on the pasteboard)
        w.fit_all()
        shots.settle(10)
        w.canvas.redraw()
        shown = pixels(w.preview.grab().toImage())
        self.assertTrue(w.save_as(path=self.path("boards.kdesign")))
        self.assertTrue(w.close_document(0))
        doc = w.open_file(self.path("boards.kdesign"))
        shots.settle(10)
        s = doc.session
        root = s.root
        self.assertEqual((s.boards(), s.kid), ([first, phone], first))
        self.assertEqual(document.rect_of(root, phone), (1380, 0, 393, 852))
        lvl = root["compounds"][phone]
        self.assertEqual((lvl["design_fill_on"], lvl["design_clip"]), (False, False))
        self.assertEqual(document.level_of(root, s.page, star), s.page["pasteboard"])
        w.fit_all()
        shots.settle(10)
        w.canvas.redraw()
        again = pixels(w.preview.grab().toImage())                           # (both artboards and the star beside them)
        self.assertEqual(shown.shape, again.shape)
        self.assertLess(float(np.abs(shown.astype(int) - again).mean()), 0.5)
        self.assertGreater(shown[..., :3].std(), 5)
        small = QImage.fromData(kdesign.read_preview(self.path("boards.kdesign")))
        self.assertAlmostEqual(small.width() / small.height(), 1280 / 840, delta=0.01)     # (preview.png: the first artboard)

    def test_a_file_already_open_is_not_opened_twice(self):
        w = self.window()
        w.new_document()
        w.save_as(path=self.path())
        w.new_document()
        self.assertIs(w.open_file(self.path()), w.docs[0])
        self.assertEqual((len(w.docs), w.current), (2, 0))

    def test_a_file_that_cannot_be_opened_says_why(self):
        w = self.window()
        w.new_document()
        w.save_as(path=self.path())
        w.close_document(0)
        import json
        import zipfile
        with zipfile.ZipFile(self.path()) as z:
            files = {i.filename: z.read(i) for i in z.infolist()}
        m = json.loads(files["manifest.json"])
        m.update(version=99, min_reader=99)
        files["manifest.json"] = json.dumps(m).encode()
        with zipfile.ZipFile(self.path("new.kdesign"), "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        self.assertIsNone(w.open_file(self.path("new.kdesign")))
        self.assertEqual(len(w.warned), 1)
        self.assertIn("較新版本的 KiaseDesign", w.warned[0])
        with open(self.path("bad.kdesign"), "wb") as fh:
            fh.write(b"nothing")
        self.assertIsNone(w.open_file(self.path("bad.kdesign")))
        self.assertIn("bad.kdesign", w.warned[1])
        self.assertIsNone(w.open_file(self.path("gone.kdesign")))
        self.assertEqual(len(w.warned), 3)
        self.assertEqual(len(w.docs), 0)
        self.assertTrue(w.at_home)
        self.assertNotIn(self.path("new.kdesign"), prefs.recent())

    def test_a_save_that_fails_says_so_and_keeps_the_mark(self):
        w = self.window()
        doc = w.new_document()
        self.draw(w)
        with mock.patch("os.replace", side_effect=OSError(13, "Permission denied")):
            self.assertFalse(w.save_as(path=self.path()))
        self.assertEqual(len(w.warned), 1)
        self.assertIsNone(doc.path)
        self.assertEqual(self.tab(), "未命名 1" + UNSAVED)
        self.assertEqual(prefs.recent(), [])

    def test_a_file_on_the_command_line_opens(self):
        w = self.window()
        w.new_document()
        self.draw(w)
        w.save_as(path=self.path("given.kdesign"))
        w.save_as(path=self.path("second.kdesign"))
        started = self.window(win=entry.start(["kiasedesign", self.path("given.kdesign"), self.path("second.kdesign")]))
        self.assertEqual([d.title for d in started.docs], ["given", "second"])
        self.assertFalse(started.at_home)
        self.assertEqual(len(started.session.level_clips()), 1)
        empty = self.window(win=entry.start(["kiasedesign"]))
        self.assertTrue(empty.at_home)
        self.assertEqual(empty.home.paths()[:2], [self.path("second.kdesign"), self.path("given.kdesign")])


class UnsavedTests(Base):
    def dirty(self):
        w = self.window()
        doc = w.new_document()
        self.draw(w)
        return w, doc

    def test_cancel_keeps_the_document_open(self):
        w, doc = self.dirty()
        self.assertFalse(w.close_document(0))
        self.assertEqual(w.asked, ["未命名 1"])
        self.assertEqual(w.docs, [doc])
        self.assertTrue(doc.dirty())

    def test_discard_closes_without_saving(self):
        w, _doc = self.dirty()
        w.answer = "discard"
        self.assertTrue(w.close_document(0))
        self.assertEqual((w.asked, w.docs), (["未命名 1"], []))
        self.assertEqual(os.listdir(self.dir), [])

    def test_save_saves_then_closes(self):
        w, _doc = self.dirty()
        w.answer = "save"
        w.pick_save = lambda doc: self.path("kept.kdesign")
        self.assertTrue(w.close_document(0))
        self.assertEqual(w.docs, [])
        root, _kept = kdesign.read(self.path("kept.kdesign"))
        self.assertEqual(len(list(project.walk_clips(root["compounds"][document.first_artboard(root)]["tracks"]))), 1)

    def test_save_with_no_name_chosen_keeps_it_open(self):
        w, doc = self.dirty()
        w.answer = "save"
        w.pick_save = lambda doc: ""
        self.assertFalse(w.close_document(0))
        self.assertEqual(w.docs, [doc])

    def test_a_saved_document_closes_without_a_question(self):
        w, _doc = self.dirty()
        w.save_as(path=self.path())
        self.assertTrue(w.close_document(0))
        self.assertEqual(w.asked, [])

    def test_closing_the_window_asks_about_every_unsaved_document(self):
        w, _doc = self.dirty()
        w.new_document()                                                     # (nothing changed in this one)
        third = w.new_document()
        self.draw(w)
        self.assertFalse(w.close())                                          # 取消: the window stays
        self.assertTrue(w.isVisible())
        self.assertEqual(w.asked, ["未命名 1"])
        w.answer = "discard"
        w.asked.clear()
        self.assertIs(w.doc, w.docs[0])                                      # (the one asked about was put in front)
        self.assertTrue(w.close())
        self.assertEqual(w.asked, ["未命名 1", third.title])

    def test_a_window_shut_down_closes_without_asking(self):
        w, _doc = self.dirty()
        w.shutdown()                                                         # (what a test or a screenshot run does first)
        self.assertTrue(w.close())
        self.assertEqual(w.asked, [])

    def test_the_question_is_a_box_with_three_buttons(self):
        w, doc = self.dirty()
        del w.ask_unsaved                                                    # (the window's own question)
        seen = {}

        def answer(which):
            box = QApplication.activeModalWidget()
            seen["box"] = isinstance(box, QMessageBox)
            buttons = {b.text(): b for b in box.findChildren(QPushButton)}
            seen["texts"] = sorted(buttons)
            seen["text"] = box.text()
            buttons[which].click()
        for which, want in (("取消", "cancel"), ("不儲存", "discard"), ("儲存", "save")):
            QTimer.singleShot(50, lambda which=which: answer(which))
            self.assertEqual(w.ask_unsaved(doc), want)
            self.assertEqual((seen["box"], seen["texts"]), (True, ["不儲存", "儲存", "取消"]))
            self.assertIn("未命名 1", seen["text"])
        QTimer.singleShot(50, lambda: QTest.keyClick(QApplication.activeModalWidget(), Qt.Key_Escape))
        self.assertEqual(w.ask_unsaved(doc), "cancel")                       # Esc: nothing happens to the document
        w.ask_unsaved = lambda d: "discard"


class RecentTests(Base):
    def test_recent_files_latest_first_in_kiasedesigns_own_settings(self):
        w = self.window()
        doc = w.new_document()
        for name in ("one", "two", "three"):
            w.save_as(path=self.path(name))
        self.assertEqual(prefs.recent(), [self.path(n + ".kdesign") for n in ("three", "two", "one")])
        w.close_document(0)
        self.assertIsNotNone(w.open_file(self.path("one.kdesign")))            # opened again: first
        self.assertEqual(prefs.recent()[0], self.path("one.kdesign"))
        self.assertEqual(len(prefs.recent()), 3)
        own = QSettings(*prefs.OWN)
        self.assertEqual(own.value(prefs.RECENT)[0], self.path("one.kdesign"))
        self.assertIsNone(QSettings(*prefs.SETTINGS).value(prefs.RECENT))    # not in KiaseCut's
        self.assertNotEqual(own.fileName(), QSettings(*prefs.SETTINGS).fileName())
        self.assertEqual(prefs.last_dir(), self.dir.replace("\\", "/"))
        self.assertIsNotNone(doc)

    def test_the_settings_are_in_the_tests_own_home(self):
        home = os.path.abspath(os.environ["HOME"])
        for which in (prefs.OWN, prefs.SETTINGS):
            self.assertTrue(os.path.abspath(QSettings(*which).fileName()).startswith(home), QSettings(*which).fileName())

    def test_at_most_twenty_and_a_missing_file_is_not_shown(self):
        for i in range(25):
            prefs.add_recent(self.path(f"f{i}.kdesign"))
        self.assertEqual(len(prefs.recent()), prefs.RECENT_MAX)
        self.assertEqual(prefs.recent()[0], self.path("f24.kdesign"))
        w = self.window()
        self.assertEqual(w.home.files.count(), 0)                            # (none of them is there)
        w.new_document()
        w.save_as(path=self.path("real.kdesign"))
        w.show_home()
        self.assertEqual(w.home.paths(), [self.path("real.kdesign")])
        self.assertEqual(len(prefs.recent()), prefs.RECENT_MAX)              # (still remembered: a drive not plugged in)
        w.topbar._fill_recent()
        self.assertEqual([a.text() for a in w.topbar.recent.actions()], ["real.kdesign"])
        w.home.forget(self.path("real.kdesign"))                             # 從清單移除
        self.assertEqual(w.home.files.count(), 0)
        self.assertNotIn(self.path("real.kdesign"), prefs.recent())
        self.assertTrue(os.path.isfile(self.path("real.kdesign")))           # (the file itself is left alone)


if __name__ == "__main__":
    unittest.main()
