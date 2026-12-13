"""Ctrl+V on the timeline: words copied elsewhere become a text clip, copied files are imported onto it, a picture is
saved as a PNG among the project's media; clips copied in the editor and typing in a field paste as before."""
import datetime
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QSettings, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from kiasecut import library, project, workspace  # noqa: E402
from kiasecut.ui import systempaste  # noqa: E402

APP = QApplication.instance() or QApplication([])
NAME = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_past-image\.png")


def wait(done=None, s=0.3, limit=20):
    end = time.monotonic() + (limit if done else s)
    while time.monotonic() < end and not (done and done()):
        APP.processEvents()
        time.sleep(0.01)


def picture():
    im = QImage(32, 18, QImage.Format_ARGB32)
    im.fill(QColor("#c04040"))
    return im


def put(text=None, urls=(), image=None):
    md = QMimeData()
    if text is not None:
        md.setText(text)
    if urls:
        md.setUrls([QUrl(u) if "://" in u else QUrl.fromLocalFile(u) for u in urls])
    if image is not None:
        md.setImageData(image)
    QGuiApplication.clipboard().setMimeData(md)


def tearDownModule():
    QGuiApplication.clipboard().clear()            # (PySide crashes on exit while it holds a QMimeData made here)


class Reading(unittest.TestCase):
    def read(self):
        return systempaste.read(QGuiApplication.clipboard().mimeData())

    def test_words(self):
        put("one\r\ntwo\n")
        self.assertEqual(self.read(), ("text", "one\ntwo"))
        put("  \n ")
        self.assertEqual(self.read(), (None, None))
        put("https://example.com/page", ["https://example.com/page"])
        self.assertEqual(self.read(), ("text", "https://example.com/page"))

    def test_files_before_their_names(self):
        here = os.path.abspath(__file__)
        put(here, [here])
        kind, paths = self.read()
        self.assertEqual((kind, [os.path.abspath(p) for p in paths]), ("files", [here]))

    def test_picture(self):
        put(image=picture())
        self.assertEqual(self.read()[0], "image")
        put("https://example.com/a.png", image=picture())     # (copied in a browser)
        self.assertEqual(self.read()[0], "image")
        put("a\tb", image=picture())                          # (cells of a table, with a picture of them)
        self.assertEqual(self.read(), ("text", "a    b"))

    def test_copied_clips(self):
        put("words")
        systempaste.mark_clips()
        self.assertEqual(self.read(), (None, None))

    def test_picture_name(self):
        with tempfile.TemporaryDirectory() as d:
            when = datetime.datetime(2026, 12, 4, 9, 5, 7)
            names = [os.path.basename(systempaste.save_image(picture(), d, when)) for _ in range(2)]
            self.assertEqual(names, ["2026-12-04_09-05-07_past-image.png", "2026-12-04_09-05-07_past-image (2).png"])


