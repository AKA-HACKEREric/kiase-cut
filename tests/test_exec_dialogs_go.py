"""A dialog run by exec() is gone once its answer was taken. One that connects a lambda with itself in it holds itself - PySide has the
lambda, the lambda the dialog, and Python's collector does not see the circle - so whoever opened it has to delete it
(closedwindows.answer, or deleteLater()): the project manager, the settings and the still picture dialog left one behind each time they
were opened, and AI 去背 its pictures, 58 MB of them for a 4K frame."""
import ast
import glob
import os
import sys
import types
import unittest
import weakref

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_dialog_flows as flows  # noqa: E402  (first: it puts the tests' own home in place)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QDialog  # noqa: E402

from kiasecut import mapping, matting, raw  # noqa: E402
from kiasecut.ui import (androidfiles, designlink, exprdialog, lfodialog, mapdialog, matting_dialog, mouse_editor,  # noqa: E402
                         sounddialog)
from kiasedesign import prefs  # noqa: E402

ROOT = flows.ROOT
S = flows.S


class Gone(flows.Flow):
    def ran(self, name, opens, accept=False, times=2):
        """opens() runs one dialog of class name, `times` times over: none of them is left. What it gave."""
        out, met = [], []
        for _ in range(times):
            timer = QTimer(self.win, interval=20)

            def close():
                dlg = next((d for d in self.dialogs(QDialog) if d.isVisible() and type(d).__name__ == name), None)
                if dlg is not None:
                    timer.stop()
                    met.append(1)
                    dlg.accept() if accept else dlg.reject()
            timer.timeout.connect(close)
            timer.start()
            out.append(opens())
            timer.stop()
        flows.sweeps()
        self.assertEqual(len(met), times, "it was opened")
        self.assertEqual([type(d).__name__ for d in self.dialogs(QDialog) if type(d).__name__ == name], [])
        return out

    def test_small_questions(self):
        win = self.win
        self.project_with("s.wav", kind="audio", duration_us=2 * S)
        self.patch(designlink.kdesign, "artboards", lambda doc: [{"id": "a", "name": "A", "width": 10, "height": 10}])
        self.patch(designlink.kdesign, "picture", lambda *a: None)
        editor = mouse_editor.MouseEditor(self.dir, QSettings(self.dir + "/s.ini", QSettings.IniFormat))
        self.addCleanup(editor.deleteLater)
        level = win.proj["active_timeline"]
        for name, opens in {
                "ExprDialog": lambda: exprdialog.ask_expression(win, "t", "x", {"x": 1.0}),
                "LfoDialog": lambda: lfodialog.ask_lfo(win, "t"),
                "MapDialog": lambda: mapdialog.ask_mapping(win, "t", mapping.make(), "x"),
                "ArtboardPicker": lambda: designlink.pick_artboards(win, types.SimpleNamespace(path="/a.kdesign")),
                "FilePicker": lambda: androidfiles._pick(win, "c", self.dir, "", "open")[0],
                "CommandPicker": lambda: editor._pick_command(None),
                "SoundDialog": lambda: sounddialog.ask_sound(win, "t", win.proj, None, level, self.dir, 0)}.items():
            for accept in (False, True):
                with self.subTest(name, accept=accept):
                    got = self.ran(name, opens, accept)
                    if not accept:
                        self.assertFalse(any(got))
                    elif name not in ("CommandPicker", "FilePicker"):           # (nothing was picked in them)
                        self.assertTrue(all(got), got)

    def test_the_window_s_own(self):
        win = self.win
        cid = self.project_with("p.png", kind="image", width=64, height=64)["id"]
        Image.new("RGB", (64, 64)).save(f"{self.dir}/p.png")
        kid = win.apply_root("新增", flows.edit.add_compound)
        info = {"source": f"{self.dir}/p.png", "settings": {}}
        self.patch(raw, "available", lambda: True)
        self.patch(raw, "develop", lambda *a, **k: np.zeros((8, 8, 3), np.uint8))
        flows.edit.find(win.proj, cid)[1]["media"]["raw"] = info
        for name, opens in {
                "StillDialog": win.export_still,
                "CompoundSizeDialog": lambda: win.create_from_panel("compound"),
                "RawDialog": lambda: win.develop_raw(cid),
                "ProjectInfoDialog": win.show_project_info,
                "ExportDialog": win.export,
                "SettingsDialog": win.open_settings}.items():
            with self.subTest(name):
                self.ran(name, opens)
        with self.subTest("the size of a compound"):
            self.ran("CompoundSizeDialog", lambda: win.resize_compound(kid))
        with self.subTest("a batch of stills"):
            self.ran("StillDialog", lambda: win.export_stills([("a", win.proj["compounds"][kid], None)]))
        with self.subTest("KiaseDesign's settings"):
            self.ran("SettingsDialog", lambda: prefs.run_dialog(win))
        win.dirty = False
        with self.subTest("a new project"):
            self.ran("NewProjectDialog", win.new_project)
        with self.subTest("a place for a new one"):
            self.ran("NewProjectDialog", win.new_location_for_unsaved)
        with self.subTest("the project manager"):
            self.ran("ProjectManager", win.show_project_manager)

    def cutting(self, end):
        """AI 去背 opened on a picture, end(dialog) once it is cut. The dialog, and what its pictures were (weakly)."""
        Image.new("RGB", (64, 64), (90, 90, 90)).save(f"{self.dir}/p.png")
        self.project_with("p.png", kind="image", width=64, height=64)
        soft = np.zeros((64, 64), np.float32)
        soft[16:48, 16:48] = 1.0
        engine = types.SimpleNamespace(segment=lambda rgb: soft.copy(), embed=lambda rgb: np.ones(4), refine=lambda *a: soft * 0.5)
        self.patch(matting, "available", lambda: True)
        self.patch(matting, "has_model", lambda key: True)
        self.patch(matting, "engine", lambda: engine)
        self.patch(matting, "release", lambda: None)
        seen, timer = [], QTimer(self.win, interval=20)

        def look():
            dlg = next((d for d in self.dialogs(matting_dialog.MattingDialog) if d.isVisible()), None)
            if dlg is None or dlg.rgb is None or dlg.running():
                return
            timer.stop()
            dlg.edits.append((True, soft.copy()))
            dlg.embed = np.ones(4)
            seen.extend(weakref.ref(x) for x in (dlg.rgb, dlg.base, dlg.embed, dlg.edits[0][1]))
            seen.append(dlg)
            end(dlg)
        timer.timeout.connect(look)
        timer.start()
        self.win.do_ai_cut()
        timer.stop()
        flows.turn()
        self.assertTrue(seen, "it was opened")
        return seen.pop(), seen

    def test_the_pictures_of_a_cut_go_as_it_closes(self):
        """Even while something has the dialog yet."""
        for end in (lambda dlg: dlg.reject(), lambda dlg: dlg.apply()):
            dlg, pictures = self.cutting(end)
            flows.gc.collect()
            self.assertEqual([p() is None for p in pictures], [True] * 4)
            self.assertIsNone(dlg.view.image)
            del dlg
            flows.sweeps()
            self.assertEqual(self.dialogs(matting_dialog.MattingDialog), [])
        self.assertTrue([c for c in flows.project.all_clips(self.win.proj) if c.get("mask")], "what was cut is on the clip")


