"""Common shortcuts: Q / W trim to the playhead, Shift+Delete ripple delete, ↑ / ↓ to the edit
points (but not out of a focused number field), the timeline zoom keys."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QSpinBox  # noqa: E402

import json  # noqa: E402

from PySide6.QtGui import QAction, QKeySequence  # noqa: E402

from kiasecut import edit, shortcuts  # noqa: E402
from kiasecut.i18n import tr  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiasecut.ui.timeline import Timeline  # noqa: E402
from test_edit import S, clip, proj  # noqa: E402
from test_groups import scene  # noqa: E402

APP = QApplication.instance() or QApplication([])


def span(p, cid):
    c = edit.find(p, cid)[1]
    return c["start_us"], c["start_us"] + c["duration_us"]


class TrimToTests(unittest.TestCase):
    def test_left_and_right(self):
        p = proj()                                       # c1 0-2 s, c2 5-7 s, c3 (sound) 2-6 s
        edit.trim_to(p, ["c1", "c2", "c3"], 1 * S, "start")
        self.assertEqual(span(p, "c1"), (1 * S, 2 * S))
        self.assertEqual(span(p, "c2"), (5 * S, 7 * S))     # the playhead is not inside it
        edit.trim_to(p, ["c2", "c3"], 6 * S, "end")
        self.assertEqual(span(p, "c2"), (5 * S, 6 * S))
        self.assertEqual(span(p, "c3"), (2 * S, 6 * S))     # (ends right there: nothing to cut)

    def test_content_stays_in_place(self):
        p = proj()
        edit.trim_to(p, ["c3"], 3 * S, "start")
        c3 = edit.find(p, "c3")[1]
        self.assertEqual((c3["start_us"], c3["source_start_us"]), (3 * S, 2 * S))

    def test_nothing_under_the_playhead(self):
        p = proj()
        with self.assertRaises(edit.EditError):
            edit.trim_to(p, ["c1", "c2"], 3 * S, "end")
        self.assertEqual(span(p, "c1"), (0, 2 * S))

    def test_group_clip_in_level_time(self):
        p = scene()
        g = edit.make_group(p, p, ["c1", "c4"])
        edit.move(p, g["id"], 1 * S)                     # c1 at 1-3 s on the timeline
        edit.trim_to(p, ["c1"], 2 * S, "end")
        self.assertEqual(edit.abs_start(p, "c1"), 1 * S)
        self.assertEqual(edit.find(p, "c1")[1]["duration_us"], 1 * S)

    def test_ripple_q_seeks_playhead_to_cut_point(self):
        def make_win(at_us):
            p = proj()                                   # c1 0-2 s, c2 5-7 s, c3 2-6 s
            tl = Timeline()
            tl.set_project(p)
            seen = []

            def apply_fn(label, fn, *args):
                try:
                    return fn(p, *args)
                except edit.EditError:
                    return None

            w = SimpleNamespace(
                proj=p, timeline=tl, fps=30.0, container=lambda: p,
                edge_us=lambda: at_us, apply=apply_fn, seek=seen.append,
            )
            return w, seen

        w, seen = make_win(6 * S)                        # inside c2 (5-7 s)
        MainWindow.do_trim_to_playhead(w, "start", ripple=True)
        self.assertEqual(span(w.proj, "c2"), (5 * S, 6 * S))
        self.assertEqual(seen, [150])                    # jumped back to 5 s (30 fps * 5)

        w, seen = make_win(6 * S)                        # Shift+Q leaves the gap; playhead is already at 6 s
        MainWindow.do_trim_to_playhead(w, "start", ripple=False)
        self.assertEqual(seen, [])

        w, seen = make_win(6 * S)                        # W trims the tail; playhead is already at 6 s
        MainWindow.do_trim_to_playhead(w, "end", ripple=True)
        self.assertEqual(seen, [])

        w, seen = make_win(8 * S)                        # nothing under the playhead: no seek
        MainWindow.do_trim_to_playhead(w, "start", ripple=True)
        self.assertEqual(seen, [])


class RippleDeleteTests(unittest.TestCase):
    def test_later_clips_close_up(self):
        p = proj()
        p["tracks"][0]["clips"].append(clip("c5", 8 * S, S))
        p["tracks"][1]["clips"].append(clip("c6", 6 * S, S))
        edit.ripple_delete(p, ["c1", "c2"])
        self.assertEqual(span(p, "c5"), (4 * S, 5 * S))     # 8 s - c1's 2 s - c2's 2 s
        self.assertEqual(span(p, "c6"), (6 * S, 7 * S))     # another track: stays
        self.assertEqual(span(p, "c3"), (2 * S, 6 * S))

    def test_only_what_was_after(self):
        p = proj()
        edit.ripple_delete(p, ["c2"])
        self.assertEqual(span(p, "c1"), (0, 2 * S))
        with self.assertRaises(edit.EditError):
            edit.find(p, "c2")


class EditPointTests(unittest.TestCase):
    def win(self, pos):
        p = proj()
        tl = Timeline()
        tl.set_project(p)
        seen = []
        w = SimpleNamespace(proj=p, timeline=tl, fps=30.0, pos=pos, length=7 * 30,
                            placed=lambda c: c, seek=seen.append,
                            statusBar=lambda: SimpleNamespace(showMessage=lambda *a: seen.append(a[0])))
        return w, seen

    def test_next_and_previous(self):
        w, seen = self.win(70)                           # 2.33 s
        MainWindow.jump_edit(w, 1)
        MainWindow.jump_edit(w, -1)
        self.assertEqual(seen, [150, 60])                # c2's start (5 s), c1's end / c3's start (2 s)

    def test_last_point_is_the_last_frame(self):
        w, seen = self.win(200)
        MainWindow.jump_edit(w, 1)
        self.assertEqual(seen, [209])
        w.pos = 209
        MainWindow.jump_edit(w, 1)
        self.assertEqual(seen[-1], "沒有更多剪輯點")


class ArrowFocusTests(unittest.TestCase):
    def override(self, widget, key=Qt.Key_Up, mods=Qt.NoModifier):
        widget.show()
        widget.setFocus()
        QTest.qWaitForWindowExposed(widget)
        e = QKeyEvent(QEvent.ShortcutOverride, key, mods)
        e.ignore()
        MainWindow.eventFilter(None, widget, e)
        widget.close()
        return e.isAccepted()

    def test_number_field_keeps_up_down(self):
        self.assertTrue(self.override(QSpinBox()))
        self.assertFalse(self.override(QSpinBox(), mods=Qt.AltModifier))
        self.assertFalse(self.override(QLineEdit()))          # no use for them: 剪輯點


class ZoomTests(unittest.TestCase):
    def test_zoom_keeps_the_playhead_and_fit(self):
        tl = Timeline()
        tl.resize(1000, 300)
        tl.set_project(proj())
        tl.scroll_s, tl.px_per_s = 0.0, 100.0
        x = tl._x(3.0)
        tl.zoom_by(2.0, 3.0)
        self.assertEqual(tl.px_per_s, 200.0)
        self.assertAlmostEqual(tl._x(3.0), x)
        tl.zoom_fit()
        self.assertEqual(tl.scroll_s, 0)
        self.assertAlmostEqual(tl._x(tl.proj["duration_us"] / S), tl.width() - 20)


class NewShortcutTests(unittest.TestCase):
    def test_play_rate_steps(self):
        class Box:
            def currentData(self):
                return getattr(self, "rate", 1.0)

        seen = []
        box = Box()

        def set_rate(rate):
            seen.append(rate)
            box.rate = rate

        w = SimpleNamespace(
            proj=proj(),
            rate_box=box,
            set_play_rate=set_rate,
            statusBar=lambda: SimpleNamespace(showMessage=lambda *a: None),
        )
        MainWindow.cycle_play_rate(w, 1)
        MainWindow.cycle_play_rate(w, -1)
        self.assertEqual(seen, [1.25, 1.0])

    def test_play_mark_range(self):
        seen = []
        tl = SimpleNamespace(mark_in=30, mark_out=90)
        worker = SimpleNamespace(set_playing=seen.append)
        w = SimpleNamespace(proj=proj(), timeline=tl, length=300, seek=lambda f: seen.append(("seek", f)),
                            marks_changed=lambda: seen.append(("marks",)),
                            player=SimpleNamespace(worker=worker),
                            statusBar=lambda: SimpleNamespace(showMessage=lambda *a: None))
        MainWindow.play_mark_range(w)
        self.assertIn(("seek", 30), seen)
        self.assertIn(("marks",), seen)
        self.assertIn(True, seen)


FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "shortcut_defaults.json")


def written(keys):
    return sorted(shortcuts.norm(k) for k in keys)


class RegistryTests(unittest.TestCase):
    """The keys before the registry existed (fixtures/shortcut_defaults.json: every key of every menu item and bare-key
    action of a window made then, with its Qt context) are still the default set."""

    @classmethod
    def setUpClass(cls):
        with open(FIXTURE, encoding="utf-8") as fh:
            cls.old = json.load(fh)
        for entry in cls.old:
            if entry[0] == "分割":
                entry[1].append("S")                             # (added since: S cuts too, as in Shotcut)
        cls.old.append(["錄音", ["Shift+R"], "WindowShortcut"])        # (added since: 錄音 on sound tracks)
        cls.old.append(["展開複合片段到時間線", ["Alt+Shift+G"], "WindowShortcut"])        # (added since)
        cls.win = MainWindow()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def setUp(self):
        shortcuts.set_changes({})

    def tearDown(self):
        shortcuts.set_changes({})

    def test_defaults_are_todays_keys(self):
        old = sorted(shortcuts.norm(k) for _, ks, _c in self.old for k in ks)
        new = sorted(k for c in shortcuts.COMMANDS if c.scope == "main" for k in c.keys)
        self.assertEqual(old, new)

    def test_window_binds_todays_keys_and_contexts(self):
        def seen(actions):
            return sorted((k.toString(QKeySequence.PortableText), a.shortcutContext().name)
                          for a in actions for k in a.shortcuts())
        menus = []

        def walk(menu):
            for a in menu.actions():
                if a.menu():
                    walk(a.menu())
                else:
                    menus.append(a)
        walk(self.win.menuBar())
        for a in self.win.menuBar().actions():
            if a.menu():
                walk(a.menu())
        actions = {id(a): a for a in menus + self.win.actions()}.values()
        old = sorted((shortcuts.norm(k), c) for _, ks, c in self.old for k in ks)
        self.assertEqual(seen(actions), old)

    def test_ids_are_unique_and_every_keyed_menu_item_is_registered(self):
        self.assertEqual(len({c.id for c in shortcuts.COMMANDS}), len(shortcuts.COMMANDS))
        for a in self.win.findChildren(QAction):
            if a.shortcuts() and a.text():
                self.assertTrue(any(c.keys for c in shortcuts.COMMANDS if tr(c.label) == a.text().replace("&", "")), a.text())

    def test_changing_a_key_reaches_the_menu_and_the_bare_actions(self):
        def keys_of(label):
            return {k.toString(QKeySequence.PortableText) for a in self.win.findChildren(QAction)
                    if a.text().replace("&", "") == label for k in a.shortcuts()}
        shortcuts.set_changes({"edit.split": ("Ctrl+Alt+B",), "play.toggle": ("Shift+Space",)})
        self.assertEqual(keys_of(tr("分割")), {"Ctrl+Alt+B"})
        bare = {k.toString(QKeySequence.PortableText) for a in self.win.actions() for k in a.shortcuts()}
        self.assertIn("Shift+Space", bare)
        self.assertNotIn("Space", bare)
        shortcuts.set_changes({})
        self.assertEqual(keys_of(tr("分割")), {"Ctrl+B", "S"})

    def test_matches_and_clashes(self):
        self.assertTrue(shortcuts.matches("edit.split", Qt.Key_B, Qt.ControlModifier))
        self.assertFalse(shortcuts.matches("edit.split", Qt.Key_B, Qt.NoModifier))
        self.assertTrue(shortcuts.matches("edit.delete", Qt.Key_Delete, Qt.KeypadModifier))
        self.assertEqual(shortcuts.clashes("edit.copy", "Ctrl+B"), ["edit.split"])
        self.assertEqual(shortcuts.clashes("edit.copy", "Ctrl+C"), [])      # (its own)

    def test_changes_equal_to_default_are_dropped(self):
        shortcuts.set_changes({"edit.split": ("Ctrl+B", "S"), "nonsense": ("A",), "edit.copy": ("garbage key",)})
        self.assertEqual(shortcuts.changes(), {"edit.copy": ()})


if __name__ == "__main__":
    unittest.main()