class WithWindow(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="paste-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        workspace.save(p, self.file, backup=False)
        self.win = MainWindow()
        self.addCleanup(self.win.player.shutdown)                      # (after close: with a project open it stops nothing)
        self.addCleanup(self.win.close)
        self.addCleanup(lambda: setattr(self.win, "dirty", False))      # (closing asks nothing)
        self.assertTrue(self.win.open_path(self.file))
        wait()
        put()

    def clips(self):
        return [c for t in self.win.proj["tracks"] for c in t["clips"]]


class Pasting(WithWindow):
    def test_words_become_a_text_clip(self):
        put("貼上的字\nsecond line")
        self.win.do_paste()
        (c,) = self.clips()
        self.assertEqual((c["type"], c["text"]["content"]), ("text", "貼上的字\nsecond line"))
        self.assertEqual(self.win.timeline.selected_id, c["id"])

    def test_copied_clips_paste_as_before_until_something_else_is_copied(self):
        put("first")
        self.win.do_paste()
        self.win.do_copy()
        self.win.do_paste()
        self.assertEqual([c["text"]["content"] for c in self.clips()], ["first", "first"])
        put("later")
        self.win.do_paste()
        self.assertIn("later", [c["text"]["content"] for c in self.clips()])

    def test_a_field_keeps_its_paste(self):
        field = QLineEdit()
        put("in the field")
        with mock.patch.object(self.win, "_typing_widget", return_value=field):
            self.win.do_paste()
        self.assertEqual((field.text(), self.clips()), ("in the field", []))

    def test_copied_files(self):
        paths = []
        for name in ("a.png", "b.png"):
            paths.append(self.tmp + "/" + name)
            self.assertTrue(picture().save(paths[-1]))
        put(urls=paths)
        self.win.do_paste()
        wait(lambda: len(self.clips()) == 2)
        got = sorted(self.clips(), key=lambda c: c["start_us"])
        self.assertEqual([c["media"]["path"] for c in got], paths)       # one after another, in order
        self.assertEqual(got[1]["start_us"], got[0]["start_us"] + got[0]["duration_us"])

    def test_picture_goes_into_media(self):
        put(image=picture())
        self.win.do_paste()
        wait(lambda: self.clips())
        (c,) = self.clips()
        path = c["media"]["path"]
        self.assertEqual(os.path.dirname(path), workspace.media_dir(self.tmp + "/one"))
        self.assertRegex(os.path.basename(path), NAME)
        self.assertFalse(QImage(path).isNull())
        self.assertEqual([it["path"] for it in library.lib(self.win.proj)["items"]], [path])

    def test_picture_of_a_project_without_a_folder(self):
        self.assertTrue(self.win.close_project())
        self.assertTrue(self.win.set_project(project.new(640, 360, 30)))
        self.win.path = None
        put(image=picture())
        with mock.patch.object(systempaste, "unsaved_dir", return_value=self.tmp + "/kept"):
            self.win.do_paste()
        wait(lambda: self.clips())
        self.assertEqual(os.path.dirname(self.clips()[0]["media"]["path"]), self.tmp + "/kept")


SVG = '<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20" fill="#f00"/></svg>'


class DetectingSvg(unittest.TestCase):
    def test_documents(self):
        for text in (SVG, "\ufeff  " + SVG, SVG.replace("\n", "\n<!-- made by x -->\n"), SVG.split("\n")[1],
                     '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://x/y.dtd">' + SVG.split("\n")[1]):
            self.assertTrue(systempaste.svg_in(text), text)
        self.assertTrue(systempaste.svg_in(SVG.encode("utf-16")))

    def test_not_documents(self):
        for text in ("", "words", "use the <svg> tag for it", "<svg>unfinished", "<svgx/>", "<html><svg/></html>",
                     SVG + " and then some words", "<svg width='1'><</svg>"):
            self.assertIsNone(systempaste.svg_in(text), text)

    def test_mime_and_words(self):
        md = QMimeData()
        md.setData(systempaste.SVG_MIME, SVG.encode())
        self.assertEqual(systempaste.svg_of(md), SVG)
        md = QMimeData()
        md.setText(SVG)
        self.assertEqual(systempaste.svg_of(md), SVG)
        md.setData(systempaste.CLIPS_MIME, b"1")
        self.assertIsNone(systempaste.svg_of(md))
        md = QMimeData()
        md.setText("plain")
        self.assertIsNone(systempaste.svg_of(md))


class PastingSvg(WithWindow):
    def setUp(self):
        from kiasecut.ui import ask
        super().setUp()
        self.ask = ask
        ask.remember("paste_svg", "")
        QSettings(*ask.SETTINGS).remove("hints/paste_svg")
        self.addCleanup(ask.remember, "paste_svg", "")
        self.addCleanup(QSettings(*ask.SETTINGS).remove, "hints/paste_svg")
        self.shown = []
        self.win.statusBar().showMessage = lambda t, ms=0: self.shown.append(t)

    def kinds(self):
        return [c["type"] for c in self.clips()]

    def paste(self, choice, again=False, linked=False):
        with mock.patch.object(self.win, "ask_paste_svg", return_value=(choice, again)) as m:
            self.win.do_paste(linked=linked)
        wait(lambda: self.clips() or choice in (None, "text"))
        return m

    def test_asks_and_pastes_the_picture(self):
        put(SVG)
        self.assertEqual(self.paste("vector").call_count, 1)
        (c,) = self.clips()
        self.assertEqual(c["type"], "image")
        self.assertTrue(c["media"]["path"].endswith(".svg"))
        self.assertEqual(os.path.dirname(c["media"]["path"]), workspace.media_dir(self.tmp + "/one"))
        self.assertEqual(self.ask.remembered("paste_svg"), "")              # nothing remembered unticked

    def test_asks_and_pastes_the_words(self):
        put(SVG)
        self.paste("text")
        (c,) = self.clips()
        self.assertEqual((c["type"], c["text"]["content"]), ("text", SVG.strip()))

    def test_closing_the_question_pastes_nothing(self):
        put(SVG)
        self.paste(None)
        self.assertEqual(self.clips(), [])

    def test_default_picture_and_the_other_key_for_words(self):
        put(SVG)
        self.paste("vector", again=True)
        self.assertEqual(self.ask.remembered("paste_svg"), "yes")
        m = self.paste("vector")                                              # silent now
        self.assertEqual(m.call_count, 0)
        self.assertEqual(self.kinds(), ["image", "image"][:len(self.clips())])
        self.assertTrue(any("Ctrl+Shift+V" in t for t in self.shown))
        n = len(self.clips())
        self.paste("vector", linked=True)
        self.assertEqual(self.kinds().count("text"), 1)
        self.assertEqual(len(self.clips()), n + 1)

    def test_default_words_and_the_other_key_for_the_picture(self):
        put(SVG)
        self.paste("text", again=True)
        self.assertEqual(self.ask.remembered("paste_svg"), "no")
        self.win.do_paste()
        self.assertEqual(self.kinds(), ["text", "text"])
        self.win.do_paste(linked=True)
        wait(lambda: len(self.clips()) == 3)
        self.assertEqual(self.kinds().count("image"), 1)

    def test_menu_commands_ask_nothing(self):
        put(SVG)
        with mock.patch.object(self.win, "ask_paste_svg") as m:
            self.win.paste_svg_as(False)
            self.win.paste_svg_as(True)
        wait(lambda: len(self.clips()) == 2)
        self.assertEqual((m.call_count, sorted(self.kinds())), (0, ["image", "text"]))
        put("no svg here")
        self.win.paste_svg_as(True)
        self.assertEqual(self.shown[-1], "剪貼簿裡沒有 SVG 向量圖")

    def test_the_picture_alone_on_the_clipboard(self):
        md = QMimeData()
        md.setData(systempaste.SVG_MIME, SVG.encode())
        QGuiApplication.clipboard().setMimeData(md)
        m = self.paste("vector")
        self.assertEqual((m.call_count, self.kinds()), (0, ["image"]))

    def test_ordinary_words_and_clips_are_untouched(self):
        put("a sentence with <svg> in it")
        m = self.paste("vector")
        self.assertEqual((m.call_count, self.kinds()), (0, ["text"]))
        self.win.do_copy()
        self.win.do_paste(linked=True)
        self.assertEqual(self.kinds(), ["text", "text"])

    def test_a_field_keeps_its_paste_of_an_svg(self):
        field = QLineEdit()
        put(SVG)
        with mock.patch.object(self.win, "_typing_widget", return_value=field), \
                mock.patch.object(self.win, "ask_paste_svg") as m:
            self.win.do_paste()
        self.assertEqual((m.call_count, self.clips()), (0, []))

    def test_registry(self):
        from kiasecut import shortcuts
        from kiasecut.ui import ask
        self.assertTrue(shortcuts.id_of("貼上向量") and shortcuts.id_of("貼上為文字"))
        self.assertIn("paste_svg", ask.QUESTIONS)


if __name__ == "__main__":
    unittest.main()
