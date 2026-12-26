"""What goes on after its dialog was closed: an export's end, a download and what follows it (在背景下載), the shaders being compiled,
the stand-in fonts, a random move. In each the dialog is closed, closedwindows.py's sweep comes - as it does every 20 s - and what is
left to do is done all the same. (The films' and stills' exports: test_export_dialog_gone.py.)"""
import ast
import gc
import glob
import importlib
import os
import shutil
import sys
import tempfile
import threading
import unittest
import wave
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
import tests  # noqa: E402,F401
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QProgressDialog  # noqa: E402

from kiasecut import assets, autosub, edit, fonts, library, matting, nodegraph, project, raw, upright  # noqa: E402
from kiasecut.ui import (ask, autosub_dialog, closedwindows, downloads, matting_dialog, project_manager, randomdialog, raw_dialog,  # noqa: E402
                         settings_dialog, uprights, window_library)
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def turn(ms=30):
    """The event loop runs a while (a real one: what is deleted later is deleted)."""
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def sweeps(n=3):
    """20 s and more go by, n times."""
    for _ in range(n):
        gc.collect()
        closedwindows.sweep()
        turn()


class Flow(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.cache_dir = lambda: os.path.join(self.dir, "cache")
        win.show()

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def dialogs(self, cls):
        return [d for d in APP.topLevelWidgets() if isinstance(d, cls) and shiboken6.isValid(d)]

    def project_with(self, name, **info):
        p = project.new(320, 180, 10)
        c = library.place_item(p, {"name": name, "path": f"{self.dir}/{name}", "folder": None, "turn": 0, **info}, None, 0)
        project.refresh_duration(p)
        self.win.set_project(p)
        self.win.timeline.selected_id, self.win.timeline.selected_ids = c["id"], {c["id"]}
        turn()
        return next(k for k in project.all_clips(self.win.proj) if k["id"] == c["id"])


class BehindTests(Flow):
    """在背景下載: the dialog is hidden, its exec() returns, and the download still has somebody waiting for it."""

    def downloading(self):
        m = downloads.manager()
        self.patch(ask, "notice", lambda *a: None)
        self.patch(m, "start", lambda key: None)
        return m

    def to_background(self, cls, press):
        def run():
            dlg = next((d for d in self.dialogs(cls) if d.isVisible()), None)
            self.assertIsInstance(dlg, cls)
            press(dlg)
            self.assertTrue(dlg.waiting, "it waits for a download")
            dlg.to_background()
        QTimer.singleShot(50, run)

    def test_automatic_subtitles(self):
        with wave.open(f"{self.dir}/talk.wav", "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\0\0" * 16000)
        self.project_with("talk.wav", kind="audio", duration_us=2 * S)
        m = self.downloading()

        class Worker(QObject):
            step, done, failed = Signal(str), Signal(list), Signal(str)

            def __init__(self, *a):
                super().__init__()

            def start(self):
                QTimer.singleShot(20, lambda: self.done.emit([(0, S, "words")]))

            def isRunning(self):
                return False

            def wait(self, *_ms):
                return True
        self.patch(autosub_dialog, "Worker", Worker)
        self.patch(autosub, "program", lambda: "whisper-cli")
        self.patch(autosub, "has_model", lambda name: False)
        self.to_background(autosub_dialog.AutoSubDialog, lambda dlg: dlg.start())
        self.win.do_auto_subtitles()
        sweeps()
        for key in [downloads.model_key(n) for n in [*autosub.MODELS, "vad"]]:
            m.finished.emit(key, downloads.DONE)
        turn(200)
        words = [c["text"]["content"] for c in project.all_clips(self.win.proj) if c["type"] == "text"]
        self.assertEqual(words, ["words"], "the words the download was for are on the timeline")
        sweeps()
        self.assertEqual([d for d in self.win.findChildren(QDialog) if isinstance(d, autosub_dialog.AutoSubDialog)], [], "and the dialog is gone")

    def test_cutting_out(self):
        Image.new("RGB", (64, 64), (90, 90, 90)).save(f"{self.dir}/p.png")
        self.project_with("p.png", kind="image", width=64, height=64)
        m = self.downloading()
        self.patch(matting, "available", lambda: True)
        self.patch(matting, "has_model", lambda key: False)
        self.to_background(matting_dialog.MattingDialog, lambda dlg: dlg.waiting or dlg.begin())
        self.win.do_ai_cut()
        self.assertEqual([type(w) for w in closedwindows._kept.values()], [matting_dialog.MattingDialog],
                         "it is kept by name, not by a lambda of its own that happens to hold it")
        sweeps()
        m.finished.emit(downloads.matting_key(matting.CUT[0]), downloads.DONE)
        for key in matting.CUT[1:]:
            m.finished.emit(downloads.matting_key(key), downloads.DONE)
        turn()
        self.assertIn("AI 去背的模型下載好了", self.win.statusBar().currentMessage())
        self.assertEqual((self.dialogs(matting_dialog.MattingDialog), closedwindows._kept), ([], {}), "and the dialog is gone")


class OpenTests(Flow):
    """Dialogs that are open beside the program, or closed with something of theirs still to come."""

    def shape(self, **more):
        a = assets.normalize({"family": "rect", "w": 60, "h": 40, "color": "#22cc44"})
        c = dict(library.clip_from(assets.item(a, ""), 0), asset=a, id=edit.new_clip_id(), duration_us=2 * S, **more)
        p = project.new(320, 180, 10)
        edit.add_track(p, "video")["clips"].append(c)
        project.refresh_duration(p)
        self.win.set_project(p)
        self.win.timeline.select(self.clip(c["id"]))
        turn()
        return c["id"]

    def clip(self, cid):
        return next(c for c in project.all_clips(self.win.proj) if c["id"] == cid)

    def modal(self, cls, act):
        """act(dialog), which closes it, while a dialog run by exec() is open. (Again while it is still there: one that is shown before
        it is run opens once more.)"""
        met = []
        timer = QTimer(self.win, interval=50)

        def run():
            dlg = next((d for d in self.dialogs(cls) if d.isVisible()), None)
            if dlg is not None:
                timer.stop()
                met.append(1)
                sweeps()
                act(dlg)
                timer.start()
        timer.timeout.connect(run)
        timer.start()
        self.addCleanup(timer.stop)
        return met

    def test_the_shaders_progress(self):
        """Hidden while another question is asked, then shown again, told how far it is and closed."""
        self.shape()
        self.patch(nodegraph, "programs_needed", lambda proj: {"k1": "one", "k2": "two"})
        self.win.show_compile_progress(self.win.proj)
        dlg = self.win.compile_dialog
        self.assertIsNotNone(dlg)
        dlg.hide()
        del dlg
        sweeps()
        self.win.compile_dialog.show()
        self.win.on_shader_compile("one", True)
        self.assertEqual(self.win.compile_dialog.value(), 1)
        self.win.close_compile_progress()
        sweeps()
        self.win.on_shader_compile("two", True)
        turn(600)                                          # (compile_idle's own turn comes after it is gone)
        self.assertEqual(self.bars(), [])

    def test_a_raw_photo_developed_again(self):
        with open(f"{self.dir}/a.dng", "wb") as fh:
            fh.write(b"no picture")
        cid = self.shape()
        c = self.clip(cid)
        c.pop("asset")
        c["media"] = {"path": f"{self.dir}/old.png", "width": 10, "height": 10, "raw": {"source": f"{self.dir}/a.dng", "settings": {}}}
        new = {"path": f"{self.dir}/new.png", "width": 20, "height": 10, "raw": {"source": f"{self.dir}/a.dng", "settings": {}}}
        go = threading.Event()
        self.addCleanup(go.set)
        self.patch(raw, "available", lambda: True)
        self.patch(raw, "media_of", lambda *a: go.wait(20) and new)
        met = self.modal(raw_dialog.RawDialog, lambda dlg: dlg.accept())
        self.win.develop_raw(cid)
        self.assertTrue(met)
        sweeps()
        go.set()
        turn(300)
        self.assertEqual(self.clip(cid)["media"]["path"], new["path"])

    def test_the_settings(self):
        met = self.modal(settings_dialog.SettingsDialog, lambda dlg: (dlg.applied.emit(dlg.values()), dlg.reject()))
        told = []
        self.patch(self.win, "apply_settings", lambda v, offer_restart: told.append(v))
        self.win.open_settings(page="shortcuts")
        sweeps()
        self.assertEqual((len(met), len(told)), (1, 1))

    def test_a_random_move(self):
        cid = self.shape()
        before = dict(self.clip(cid)["transform"])
        self.win.preview.randomize()
        sweeps()                                           # (open beside the program: nothing but Qt has it)
        dlg, = self.dialogs(randomdialog.RandomDialog)
        dlg.spins["move_x"].setValue(50.0)
        dlg.accept()
        del dlg
        sweeps()
        self.assertNotEqual(self.clip(cid)["transform"], before)
        self.assertEqual(self.dialogs(randomdialog.RandomDialog), [])

    def test_the_stand_in_fonts(self):
        cid = self.shape()
        self.win.proj["font_map"] = {}
        self.patch(fonts, "missing", lambda proj, mapping: ["/gone/A.ttf"])
        self.win.fonts = self.win.fonts or [{"path": "/here/B.ttf", "family": "B", "style": "", "index": 0}]
        told = []
        self.patch(self.win, "apply_font_map", told.append)
        for _ in range(2):                                 # (closed, and opened again)
            self.win.check_fonts()
            self.assertIsNotNone(self.win.font_dlg)
            sweeps()
            self.win.font_dlg.applied.emit({"/gone/A.ttf": None})
            self.win.font_dlg.close()
            sweeps()
            self.assertIsNone(self.win.font_dlg)
        self.assertEqual(len(told), 2)
        self.assertTrue(self.clip(cid))

    def test_the_beat_editor(self):
        with wave.open(f"{self.dir}/s.wav", "wb") as w:
            w.setparams((1, 2, 8000, 16000, "NONE", ""))
            w.writeframes(b"\0\0" * 16000)
        c = self.project_with("s.wav", kind="audio", duration_us=2 * S)
        for bpm in (90.0, 120.0):
            self.win.open_beat_editor(c["id"])
            sweeps()
            self.win.beat_editor.beatEdited.emit(c["id"], {"bpm": bpm})
            self.assertEqual(self.clip(c["id"])["beat"]["bpm"], bpm)
            self.win.beat_editor.close()
            sweeps()
            self.assertIsNone(self.win.beat_editor)

    def test_the_clips_not_put_upright(self):
        """沒轉正的片段: its list and its buttons still work after a while open beside the program, and it opens again once closed."""
        exif = Image.Exif()
        exif[0x0112] = 6
        Image.new("RGB", (64, 32), (90, 90, 90)).save(f"{self.dir}/p.jpg", exif=exif)
        cid = self.project_with("p.jpg", kind="image", width=64, height=32)["id"]
        self.win.apply("x", lambda level: edit.find(level, cid)[1]["media"].update(turn=90, as_stored=True))      # (an edit: undo knows of it)
        control = self.win.uprights
        control.show_kept()
        sweeps()
        self.assertEqual(control.dialog.list.topLevelItemCount(), 1)
        control.dialog.every.click()
        self.assertEqual((control.dialog.list.topLevelItemCount(), upright.kept(self.win.proj)), (0, []))
        control.dialog.close()
        sweeps()
        self.assertIsNone(control.dialog)
        self.assertEqual(self.dialogs(uprights.KeptDialog), [])
        self.win.do_undo()                                 # (it tells the dialog, when there is one)
        control.show_kept()
        self.assertEqual(control.dialog.list.topLevelItemCount(), 1)
        control.dialog.close()

    def bars(self):
        """This window's progress windows (those of the tests before may still be there: run_task holds what it was given)."""
        return [d for d in self.dialogs(QProgressDialog) if d.parent() is self.win]

    def swept_over(self, go):
        """The work behind the one progress window there is ends (go), after the sweep came by."""
        bar, = self.bars()
        sweeps()
        self.assertTrue(shiboken6.isValid(bar))
        go.set()
        turn(400)
        self.assertFalse(bar.isVisible())

    def test_media_copied_into_the_project(self):
        cid = self.project_with("p.png", kind="image", width=64, height=64)["id"]
        self.win.root = self.dir
        old, new = f"{self.dir}/p.png", f"{self.dir}/Media/p.png"
        go = threading.Event()
        self.addCleanup(go.set)
        self.patch(library, "collect", lambda plan, progress: (progress(0.5), go.wait(20), dict(plan))[-1])
        self.win.copy_into_media({old: new}, "已整理素材")
        turn(100)
        self.assertEqual([(d.isVisible(), d.value()) for d in self.bars()], [(True, 500)])
        self.swept_over(go)
        self.assertEqual(self.clip(cid)["media"]["path"], new)

    def test_the_library_moved(self):
        os.makedirs(f"{self.dir}/old")
        self.win.apply_library_root(f"{self.dir}/old")
        go = threading.Event()
        self.addCleanup(go.set)
        self.patch(window_library.shutil, "copytree", lambda *a, **k: go.wait(20))
        self.win.change_library_root(f"{self.dir}/new", True)
        self.swept_over(go)
        self.assertEqual(self.win.ulib.root, f"{self.dir}/new")

    def test_the_project_manager(self):
        self.shape()
        self.win.dirty = False
        met = self.modal(project_manager.ProjectManager, lambda dlg: (self.assertIs(self.win._manager, dlg), dlg.reject()))
        self.win.show_project_manager()
        sweeps()
        self.assertTrue(met)
        self.assertIsNone(self.win._manager)


# where a dialog is opened that something outlives, or that stays open beside the program: {function or class: the test of it}
TESTED = {
    "ExportWindow.export": "test_export_dialog_gone.ExportDialogGoneTests.test_a_long_export_that_is_swept_over",
    "ExportWindow.export_still": "test_export_dialog_gone.ExportDialogGoneTests.test_stills",
    "ExportWindow.export_stills": "test_export_dialog_gone.ExportDialogGoneTests.test_a_batch_of_stills",
    "AutoSubDialog": "BehindTests.test_automatic_subtitles",
    "MattingDialog": "BehindTests.test_cutting_out",
    "MainWindow.show_compile_progress": "OpenTests.test_the_shaders_progress",
    "MainWindow.develop_raw": "OpenTests.test_a_raw_photo_developed_again",
    "MainWindow.open_settings": "OpenTests.test_the_settings",
    "Preview.randomize": "OpenTests.test_a_random_move",
    "TextWindow.check_fonts": "OpenTests.test_the_stand_in_fonts",
    "SoundWindow.open_beat_editor": "OpenTests.test_the_beat_editor",
    "UprightControl.show_kept": "OpenTests.test_the_clips_not_put_upright",
    "ProjectWindow._project_manager_loop": "OpenTests.test_the_project_manager",
    "StabilizeDialog": "test_behind_dialogs.Steady.test_it_is_put_on_the_clip",
    "MediaWindow.copy_into_media": "OpenTests.test_media_copied_into_the_project",
    "LibraryWindow.change_library_root": "OpenTests.test_the_library_moved",
}


class SourceTests(unittest.TestCase):
    """Every such place in the program has a test above: one that is new fails here until it has."""
    QT = {"QDialog", "QMessageBox", "QProgressDialog", "QInputDialog", "QFileDialog", "QColorDialog", "QFontDialog"}
    OPENS, GOES_ON = ("exec", "show", "open", "setValue"), ("run_task", "QThread", "Thread", "singleShot")
    NOT = ("wikishots.py",)                                # (makes the wiki's pictures: a program of its own)

    @staticmethod
    def called(n):
        return getattr(n.func, "attr", getattr(n.func, "id", "")) if isinstance(n, ast.Call) else ""

    @staticmethod
    def kinds(trees, of):
        """The names in `of`, and those of the classes made from them."""
        classes = [n for t in trees for n in ast.walk(t) if isinstance(n, ast.ClassDef)]
        out, more = set(of), True
        while more:
            new = {c.name for c in classes if any(getattr(b, "id", getattr(b, "attr", "")) in out for b in c.bases)} - out
            out, more = out | new, bool(new)
        return out

    @classmethod
    def places(cls, trees):
        dialogs, progress = cls.kinds(trees, cls.QT), cls.kinds(trees, {"QProgressDialog"})
        classes = [n for t in trees for n in ast.walk(t) if isinstance(n, ast.ClassDef)]
        found = set()
        for c in classes:
            for fn in (f for f in c.body if isinstance(f, ast.FunctionDef)):
                nodes, inner, todo = [], [], list(fn.body)
                while todo:
                    n = todo.pop()
                    nodes.append(n)
                    if isinstance(n, (ast.FunctionDef, ast.Lambda)):
                        inner.append(n)
                    else:
                        todo += ast.iter_child_nodes(n)
                if c.name in dialogs and any(cls.called(n) and ast.unparse(n) in ("self.hide()", "closedwindows.keep(self)") for n in nodes):
                    found.add(c.name)                      # (it hides, or is kept, and goes on)
                made_of = lambda kinds: {ast.unparse(x) for n in nodes if isinstance(n, ast.Assign) and cls.called(n.value) in kinds for x in n.targets}
                made, bars = made_of(dialogs), made_of(progress)
                how = {(ast.unparse(n.func.value), n.func.attr) for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                       and n.func.attr in cls.OPENS}
                how |= {(ast.unparse(n.args[0]), "exec") for n in nodes if cls.called(n) and ast.unparse(n.func) == "closedwindows.answer"}
                opened = {v for v, h in how if h != "setValue" or v in bars} & made      # (a progress window is shown by its first value)
                if bars and any(cls.called(n) in cls.GOES_ON for n in nodes):             # (or by itself, after a while)
                    found.add(f"{c.name}.{fn.name}")
                if opened and (any(cls.called(n) in cls.GOES_ON for n in nodes) or any((v, h) in how for v in opened for h in ("show", "open"))
                               or any(ast.unparse(x) in opened for f in inner for x in ast.walk(f) if isinstance(x, (ast.Name, ast.Attribute)))):
                    found.add(f"{c.name}.{fn.name}")
        return found

    def test_every_place_has_a_test(self):
        trees = []
        for top in ("kiasecut", "kiasedesign", "kiaselive"):
            for path in glob.glob(os.path.join(ROOT, top, "**", "*.py"), recursive=True):
                if os.path.basename(path) not in self.NOT:
                    with open(path, encoding="utf-8") as fh:
                        trees.append(ast.parse(fh.read()))
        self.assertEqual(self.places(trees), set(TESTED), "a dialog something outlives: write a test of it here, with sweeps(), and name it in TESTED")

    def test_the_tests_named_are_there(self):
        for name in TESTED.values():
            *module, case, test = name.split(".")
            self.assertTrue(hasattr(getattr(importlib.import_module(module[0]) if module else sys.modules[__name__], case), test), name)

    def test_the_check_sees_them(self):
        src = "class W:\n def f(self):\n  d = Ask(self)\n  {}\nclass Ask(QDialog):\n def g(self):\n  {}\n"
        see = lambda a, b="pass": self.places([ast.parse(src.format(a, b))])
        self.assertEqual(see("d.exec()"), set())
        self.assertEqual(see("d.exec(); self.run_task(work)"), {"W.f"})
        self.assertEqual(see("d.exec(); x.connect(lambda: d.a)"), {"W.f"})
        self.assertEqual(see("d.open()"), {"W.f"})
        self.assertEqual(see("closedwindows.answer(d, Ask.x); self.run_task(work)"), {"W.f"})
        self.assertEqual(see("d.exec()", "self.hide()"), {"Ask"})
        self.assertEqual(see("d.exec()", "closedwindows.keep(self)"), {"Ask"})
        bar = lambda body: self.places([ast.parse(f"class W:\n def f(self):\n  p = QProgressDialog(self)\n  {body}")])
        self.assertEqual(bar("p.setValue(0); job.moved.connect(lambda n: p.setValue(n)); job.start()"), {"W.f"})
        self.assertEqual(bar("self.run_task(work, done, failed)"), {"W.f"})
        self.assertEqual(bar("p.setValue(0); p.close()"), set())


if __name__ == "__main__":
    unittest.main()
