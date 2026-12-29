"""The seven settings added on 2026-12-11 (habits.py CHOICES / NUMBERS): the length of a new picture / text, what opens
at start, 跟隨's start, the px a step of a number drag, the undo steps kept, where the playhead goes after adding a clip,
and how time codes read. Each one's default is the behaviour from before."""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests  # noqa: E402,F401  (a home of its own when run as a plain file: the user's Library is not asked about)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")
os.environ.setdefault("KIASECUT_PREVIEW_GL", "0")
os.environ.setdefault("KIASECUT_NODE_GL", "0")

from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, lengths, library, project, workspace  # noqa: E402
from kiasecut.ui import habits  # noqa: E402
from test_edit import S, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])


def wait(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class Settings:
    def __init__(self, **values):
        self.values = dict(values)

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def keep_state(test):
    test.addCleanup(habits.apply)
    test.addCleanup(habits.state.update, dict(habits.state))


class Defaults(unittest.TestCase):
    def setUp(self):
        keep_state(self)

    def test_defaults_are_the_old_behaviour(self):
        habits.load(Settings())
        self.assertEqual({k: habits.state[k] for k in ("start", "follow", "after_add", "time_format")},
                         {"start": "manager", "follow": False, "after_add": "stay", "time_format": "mmss"})
        self.assertEqual({k: habits.state[k] for k in habits.NUMBERS},
                         {"still_s": 5.0, "text_s": 3.0, "drag_px": 2, "undo_limit": 200, "trail_s": 3.0})
        self.assertEqual((lengths.still_us(), lengths.text_us()), (library.IMAGE_DEFAULT_US, 3 * S))

    def test_numbers_save_load_and_clamp(self):
        s = Settings()
        habits.state.update(still_s=2.5, text_s=8.0, drag_px=6, undo_limit=50, trail_s=1.5)
        habits.save(s)
        habits.load(Settings())
        habits.load(s)
        self.assertEqual({k: habits.state[k] for k in habits.NUMBERS},
                         {"still_s": 2.5, "text_s": 8.0, "drag_px": 6, "undo_limit": 50, "trail_s": 1.5})
        habits.load(Settings(habit_still_s="abc", habit_drag_px="0", habit_undo_limit="99999"))
        self.assertEqual((habits.state["still_s"], habits.state["drag_px"], habits.state["undo_limit"]), (5.0, 1, 9999))
        self.assertIsInstance(habits.state["drag_px"], int)
        habits.load(Settings(habit_still_s="2.5"))          # (an ini file gives text back)
        self.assertEqual(habits.state["still_s"], 2.5)


class StillLengths(unittest.TestCase):
    def setUp(self):
        keep_state(self)

    def test_picture_and_text_lengths(self):
        it = {"kind": "image", "name": "p", "path": "p.png", "width": 10, "height": 10}
        self.assertEqual(library.clip_from(it, 0)["duration_us"], 5 * S)
        p = proj()
        self.assertEqual(edit.add_text(p, 0)["duration_us"], 3 * S)
        habits.state.update(still_s=2.0, text_s=7.5)
        habits.apply()
        self.assertEqual(library.clip_from(it, 0)["duration_us"], 2 * S)
        self.assertEqual(edit.add_text(p, 20 * S)["duration_us"], 7.5 * S)
        self.assertEqual(edit.add_text(p, 40 * S, duration_us=S)["duration_us"], S)      # (a length given is kept)
        video = dict(it, kind="video", duration_us=9 * S)
        self.assertEqual(library.clip_from(video, 0)["duration_us"], 9 * S)               # (a video keeps its own)

    def test_static_compound(self):
        habits.state.update(still_s=1.5)
        habits.apply()
        p = proj()
        clip = edit.new_compound(p, p, 30 * S, static=True)
        self.assertEqual(clip["duration_us"], 1.5 * S)


class Window(unittest.TestCase):
    """A window with a project of three 1 s pictures on one track."""
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        keep_state(self)
        self.tmp = library.norm(tempfile.mkdtemp(prefix="more-settings-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        params = assets.make(assets.get("solid.2"), "#808080", "#000000", 640, 360)
        path = assets.store(workspace.media_dir(self.tmp + "/one"), params)
        for at in (0, S, 2 * S):
            c = library.place_item(p, assets.item(params, path), p["tracks"][0]["id"] if p["tracks"] else None, at)
            c["asset"] = params
            c["duration_us"] = S
        workspace.save(p, self.file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1400, 900)

    def open(self):
        self.win.show()
        self.assertTrue(self.win.open_path(self.file))
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def test_start_opens_the_manager_or_the_last_project(self):
        w = self.win
        shown = []
        w.show_project_manager = lambda: shown.append(True)
        w.settings().setValue("recent", [self.file])
        w.start_without_file()                              # (the default: the manager)
        self.assertEqual((shown, w.proj), ([True], None))
        habits.state["start"] = "last"
        shown.clear()
        w.start_without_file()
        self.assertEqual((shown, w.path and library.norm(w.path)), ([], self.file))
        w.close_project()
        w.settings().setValue("recent", [self.tmp + "/gone/gone.kiasecut.json", self.file])
        w.start_without_file()                              # (the last one is gone: the manager)
        self.assertEqual((shown, w.proj), ([True], None))

    def test_browsing_from_the_manager_does_not_quit(self):
        """開啟其他專案…: the manager closing is the last window closing; a quit then ended the program before the file
        dialog showed."""
        w, seen = self.win, []
        w.open_project = lambda: seen.append(QApplication.quitOnLastWindowClosed()) or True
        before = QApplication.quitOnLastWindowClosed()
        QTimer.singleShot(0, lambda: w._manager._done(("browse",)))
        w.show_project_manager()
        self.assertEqual((seen, QApplication.quitOnLastWindowClosed()), ([False], before))

    def test_undo_limit(self):
        habits.state["undo_limit"] = 30
        self.open()
        w = self.win
        self.assertEqual(w.history.limit, 30)
        for i in range(35):
            w.apply(f"step {i}", lambda lvl, i=i: lvl.__setitem__("note_test", i))
        self.assertEqual(len(w.history.undo_stack), 30)
        w.history.set_limit(10)                             # (設定 changed with steps already there: the oldest go)
        self.assertEqual([s[0] for s in w.history.undo_stack], [f"step {i}" for i in range(25, 35)])
        while w.history.undo_stack:
            w.do_undo()
        self.assertEqual(w.container().get("note_test"), 24)


    def test_playhead_after_adding(self):
        self.open()
        w = self.win
        ident = assets.ident("solid.2", "#ff0000", "#000000")
        w.seek(0)
        wait(0.2)
        w.place_asset(ident, "", 4 * S)                    # (the default: the playhead stays)
        wait(0.2)
        self.assertEqual(w.pos, 0)
        habits.state["after_add"] = "end"
        w.place_asset(ident, "", S)
        wait(0.3)
        self.assertEqual(w.pos, round((S + lengths.still_us()) / S * w.fps))
        w.place_asset(ident, "", 10 * S)                   # (the last clip: its last frame, the end of the video being past it)
        wait(0.3)
        self.assertEqual(w.pos, round((10 * S + lengths.still_us()) / S * w.fps) - 1)
        self.assertIsNone(w.added_watch)
        w.seek(0)
        wait(0.2)
        w.apply("split", lambda lvl: None)                  # (an edit that is no adding leaves the playhead alone)
        wait(0.2)
        self.assertEqual(w.pos, 0)


    def test_time_format_on_the_window(self):
        self.open()
        w = self.win
        end = time.monotonic() + 5
        while not w.length and time.monotonic() < end:
            wait(0.05)
        w.pos = 45
        w.show_time()
        self.assertEqual(w.time_lbl.text(), "00:01.15")
        habits.state["time_format"] = "frames"
        w.show_time()
        self.assertEqual(w.time_lbl.text(), "45")
        self.assertEqual(w.dur_lbl.text(), "長度 " + str(w.length))
        w.timeline.grab()                                   # (the ruler draws as before)


class TimeFormat(unittest.TestCase):
    def setUp(self):
        keep_state(self)

    def test_formats(self):
        from kiasecut.ui.timeline import clock_code, time_text, timecode
        us = 83.75 * S
        self.assertEqual(timecode(us, 60), "01:23.45")              # (the default, as before)
        self.assertEqual(timecode(us, 60), clock_code(us, 60))
        habits.state["time_format"] = "hmsf"
        self.assertEqual(timecode(us, 60), "00:01:23:45")
        self.assertEqual(timecode(3725 * S + S // 2, 30), "01:02:05:15")
        self.assertEqual(timecode(0.9999 * S, 30), "00:00:01:00")
        habits.state["time_format"] = "seconds"
        self.assertEqual(timecode(us, 60), "83.75 秒")
        habits.state["time_format"] = "frames"
        self.assertEqual(timecode(us, 60), "5025")
        self.assertEqual(clock_code(us, 60), "01:23.45")            # (the ruler and file names keep this)
        tb = {"kind": "bpm", "bpm": 120.0, "div": 4, "meter": 4, "offset_us": 0}
        self.assertEqual(time_text(2.5 * S, 60, tb), "2.2.1")         # (a BPM timebase still counts bars)
        self.assertEqual(time_text(2.5 * S, 60, {"kind": "time"}), "150")


class UndoLimit(unittest.TestCase):
    def test_default_and_trim(self):
        h = edit.History(proj())
        self.assertEqual(h.limit, 200)
        for i in range(12):
            h.do(f"s{i}", lambda p, i=i: p.__setitem__("x", i))
        h.set_limit(5)
        self.assertEqual([s[0] for s in h.undo_stack], ["s7", "s8", "s9", "s10", "s11"])
        while h.undo():
            pass
        self.assertEqual(h.proj["x"], 6)
        self.assertEqual(h.redo(), "s7")
        self.assertEqual(h.proj["x"], 7)


class FollowAtStart(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: habits.save(QSettings("KiaseCut", "KiaseCut")))     # (after the state is back: cleanups go last first)
        keep_state(self)

    def make(self, on):
        from kiasecut.ui.main_window import MainWindow
        habits.state["follow"] = on
        habits.save(QSettings(*MainWindow.SETTINGS))       # (tests/__init__.py keeps the settings in a folder of their own)
        w = MainWindow()
        self.addCleanup(w.close)
        return w

    def test_off_by_default_or_on(self):
        w = self.make(False)
        self.assertEqual((w.follow_btn.isChecked(), w.timeline.follow_play), (False, False))
        w = self.make(True)
        self.assertEqual((w.follow_btn.isChecked(), w.timeline.follow_play), (True, True))
        w.follow_btn.setChecked(False)
        self.assertFalse(w.timeline.follow_play)


class DragPx(unittest.TestCase):
    def setUp(self):
        keep_state(self)

    def drag(self, spin, dy):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        field = spin.lineEdit()

        def send(kind, y, button):
            at = QPointF(5, 5 + y)
            spin.eventFilter(field, QMouseEvent(kind, at, field.mapToGlobal(at), button, button if kind != QEvent.MouseButtonRelease
                                                else Qt.NoButton, Qt.NoModifier))
        send(QEvent.MouseButtonPress, 0, Qt.LeftButton)
        send(QEvent.MouseMove, -dy, Qt.LeftButton)
        send(QEvent.MouseButtonRelease, -dy, Qt.LeftButton)

    def test_panel_number_box(self):
        from kiasecut.ui.inspector import SpinBox
        spin = SpinBox()
        spin.setRange(0, 1000)
        spin.setDecimals(0)
        self.addCleanup(spin.close)
        spin.show()
        self.drag(spin, 20)
        self.assertEqual(spin.value(), 10)                  # (2 px a step)
        habits.state["drag_px"] = 5
        spin.setValue(0)
        self.drag(spin, 20)
        self.assertEqual(spin.value(), 4)

    def test_dialog_number_box(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QSpinBox
        from kiasecut.ui import spindrag
        spin = QSpinBox()
        spin.setRange(0, 1000)
        self.assertEqual(spindrag.value_for(spin, 0, 20, Qt.NoModifier), 10)
        habits.state["drag_px"] = 10
        self.assertEqual(spindrag.value_for(spin, 0, 20, Qt.NoModifier), 2)

    def test_node_field(self):
        from PySide6.QtCore import QPointF, Qt
        from kiasecut import fx, nodegraph as ng
        from kiasecut.ui.node_editor import NodeEditor
        p = project.new(320, 180, 30)
        p["tracks"].append({"id": "vid", "kind": "video", "name": "V", "clips": [
            {"id": "pic", "type": "image", "name": "g", "start_us": 0, "duration_us": 4 * S, "source_start_us": 0,
             "media": {"path": "g.png", "width": 320, "height": 180},
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}]})
        eid = edit.add_effect(p, "pic", fx.GRAPH)["id"]
        nid = edit.add_graph_node(p, "pic", eid, {"type": ng.FILTER, "ref": "builtin:nodes/exposure"})
        ed = NodeEditor()
        self.addCleanup(ed.close)
        ed.resize(900, 500)
        ed.show()
        ed.show_clip(edit.find(p, "pic")[1])
        APP.processEvents()
        item = ed.view.items_by_id[nid]
        row = next(r for r in item.rows if r["kind"] == "param" and r["p"].name == "exposure")
        from kiasecut.ui.effects_panel import step_for
        step = step_for(row["p"])

        class Move:
            def pos(self):
                return QPointF(0, -20)

            def modifiers(self):
                return Qt.NoModifier

        def drag():
            item.drag = {"row": row, "cell": 0, "v0": 0.0, "wrap": None, "x0": 0, "y0": 0, "axis": None, "moved": False}
            item.mouseMoveEvent(Move())
            item.drag = None
            return round(ed.node_values(nid).get("exposure") / step)
        self.assertEqual(drag(), 10)
        habits.state["drag_px"] = 4
        self.assertEqual(drag(), 5)


class Dialog(unittest.TestCase):
    def setUp(self):
        keep_state(self)

    def make(self):
        from kiasecut.ui.settings_dialog import SettingsDialog
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        dlg = SettingsDialog(None, d, d, d, 7, root_dir=d)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_defaults_come_back_unchanged(self):
        habits.load(Settings())
        got = self.make().values()["habits"]
        for key in ("start", "follow", "after_add", "time_format", *habits.NUMBERS):
            self.assertEqual(got[key], habits.state[key], key)
        self.assertIsInstance(got["drag_px"], int)

    def test_changed_values_and_wiki_links(self):
        dlg = self.make()
        dlg.habit_start.setCurrentIndex(dlg.habit_start.findData("last"))
        dlg.habit_time_format.setCurrentIndex(dlg.habit_time_format.findData("frames"))
        dlg.habit_follow.setChecked(True)
        dlg.habit_after_add.setCurrentIndex(dlg.habit_after_add.findData("end"))
        dlg.habit_still_s.setValue(2.5)
        dlg.habit_text_s.setValue(4)
        dlg.habit_drag_px.setValue(7)
        dlg.habit_undo_limit.setValue(40)
        dlg.habit_trail_s.setValue(6)
        got = dlg.values()["habits"]
        self.assertEqual({k: got[k] for k in ("start", "time_format", "follow", "after_add", *habits.NUMBERS)},
                         {"start": "last", "time_format": "frames", "follow": True, "after_add": "end",
                          "still_s": 2.5, "text_s": 4.0, "drag_px": 7, "undo_limit": 40, "trail_s": 6.0})
        for page, field in (("general", "habit_start"), ("general", "habit_time_format"), ("edit", "habit_undo_limit"),
                            ("habits", "habit_drag_px"), ("habits", "habit_trail_s")):
            dlg.show_setting(page, field)
            self.assertEqual(dlg.keys[dlg.categories.currentRow()], page)
            self.assertTrue(dlg.stack.currentWidget().isAncestorOf(getattr(dlg, field)), field)


if __name__ == "__main__":
    unittest.main()
