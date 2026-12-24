"""Saving in KiaseDesign never loses work quietly: a damaged file is told and never stops the program (nor its start); a
save that fails for any reason is told and the window stays open; the pictures a cleaned cache lost are taken from the
file again (and told when they are nowhere); a read-only file is not replaced; a tab cannot be saved over another tab's
file; saving a file does not rename another tab's 名稱 nodes; the tabs with unsaved changes are autosaved and offered back
after a crash (autosave.py)."""
import json
import os
import random
import shutil
import stat
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QCloseEvent, QColor, QImage  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, library, project, recovery  # noqa: E402
from kiasedesign import autosave, document, kdesign, prefs, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def png(folder, name, colour):
    img = QImage(60, 40, QImage.Format_ARGB32)
    img.fill(QColor(colour))
    path = os.path.join(folder, name)
    img.save(path)
    return path


def with_picture(folder):
    """A document with a picture layer; (root, kid)."""
    root, kid = document.new((300, 200))
    edit.ROOTS.append(root)
    try:
        a = root["compounds"][kid]
        library.place_item(a, {"kind": "image", "name": "photo", "path": png(folder, "photo.png", "#20c0a0"),
                               "width": 60, "height": 40}, None, 0)
        edit.flatten_static(a, root["fps"])
    finally:
        edit.ROOTS.pop()
    return root, kid


def asset_names(path):
    with zipfile.ZipFile(path) as z:
        return sorted(n for n in z.namelist() if n.startswith("assets/"))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-save-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.dir, name).replace("\\", "/")

    def window(self, *doc):
        w = DesignWindow(*doc)
        w.resize(1200, 800)
        w.show()
        shots.settle(2)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        self.told = []
        w.warn = lambda text, detail="": self.told.append(text)
        return w


def flipped(path, member, seed):
    """The bytes of .kdesign path with a few of member's compressed bytes flipped, as a disk or a download might."""
    with zipfile.ZipFile(path) as z:
        info = z.getinfo(member)
    raw = bytearray(open(path, "rb").read())
    start = info.header_offset + 30 + len(info.filename)
    r = random.Random(seed)
    for _ in range(3):
        raw[start + r.randrange(info.compress_size)] ^= 0xFF
    return bytes(raw)