# run by exec() and not deleted by who runs it: {class: why it goes all the same}
BY_ITSELF = {
    "ExportDialog": "no lambda in it holds it (Gone.test_the_window_s_own)",
    "ProjectInfoDialog": "no lambda in it holds it (Gone.test_the_window_s_own)",
    "AutoSubDialog": "it may go on in the background, and deletes itself then (test_behind_dialogs.py)",
}


class SourceTests(unittest.TestCase):
    """Every function that runs one of the program's own dialogs by exec() deletes it."""

    @staticmethod
    def missing(trees):
        called = flows.SourceTests.called
        dialogs = flows.SourceTests.kinds(trees, flows.SourceTests.QT)
        out = set()
        for t in trees:
            for fn in (n for n in ast.walk(t) if isinstance(n, ast.FunctionDef)):
                calls = [ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)]
                for n in ast.walk(fn):
                    name = called(n.value) if isinstance(n, ast.Assign) else ""
                    if name in dialogs - flows.SourceTests.QT:
                        v = ast.unparse(n.targets[0])
                        if f"{v}.exec" in calls and f"{v}.deleteLater" not in calls:
                            out.add((name, fn.name))
        return out

    def test_every_one_is_deleted(self):
        trees = []
        for top in ("kiasecut", "kiasedesign", "kiaselive"):
            for path in glob.glob(os.path.join(ROOT, top, "**", "*.py"), recursive=True):
                if os.path.basename(path) not in flows.SourceTests.NOT:
                    with open(path, encoding="utf-8") as fh:
                        trees.append(ast.parse(fh.read()))
        self.assertEqual({(c, f) for c, f in self.missing(trees) if c not in BY_ITSELF}, set(),
                         "take its answer with closedwindows.answer(), or deleteLater() it once it is read")

    def test_the_check_sees_them(self):
        src = "class Ask(QDialog): pass\ndef f():\n  d = Ask()\n  "
        self.assertEqual(self.missing([ast.parse(src + "return d.x if d.exec() else None")]), {("Ask", "f")})
        self.assertEqual(self.missing([ast.parse(src + "d.exec()\n  d.deleteLater()")]), set())
        self.assertEqual(self.missing([ast.parse(src + "return closedwindows.answer(d, len)")]), set())


if __name__ == "__main__":
    unittest.main()