class FileTests(Base):
    def test_a_damaged_file_is_damaged_not_a_zip_error(self):
        good = self.path("good.kdesign")
        kdesign.write(good, document.new()[0], preview=False)
        bad = self.path("bad.kdesign")
        for seed in range(40):
            with open(bad, "wb") as fh:
                fh.write(flipped(good, (kdesign.MANIFEST, kdesign.DOCUMENT)[seed % 2], seed))
            try:
                kdesign.read(bad)
            except kdesign.Damaged:
                pass

    def test_a_damaged_file_left_in_the_tabs_does_not_stop_the_start(self):
        good = self.path("good.kdesign")
        kdesign.write(good, document.new()[0], preview=False)
        bad = self.path("bad.kdesign")
        seed = next(s for s in range(100) if self._zlib_error(flipped(good, kdesign.DOCUMENT, s)))
        with open(bad, "wb") as fh:
            fh.write(flipped(good, kdesign.DOCUMENT, seed))
        prefs.set_open_tabs([bad], 0)
        self.addCleanup(prefs.set_open_tabs, [], -1)
        w = self.window()
        w.restore_tabs()
        self.assertEqual(w.docs, [])
        self.assertEqual(len(self.told), 1)

    def _zlib_error(self, data):
        import io
        import zlib
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                z.read(kdesign.DOCUMENT)
        except zlib.error:
            return True
        except Exception:
            return False
        return False

    def test_pictures_the_cache_lost_are_taken_from_the_file_again(self):
        root, _kid = with_picture(self.dir)
        first = self.path("a.kdesign")
        kdesign.write(first, root)
        held = asset_names(first)
        self.assertEqual(len(held), 1)
        back, kept = kdesign.read(first)
        shutil.rmtree(kdesign.assets_dir(), ignore_errors=True)            # (a cleaner emptied the cache)
        missing = []
        kdesign.write(self.path("b.kdesign"), back, kept, missing=missing)
        self.assertEqual(missing, [])
        self.assertEqual(asset_names(self.path("b.kdesign")), held)

    def test_pictures_that_are_nowhere_are_told(self):
        root, _kid = with_picture(self.dir)
        kdesign.write(self.path("a.kdesign"), root)
        back, kept = kdesign.read(self.path("a.kdesign"))
        shutil.rmtree(kdesign.assets_dir(), ignore_errors=True)
        os.remove(self.path("a.kdesign"))                                  # (and the file it came from)
        missing = []
        kdesign.write(self.path("b.kdesign"), back, kept, missing=missing)
        self.assertEqual(len(missing), 1)

    def test_a_read_only_file_is_not_replaced(self):
        path = self.path("ro.kdesign")
        kdesign.write(path, document.new()[0], preview=False)
        before = open(path, "rb").read()
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IREAD | stat.S_IWRITE)
        if os.access(path, os.W_OK):
            self.skipTest("this user writes read-only files")
        with self.assertRaises(PermissionError):
            kdesign.write(path, document.new()[0], preview=False)
        self.assertEqual(open(path, "rb").read(), before)

    def test_a_link_is_left_a_link(self):
        real = self.path("real.kdesign")
        kdesign.write(real, document.new()[0], preview=False)
        link = self.path("link.kdesign")
        try:
            os.symlink(real, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        kdesign.write(link, document.new()[0], preview=False)
        self.assertTrue(os.path.islink(link))

    def test_a_picture_from_before_1980_is_saved(self):
        root, _kid = with_picture(self.dir)
        os.utime(self.path("photo.png"), (0, 0))                           # (1970: a zip has no such time)
        kdesign.write(self.path("old.kdesign"), root)
        self.assertEqual(len(asset_names(self.path("old.kdesign"))), 1)

    def test_writing_a_file_does_not_rename_the_name_nodes(self):
        project.shown_name = "前面的分頁"
        kdesign.write(self.path("other.kdesign"), document.new()[0], preview=False)
        self.assertEqual(project.shown_name, "前面的分頁")


class WindowTests(Base):
    def test_a_save_that_fails_is_told_and_the_window_stays(self):
        w = self.window(*document.demo())
        doc = w.doc
        w.session.apply("fill", lambda lvl: lvl.update(design_fill="#203040"))
        with mock.patch.object(kdesign, "write", side_effect=ValueError("broken")):
            self.assertFalse(w.save_as(path=self.path("x.kdesign")))
            self.assertEqual(len(self.told), 1)
            self.assertIn("broken", self.told[0])
            w.ask_unsaved = lambda d: "save"
            w.pick_save = lambda d, kind=None: self.path("y.kdesign")
            e = QCloseEvent()
            w.closeEvent(e)
            self.assertFalse(e.isAccepted())                               # (not saved: still open)
        self.assertTrue(doc.dirty(exact=True))

    def test_a_tab_cannot_be_saved_over_another_tab_s_file(self):
        w = self.window(*document.demo())
        self.assertTrue(w.save_as(path=self.path("one.kdesign")))
        Document = type(w.doc)
        w._show_new(Document(*document.demo(), untitled="二"))
        self.assertFalse(w.save_as(path=self.path("one.kdesign")))
        self.assertEqual(len(self.told), 1)

    def test_the_name_nodes_follow_the_tab_in_front(self):
        w = self.window(*document.demo())
        w.save_as(path=self.path("first.kdesign"))
        self.assertEqual(project.shown_name, "first")
        Document = type(w.doc)
        w._show_new(Document(*document.demo(), untitled="未命名 2"))
        self.assertEqual(project.shown_name, "未命名 2")
        w.switch(0)
        self.assertEqual(project.shown_name, "first")


class AutosaveTests(Base):
    def setUp(self):
        super().setUp()
        self.where = self.path("auto-save-design")

    def ended(self, w):
        """w's program ended without closing: its session file left behind, as by a program no longer running."""
        (_session, data), = recovery.sessions(self.where)
        pid = 4_000_000
        while recovery.alive(pid):
            pid += 1
        autosave.end(self.where)                                           # (this run's own session: gone)
        w.autosave_dir = None
        with open(os.path.join(self.where, f"session-{pid}.json"), "w", encoding="utf-8") as fh:
            json.dump(dict(data, pid=pid), fh)

    def test_unsaved_tabs_are_autosaved_and_offered_back(self):
        w = self.window(*document.demo())
        w.start_autosave(self.where)
        self.addCleanup(lambda: w.autosave_dir and autosave.end(w.autosave_dir))
        self.assertTrue(w.save_as(path=self.path("mine.kdesign")))
        w.autosave_now()
        self.assertEqual(autosave.files(self.where), [])                   # (nothing unsaved: nothing written)
        w.session.apply("fill", lambda lvl: lvl.update(design_fill="#203040"))
        w.autosave_now()
        (first,) = autosave.files(self.where)
        w.autosave_now()
        self.assertEqual(autosave.files(self.where), [first])              # (no change since: not written again)
        (_session, data), = recovery.sessions(self.where)
        self.assertEqual([(t["title"], t["path"]) for t in data["tabs"]], [("mine", self.path("mine.kdesign"))])
        self.ended(w)

        again = self.window()
        again.start_autosave(self.where)
        self.addCleanup(lambda: again.autosave_dir and autosave.end(again.autosave_dir))
        asked = []
        again.ask_recover = lambda tabs: asked.append([t["title"] for t in tabs]) or True
        self.assertTrue(again.offer_recovery())
        self.assertEqual(asked, [["mine"]])
        doc = again.doc
        self.assertEqual(doc.path, self.path("mine.kdesign"))
        self.assertTrue(doc.dirty(exact=True))                             # (its unsaved changes: unsaved still)
        self.assertIn("#203040", json.dumps(doc.session.root))
        self.assertFalse(again.offer_recovery())                           # (offered once)

    def test_a_saved_tab_is_not_offered_back_even_before_the_next_autosave(self):
        w = self.window(*document.demo())
        w.start_autosave(self.where)
        self.addCleanup(lambda: w.autosave_dir and autosave.end(w.autosave_dir))
        for name, colour in (("mine.kdesign", "#203040"), ("mine.free", "#405060")):
            with self.subTest(name):
                w.session.apply("fill", lambda lvl: lvl.update(design_fill=colour))
                w.autosave_now()
                (_session, data), = recovery.sessions(self.where)
                self.assertEqual(len(data["tabs"]), 1)
                w.ask_losses = lambda d, losses: "free"
                self.assertTrue(w.save_as(path=self.path(name)))
                (_session, data), = recovery.sessions(self.where)
                self.assertEqual(data["tabs"], [])
        self.ended(w)
        self.assertEqual(autosave.crashed(self.where), [])

    def test_a_session_file_that_cannot_be_written_does_not_fail_the_save(self):
        w = self.window(*document.demo())
        w.start_autosave(self.where)
        self.addCleanup(lambda: w.autosave_dir and autosave.end(w.autosave_dir))
        toasts = []
        w.toast = toasts.append
        for write, name, colour in ((w._write, "mine.kdesign", "#203040"), (w._write_free, "mine.free", "#405060")):
            with self.subTest(name):
                w.session.apply("fill", lambda lvl: lvl.update(design_fill=colour))
                w.ask_losses = lambda d, losses: "free"
                toasts.clear()
                with mock.patch.object(autosave, "note", side_effect=OSError("disk full")):
                    self.assertTrue(write(w.doc, self.path(name)))
                self.assertFalse(w.doc.dirty(exact=True))
                self.assertIn(self.path(name), prefs.recent())
                self.assertEqual(len(toasts), 1)
                self.assertIn("disk full", toasts[0])

    def test_saving_one_tab_keeps_the_other_unsaved_one_listed(self):
        w = self.window(*document.demo())
        w.start_autosave(self.where)
        self.addCleanup(lambda: w.autosave_dir and autosave.end(w.autosave_dir))
        w.session.apply("fill", lambda lvl: lvl.update(design_fill="#203040"))
        first = w.doc
        w.new_document()
        w.session.apply("fill", lambda lvl: lvl.update(design_fill="#405060"))
        other = w.doc
        self.assertIsNot(first, other)
        w.autosave_now()
        kept = other.autosaved[1]
        self.assertTrue(w.save_as(first, path=self.path("mine.kdesign")))
        (_session, data), = recovery.sessions(self.where)
        self.assertEqual([t["autosave"] for t in data["tabs"]], [kept])

    def test_an_autosave_older_than_its_file_is_opened_beside_it(self):
        w = self.window(*document.demo())
        w.start_autosave(self.where)
        self.addCleanup(lambda: w.autosave_dir and autosave.end(w.autosave_dir))
        path = self.path("mine.kdesign")
        self.assertTrue(w.save_as(path=path))
        w.session.apply("fill", lambda lvl: lvl.update(design_fill="#203040"))
        w.autosave_now()
        (old,) = autosave.files(self.where)
        at = os.path.getmtime(path)
        os.utime(old, (at - 60, at - 60))                                  # (the file was saved again after it)
        with open(path, "rb") as f:
            was = f.read()
        self.ended(w)

        again = self.window()
        again.start_autosave(self.where)
        self.addCleanup(lambda: again.autosave_dir and autosave.end(again.autosave_dir))
        again.ask_recover = lambda tabs: True
        self.assertTrue(again.offer_recovery())
        doc = again.doc
        self.assertIsNone(doc.path)
        self.assertEqual(doc.title, "mine（復原）")
        self.assertTrue(doc.dirty(exact=True))
        self.assertIn("#203040", json.dumps(doc.session.root))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), was)

    def test_a_file_opened_from_the_autosave_folder_is_an_unsaved_tab(self):
        # (saved where it lies it would be removed later as an old autosave)
        w = self.window(*document.demo())
        w.start_autosave(self.where)
        self.addCleanup(lambda: w.autosave_dir and autosave.end(w.autosave_dir))
        save = autosave.write(self.where, w.doc)
        recent = prefs.recent()
        doc = w.open_file(save)
        self.assertIs(w.doc, doc)
        self.assertIsNone(doc.path)
        self.assertEqual(doc.title, kdesign.name_of(save))
        self.assertTrue(doc.dirty(exact=True))
        self.assertEqual(prefs.recent(), recent)                           # (nor is the folder the one a save starts in)
        with open(save, "rb") as f:
            was = f.read()
        w.pick_save = lambda d, kind=None: self.path("kept.kdesign")
        self.assertTrue(w.save())
        self.assertEqual(doc.path, self.path("kept.kdesign"))
        with open(save, "rb") as f:
            self.assertEqual(f.read(), was)
        self.assertEqual(w.open_file(self.path("kept.kdesign")), doc)      # (a file of its own: as before)

    def test_so_is_one_opened_before_the_autosave_began(self):
        """A file named on the command line is opened first (__main__.start)."""
        w = self.window(*document.demo())
        save = autosave.write(self.where, w.doc)
        with mock.patch.object(autosave, "folder", lambda: self.where):
            self.assertIsNone(w.open_file(save).path)

    def test_the_file_a_listed_tab_is_of_is_never_pruned(self):
        os.makedirs(self.where)
        names = ["Mine 2020-01-01 00-00-00", "Old 2020-01-02 00-00-00"] + [f"Other 2026-01-0{i} 00-00-00" for i in range(1, 5)]
        for i, n in enumerate(names):
            path = os.path.join(self.where, n + kdesign.EXT)
            with open(path, "wb"):
                pass
            os.utime(path, (1_000_000_000 + i, 1_000_000_000 + i))
        mine = os.path.join(self.where, names[0] + kdesign.EXT).replace("\\", "/")     # (saved there by an older version)
        autosave.note(self.where, [{"title": "Mine", "path": mine, "free": False, "autosave": self.path("away.kdesign")}])
        autosave.prune(self.where, 2)
        self.assertEqual({os.path.basename(p) for p in autosave.files(self.where)},
                         {names[0] + kdesign.EXT, names[4] + kdesign.EXT, names[5] + kdesign.EXT})

    def test_closing_as_it_should_leaves_nothing_to_bring_back(self):
        w = self.window(*document.demo())
        w.start_autosave(self.where)
        w.session.apply("fill", lambda lvl: lvl.update(design_fill="#203040"))
        w.autosave_now()
        w.ask_unsaved = lambda d: "discard"
        w.close()
        self.assertIsNone(w.autosave_dir)
        self.assertEqual(recovery.sessions(self.where), [])


if __name__ == "__main__":
    unittest.main()
