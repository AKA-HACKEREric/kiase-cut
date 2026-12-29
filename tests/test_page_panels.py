"""The panels follow the page (剪輯 / 聲音 / 製圖), not the kind of compound that is open: page_rules.py, in a real window."""
import contextlib
import json
import os
import sys
import tempfile
import threading
import traceback
import unittest
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtCore import QEvent, QEventLoop, QMimeData, QPoint, QPointF, QProcess, QRectF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QContextMenuEvent, QDragEnterEvent, QDropEvent, QImage, QKeyEvent, QKeySequence, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QListWidget, QMenu, QMessageBox, QPushButton  # noqa: E402

from kiasecut import assets, components, edit, layouts, project, proxies, userlib  # noqa: E402
from kiasecut.ui import backtoclip  # noqa: E402
from kiasecut.ui.layers import MEDIA_MIME, NAME, ROLE, LayerPanel, LayerRow  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()
S = 1_000_000
FRAME = round(S / 30)
EDIT, SOUND, DRAW = 0, 1, 2


def setUpModule():
    MainWindow.app_root = lambda self: HOME
    MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
    MainWindow.show_project_manager = lambda self, *a, **k: None       # (a modal dialog would wait for a click)


def tearDownModule():
    if WindowTest.win is not None:
        WindowTest.win.dirty = False
        WindowTest.win.close()
        WindowTest.win = None


def run_for(seconds=0.1):
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()


def until(true, seconds=20):
    """Wait for what comes from another thread (the player's picture and playhead): as long as it takes, whatever else the machine does."""
    loop, left = QEventLoop(), seconds * 100
    while not true() and left > 0:
        QTimer.singleShot(10, loop.quit)
        loop.exec()
        left -= 1
    return true()


def text(cid, us=4 * S):
    return {"id": cid, "type": "text", "name": cid, "start_us": 0, "duration_us": us, "source_start_us": 0,
            "text": {"content": cid, "size": 40}, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}


def use(cid, kid, at, us=4 * S):
    return {"id": cid, "type": "compound", "name": kid, "start_us": at, "duration_us": us, "source_start_us": 0, "compound_id": kid,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}


def compound(name, clips, us, **more):
    return dict({"name": name, "width": 640, "height": 360, "duration_us": us,
                 "tracks": [{"id": f"{name}{i}", "kind": "video", "name": f"V{i + 1}", "clips": [c]} for i, c in enumerate(clips)]}, **more)


def make():
    """A timeline with a clip of each kind of compound on it: plain, still, component, still component (and a still in the plain one)."""
    p = project.new(640, 360, 30.0)
    p["compounds"].update(
        plain=compound("plain", [text("a1"), text("a2"), use("a3", "still", 0)], 4 * S),
        still=compound("still", [text("b1", FRAME), text("b2", FRAME)], FRAME, static=True),
        comp=compound("comp", [text("d1")], 4 * S, component=True, params=[]),
        stillcomp=compound("stillcomp", [text("e1", FRAME)], FRAME, static=True, component=True, params=[]))
    sound = {"id": "s1", "type": "audio", "name": "s1", "start_us": 0, "duration_us": 20 * S, "source_start_us": 0,
             "media": {"path": "/nowhere.wav", "duration_us": 20 * S}}
    p["tracks"][:] = [{"id": "t0", "kind": "audio", "name": "A1", "clips": [sound]},
                      {"id": "t1", "kind": "video", "name": "V1",
                       "clips": [use("u1", "plain", 0), use("u2", "still", 5 * S), use("u3", "comp", 10 * S), use("u4", "stillcomp", 15 * S)]}]
    p["duration_us"] = 20 * S
    return project.link(p)


class WindowTest(unittest.TestCase):
    win = None                               # one window for the whole file (each takes seconds to make)

    def window(self, proj=None):
        """The window on the 剪輯 page as it starts, with this project (make()'s) just opened."""
        win = WindowTest.win
        if win is None:
            win = WindowTest.win = MainWindow()
            win.relink = lambda pr: True
            win.resize(1600, 950)
            win.show()
        win.set_page(EDIT)
        win.settings().remove("layout_live/builtin:design")
        win.use_layout("builtin:edit", keep=False, fresh=True)
        win.dirty = False
        win.length = 0                       # (go_to waits for this project's)
        win.set_project(proj or make())
        run_for()
        return win

    # What the window does behind the user's back can write files at any moment: into the project's folder (a thumbnail, waveforms, sounds
    # read for the preview, proxies, what a parameter follows, files copied or found) or the Library's. A test that looks at files has none
    # of it under way: quiet() sees that what was begun is done, still() that nothing begins by itself (a timer, a watched folder).
    #   ends by itself: tasks (run_task: imports, copies, 整理素材庫 ...), the player's side jobs (thumbnails) and those waiting for a sound to
    #   be measured, the sound meter, the proxies, every thread - waveforms, sounds, key frames, trimming the cache - and other processes
    #   begins by itself: 整理素材庫 and the Library's (watched folders, a click on the window), the autosave, the clock of the time spent
    # Written at once, in the call itself: saving, layouts, settings, sessions, crash reports, assets, edits.
    ON = ("MainThread", "Dummy-", "pictures-ahead", "filter thumbnails", "library thumbnails", "layer thumbnails", "layer videos",
          "video-stream", "streams-ahead", "scopes", "motion trail", "shader prewarm")         # threads that stay or only read: they write no file

    def under_way(self, win):
        """What still goes on that may write a file, in words."""
        out = [what for _th, t in win.tasks for what in [t.what]]
        out += [name for name, on in (("a thumbnail", win.thumb_waiting or win.player.worker.side_pending()), ("the sound meter", win.sound_meter.running),
                                      ("a proxy", proxies.pending() or proxies.busy()), ("the sound meter's rest", win.sound_meter.timer.isActive()),
                                      ("整理素材庫", win.sync_timer.isActive()), ("整理 Library", win.ul_timer.isActive())) if on]
        out += [t.name for t in threading.enumerate() if not t.name.startswith(self.ON)]
        return out + ["a process" for p in win.findChildren(QProcess) if p.state() != QProcess.NotRunning]

    def where_they_are(self):
        """The stack of every thread that does not stay (ON)."""
        now = sys._current_frames()
        return "\n".join(f"{t.name}:\n{''.join(traceback.format_stack(now[t.ident]))}" for t in threading.enumerate()
                         if t.ident in now and not t.name.startswith(self.ON))

    def quiet(self, win, after=()):
        """All that was begun is done, and so is what came of it. (A new thread of the program that never ends is told by its name here: it
        goes into ON when it writes nothing.)"""
        worker = win.player.worker
        worker.set_playing(False)
        for _ in range(100):
            if win.sound_meter.timer.isActive():         # (it waits for the edits to rest)
                win.sound_meter.timer.stop()
                win.sound_meter.look()
            if not until(lambda: not self.under_way(win)):
                self.fail(f"{self.under_way(win)} did not end {after}\n{self.where_they_are()}")
            for n in range(2):                           # (the player has done all it was given before: what it is given with the first of
                done = threading.Event()                 #  these it does after it, and before the second)
                worker.queue_side(("test", n), lambda _renderer, done=done: done.set())
                self.assertTrue(until(done.is_set))
            QApplication.processEvents()                 # (what those that are done had to tell the window)
            if not self.under_way(win) and worker.new_view is None and worker.want is None:
                return
        self.fail(f"it goes on and on: {self.under_way(win)}")

    @contextlib.contextmanager
    def still(self, win):
        """Meanwhile nothing begins but by what the test does."""
        timers = [t for t in (win.autosave_timer, win.clock) if t.isActive()]
        for t in (*timers, win.sync_timer, win.ul_timer):
            t.stop()
        try:
            with mock.patch.object(win, "request_sync"), mock.patch.object(win, "request_ul_sync"):
                self.quiet(win)
                yield
        finally:
            for t in timers:
                t.start()

    def go_to(self, win, frame):
        self.assertTrue(until(lambda: win.length > frame))
        win.seek(frame)
        self.assertTrue(until(lambda: win.pos == frame))


class LeaveTests(WindowTest):
    def test_esc_goes_back_to_where_the_playhead_was(self):
        win = self.window()
        for kid in ("still", "stillcomp", "plain"):
            self.go_to(win, 180)
            win.open_in_tab(kid)
            self.assertEqual((win.open_kid(), win.pos), (kid, 0))
            win.leave_compound()
            self.assertEqual((win.path_ids, win.pos), ([], 180), kid)          # (at once: a picture of the player's comes when it does)


class SoundPageTests(WindowTest):
    """A picture is never open on the 聲音 page."""

    def test_a_picture_is_left_for_the_timeline_and_come_back_to(self):
        win = self.window()
        tl = win.proj["active_timeline"]
        for kid in ("still", "stillcomp"):
            for back in (EDIT, DRAW):
                with self.subTest(kid=kid, back=back):
                    win.set_page(EDIT)
                    win.open_in_tab(tl)
                    self.go_to(win, 180)
                    win.open_in_tab(kid)
                    win.page_tabs.setCurrentIndex(SOUND)
                    self.assertEqual((win.path_ids, win.current_tab(), win.pos), ([], tl, 180))      # (as it was left, not its first frame)
                    self.assertTrue(win.audio_page_open())
                    win.page_tabs.setCurrentIndex(back)
                    run_for()
                    self.assertEqual(win.open_kid(), kid)
                    self.assertEqual(win.current_tab(), "cmp:" + kid)
                    self.assertEqual((win.audio_page_open(), win.retouch_open), (False, back == DRAW))

    def test_what_has_time_stays_open(self):
        win = self.window()
        for kid in ("plain", "comp"):
            win.open_in_tab(kid)
            win.set_page(SOUND)
            self.assertEqual(win.open_kid(), kid)
            win.set_page(EDIT)
            self.assertEqual(win.open_kid(), kid)

    def test_not_back_when_another_tab_was_opened(self):
        win = self.window()
        tl = win.proj["active_timeline"]
        for there in (["plain"], ["plain", tl]):                              # (also when it is the timeline again in the end)
            win.open_in_tab("still")
            win.set_page(SOUND)
            for ref in there:
                win.open_in_tab(ref)
            win.set_page(EDIT)
            run_for()
            self.assertEqual(win.current_tab(), tl if there[-1] == tl else "cmp:plain")

    def test_not_back_to_a_picture_that_is_gone(self):
        win = self.window()
        win.open_in_tab("still")
        win.set_page(SOUND)
        win.apply_root("刪除複合片段", lambda root: edit.delete_compound(root, "still", force=True))
        win.set_page(EDIT)
        run_for()
        self.assertEqual(win.path_ids, [])

    def test_a_double_click_on_a_picture_there_opens_it_on_the_design_page(self):
        win = self.window()
        win.set_page(SOUND)
        run_for()
        tl = win.timeline
        tl.set_view_state({"scroll_s": 0, "px_per_s": 30})
        box = tl.clip_rect("u2")
        QTest.mouseDClick(tl, Qt.LeftButton, Qt.NoModifier, QPoint(round(box.center().x()), round(box.center().y())))
        run_for(0.3)
        self.assertEqual(win.open_kid(), "still")
        self.assertTrue(win.retouch_open)
        self.assertFalse(win.audio_page_open())
        self.assertEqual(win.page_tabs.currentIndex(), DRAW)
        win.set_page(SOUND)                                                    # (one with time stays on the page)
        win.enter_compound("u1")
        self.assertEqual((win.open_kid(), win.audio_page_open()), ("plain", True))

    def test_closing_a_tab_there_does_not_land_in_a_picture(self):
        win = self.window()
        win.open_in_tab("still")
        win.open_in_tab("plain")
        win.set_page(SOUND)
        win.close_timeline("cmp:plain")
        self.assertEqual((win.path_ids, win.audio_page_open()), ([], True))
        win.set_page(EDIT)
        self.assertEqual(win.path_ids, [])                                     # (nor on the way back: nobody was looking at it)

    def test_an_undo_there_does_not_leave_a_picture_open(self):
        win = self.window()
        win.open_in_tab("plain")
        win.set_page(SOUND)
        win.apply_root("轉為靜態複合片段", lambda root: root["compounds"]["plain"].update(static=True))
        self.assertFalse(win.editing_static())
        self.assertEqual(win.current_tab(), win.proj["active_timeline"])

    def test_a_picture_gone_into_from_the_timeline_itself(self):
        win = self.window()
        win.enter_scene(edit.find(win.proj, "u2")[1])
        self.assertTrue(win.editing_static())
        win.set_page(SOUND)
        self.assertEqual((win.path_ids, win.pos), ([], 150))                   # (where the clip that shows it starts)
        win.set_page(DRAW)
        self.assertEqual(win.path_ids, ["u2"])

    def test_the_sound_graph_of_a_clip_in_a_picture(self):
        p = make()
        sound = dict(p["tracks"][0]["clips"][0], id="s2", duration_us=FRAME)
        p["compounds"]["still"]["tracks"].insert(0, {"id": "a0", "kind": "audio", "name": "A1", "clips": [sound]})
        win = self.window(p)
        win.open_in_tab("still")
        win.timeline.set_selection({"s2"}, "s2")
        win.clip_sound.add_effect("graph", ("clip", "s2"))                     # (it opens on the 聲音 page, where that clip is not)
        run_for()
        self.assertEqual((win.audio_page_open(), win.path_ids), (True, []))
        win.set_page(EDIT)
        self.assertEqual(len(edit.find(win.container(), "s2")[1]["sound_effects"]), 1)

    def test_a_project_kept_on_the_sound_page_with_a_picture_open(self):
        win = self.window()
        win.open_in_tab("still")
        view = win.view_state()
        view["workspace"]["page"] = "audio"                                    # (as the program before saved it)
        p = make()
        p["view"] = json.loads(json.dumps(view))
        win.dirty = False
        win.set_project(p)
        run_for()
        self.assertTrue(win.audio_page_open())
        self.assertEqual(win.path_ids, [])
        win.set_page(EDIT)
        self.assertEqual(win.open_kid(), "still")
        win.set_page(SOUND)
        old = make()                                                           # (one from before the workspace was kept: the page stays)
        old["view"] = {"tabs": [old["active_timeline"], "cmp:still"], "current": "cmp:still"}
        win.dirty = False
        win.set_project(old)
        self.assertEqual((win.path_ids, win.audio_page_open()), ([], True))


def listed(win):
    return sorted(it.data(0, Qt.UserRole)[1] for it in win.compounds._items())


def offered(win):
    menu = QMenu()
    win.compounds._create_actions(menu)
    return [a.text() for a in menu.actions() if not a.isSeparator()]


class BrowserTests(WindowTest):
    """The compound browser: on the 製圖 page the static ones alone."""
    ALL = ["新增時間線", "新增複合片段", "新增靜態複合片段", "新增元件", "新增靜態元件"]
    STATIC = ["新增靜態複合片段", "新增靜態元件"]

    def test_the_design_page_lists_and_makes_pictures_only(self):
        win = self.window()
        every = sorted([win.proj["active_timeline"], "plain", "still", "comp", "stillcomp"])
        self.assertEqual((listed(win), offered(win)), (every, self.ALL))
        win.set_page(DRAW)
        self.assertEqual((listed(win), offered(win)), (["still", "stillcomp"], self.STATIC))
        for kid in ("plain", "comp"):                                          # (the open one is no exception)
            win.open_in_tab(kid)
            self.assertEqual(listed(win), ["still", "stillcomp"])
        win.apply_root("新增靜態複合片段", lambda root: root["compounds"].update(more=compound("more", [], FRAME, static=True)))
        self.assertEqual(listed(win), ["more", "still", "stillcomp"])          # (an edit there)
        win.set_page(EDIT)
        self.assertEqual((listed(win), offered(win)), (sorted(every + ["more"]), self.ALL))
        win.set_page(DRAW)
        win.set_page(SOUND)
        self.assertEqual(listed(win), sorted(every + ["more"]))

    def test_a_project_without_pictures_can_get_one_there(self):
        p = make()
        p["tracks"][1]["clips"][:] = []
        for kid in ("still", "stillcomp"):
            del p["compounds"][kid]
        p["compounds"]["plain"]["tracks"].pop()
        win = self.window(p)
        win.set_page(DRAW)
        run_for()
        self.assertEqual(listed(win), [])
        self.assertTrue(win.compounds.tree.isVisible())                        # (what the right-click for a new one is made on)
        self.assertFalse(win.compounds.empty.isVisible())                      # (there are compounds: it would not be true)


class LayoutTests(WindowTest):
    """No 圖層 panel on the 剪輯 page, whatever layout or project is put up there."""

    def assert_edit_page(self, win):
        run_for()
        self.assertIsNone(win.panels.layout.group_of("layers"))
        self.assertTrue(win.panels.docks["layers"].user_closed)
        self.assertTrue(win.panels.docks["timeline"].isVisible())
        self.assertTrue(win.panels.docks["preview"].isVisible())
        self.assertGreater(win.panels.docks["timeline"].height(), 100)

    def assert_design_page_has_layers(self, win):
        win.set_page(DRAW)
        win.open_in_tab("still")
        run_for()
        self.assertTrue(win.panels.docks["layers"].isVisible())
        self.assertIs(win.layers.parent(), win.layers_dock)
        win.set_page(EDIT)

    def saved(self, win, name, state, closed, page=layouts.EDIT):
        layouts.write(win.layout_dir(), name, state, closed, page)
        path = layouts.path_of(win.layout_dir(), name)
        self.addCleanup(os.remove, path)
        self.addCleanup(win.settings().remove, "layout_live/" + layouts.user_key(name))
        with open(path, "rb") as fh:
            return path, fh.read(), os.stat(path).st_mtime_ns

    def assert_untouched(self, kept):
        path, was, when = kept
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), was)
        self.assertEqual(os.stat(path).st_mtime_ns, when)

    def test_a_layout_from_before_the_layers_were_a_panel(self):
        win = self.window()
        closed = [k for k in win.panels.closed() if k != "layers"]             # (it is in neither the tree nor what was closed)
        kept = self.saved(win, "old", win.panels.state(), closed)
        win.use_layout("user:old")
        self.assert_edit_page(win)
        self.assert_design_page_has_layers(win)
        self.assert_edit_page(win)
        win.use_layout("builtin:edit")
        win.use_layout("user:old")                                             # (as last left, from the settings)
        self.assert_edit_page(win)
        self.assert_untouched(kept)

    def as_before(self, win, name):
        """The file without the page it is of, as the program before wrote it."""
        path = layouts.path_of(win.layout_dir(), name)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        del data["page"]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        with open(path, "rb") as fh:
            return path, fh.read(), os.stat(path).st_mtime_ns

    def offered(self, win):
        win._fill_layout_menu()
        return [a.text() for a in win.layout_menu.actions() if not a.isSeparator()]

    def test_a_layout_is_offered_on_its_own_page(self):
        win = self.window()
        with mock.patch("kiasecut.ui.window_layouts.QInputDialog.getText", lambda *_a, **k: (name, True)):
            for page, name in ((EDIT, "cut"), (DRAW, "drawn")):
                win.set_page(page)
                win.save_layout_as()
                self.addCleanup(os.remove, layouts.path_of(win.layout_dir(), name))
        for before in (False, True):                                           # (as written now; without the page in it)
            if before:
                kept = [self.as_before(win, n) for n in ("cut", "drawn")]
            win.set_page(EDIT)
            self.assertEqual(self.offered(win), ["一般剪片", "cut"])
            win.set_page(DRAW)
            self.assertEqual(self.offered(win), ["製圖", "drawn"])
            for _ in range(3):                                                 # 下一個佈局: round this page's
                win.step_layout(1)
                self.assertTrue(win.panels.docks["layers"].isVisible())
        for k in kept:
            self.assert_untouched(k)
        self.assertEqual(win.settings().value("layout"), "user:cut")           # (the next start is on the 剪輯 page)

    def test_a_name_the_other_page_has_is_not_written_over(self):
        win = self.window()
        win.use_layout("builtin:edit", keep=False, fresh=True)
        self.saved(win, "我的佈局", win.panels.state(), win.panels.closed())
        kept = self.as_before(win, "我的佈局")
        win.set_page(DRAW)
        for name in ("我的佈局", None):                                         # (typed; the one that is offered)
            with mock.patch("kiasecut.ui.window_layouts.QInputDialog.getText", lambda *_a, **k: (name or k["text"], True)), \
                    mock.patch("kiasecut.ui.window_layouts.QMessageBox.warning") as told, \
                    mock.patch("kiasecut.ui.window_layouts.questions.question", return_value=True):
                win.save_layout_as()
            self.assertEqual(told.called, name is not None)
            self.assert_untouched(kept)
        self.addCleanup(os.remove, layouts.path_of(win.layout_dir(), "我的佈局 2"))
        self.assertEqual(win.layout_key, "user:我的佈局 2")
        self.assertEqual(self.offered(win), ["製圖", "我的佈局 2"])

    def test_a_design_layout_keeps_its_layers(self):
        win = self.window()
        win.set_page(DRAW)
        self.saved(win, "drawn", win.panels.state(), win.panels.closed(), layouts.DESIGN)
        for page in (DRAW, EDIT, DRAW):
            win.set_page(page)
            if page == DRAW:
                win.use_layout("user:drawn")
                run_for()
                self.assertTrue(win.panels.docks["layers"].isVisible())
                self.assertTrue(win.panels.docks["timeline"].user_closed)
                win.panels.close("tools")
        win.use_layout("builtin:design")
        win.use_layout("user:drawn")
        self.assertTrue(win.panels.docks["tools"].user_closed)                 # (as last left)
        win.reset_layout("user:drawn")
        self.assertTrue(win.panels.docks["layers"].isVisible() and win.panels.docks["tools"].isVisible())

    def with_layers(self, win):
        """The 剪輯 page's arrangement with the 圖層 panel in it, as the program before could be brought to have it."""
        g = win.panels.layout.group_of("timeline")
        g.panels.append(g.panels.pop(g.panels.index("timeline")))              # (its tab dragged behind the others)
        win.panels.rebuild()
        win.panels.show("layers")

    def test_an_edit_layout_with_the_layers_in_it(self):
        win = self.window()
        for floating in (False, True):
            with self.subTest(floating=floating):
                self.with_layers(win)
                if floating:
                    win.panels.float_dock(win.panels.docks["layers"])
                    win.panels.show("timeline")
                name = f"layers{floating}"
                self.saved(win, name, win.panels.state(), win.panels.closed())
                kept = self.as_before(win, name)
                win.use_layout("builtin:edit", keep=False, fresh=True)
                win.use_layout("user:" + name)
                self.assert_edit_page(win)
                self.assertEqual(win.panels.layout.floats, [])
                self.assertEqual([w for w in win.panels.windows.values() if w.isVisible()], [])
                self.assert_untouched(kept)
                win.use_layout("builtin:edit", keep=False, fresh=True)

    def test_a_timeline_closed_on_purpose_stays_closed(self):
        win = self.window()
        win.panels.close("timeline")
        self.saved(win, "bare", win.panels.state(), win.panels.closed())
        win.use_layout("builtin:edit", fresh=True)
        win.use_layout("user:bare")
        self.assertTrue(win.panels.docks["timeline"].user_closed)
        win.use_layout("builtin:edit", keep=False, fresh=True)

    def test_projects_whose_edit_page_was_the_design_layout(self):
        win = self.window()
        win.set_page(DRAW)
        drawn = layouts.pack(win.panels.state(), win.panels.closed())
        win.set_page(EDIT)
        for ws in ({"layout": "builtin:design", "panels": drawn}, {"layout": "builtin:design", "panels": drawn, "maximized": "layers"},
                   {"layout": "builtin:edit", "panels": drawn}, {"panels": drawn}, {"layout": "user:drawn", "panels": drawn}):
            with self.subTest(layout=ws.get("layout"), maximized=ws.get("maximized")):
                p = make()
                p["view"] = {"workspace": ws}
                win.dirty = False
                win.set_project(p)
                self.assert_edit_page(win)
                self.assertFalse(win.retouch_open)
                self.assertEqual(set(win.panels.layout.keys()), TableTests.PANELS[EDIT])
                self.assert_design_page_has_layers(win)
                self.assert_edit_page(win)
                win.use_layout("builtin:edit", keep=False, fresh=True)


class ComponentTests(WindowTest):
    def test_no_make_component_button_over_the_layers(self):
        win = self.window()
        win.open_in_tab("still")
        for page in (EDIT, DRAW):
            win.set_page(page)
            run_for()
            self.assertTrue(win.layers.list.isVisible())
            self.assertNotIn("轉為元件", [b.text() for b in win.layers.findChildren(QPushButton)])
        menu = QMenu()                                                         # (the browser's menu still has it)
        win.compounds._item_actions(menu, ("def", "still"))
        self.assertIn("轉為元件", [a.text() for a in menu.actions()])

    def test_parameters_are_shown_for_components_only(self):
        win = self.window()
        tl = win.proj["active_timeline"]
        for ref, beside_timeline, beside_layers in ((tl, False, False), ("plain", False, False), ("still", False, False),
                                                    ("comp", True, False), ("stillcomp", False, True), ("plain", False, False)):
            win.open_in_tab(ref)
            run_for()
            self.assertEqual((win.tl_params.isVisible(), win.layers.params_box.isVisible()), (beside_timeline, beside_layers), ref)
        self.assertFalse(win.panels.docks["rack"].user_closed)                 # (全局參數架 is the project's: always there)
        win.apply_root("轉為元件", edit.make_component, "plain")
        run_for()
        self.assertTrue(win.tl_params.isVisible())
        win.do_undo()
        run_for()
        self.assertFalse(win.tl_params.isVisible())


class ReadOnlyLayersTests(WindowTest):
    """The 製圖 page lists the layers of what has time too: to look at and pick, not to change."""

    def rows(self, win):
        return [win.layers.list.item(i).data(ROLE) for i in range(win.layers.list.count())]

    def attempts(self, win):
        """Everything the list can be asked to change, tried: {what was tried: whether 只讀 was said, whether the project changed}."""
        lp, lst = win.layers, win.layers.list
        out = {}
        now = lambda: json.dumps([win.proj["tracks"], win.proj["compounds"]], sort_keys=True, default=str)
        said = mock.Mock(wraps=win.page_rules.say_refused)

        def attempt(what, do):
            cid = lst.item(1 if lst.count() > 1 else 0).data(ROLE)
            win.timeline.set_selection({cid}, cid)
            row = next(k for k in range(lst.count()) if lst.item(k).data(ROLE) == cid)
            said.reset_mock()
            was = now()
            do(lst.visualItemRect(lst.item(row)).center(), lp.row_of(lst.item(row)))
            out[what] = said.called, was != now()
            if was != now():
                win.do_undo()
                self.assertEqual(now(), was)

        def double_click(at, _row):
            QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, at)
            QTest.mouseDClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, at)

        def key(name):
            combo = QKeySequence(name)[0]

            def press(_at, _row):
                lst.setFocus()
                QTest.keyClick(lst, combo.key(), combo.keyboardModifiers())
            return press

        def drop_in(mime, data):
            def do(at, _row):
                md = QMimeData()
                md.setData(mime, data)
                for kind in (QDragEnterEvent, QDropEvent):
                    e = kind(at if kind is QDragEnterEvent else QPointF(at), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
                    e.ignore()
                    APP.sendEvent(lst.viewport(), e)
                    if not e.isAccepted():
                        break
            return do
        win.raise_()
        win.activateWindow()
        self.assertTrue(until(win.isActiveWindow))        # (else no key reaches the window's shortcuts)
        win.do_copy()
        with mock.patch.object(win.page_rules, "say_refused", said), \
                mock.patch("kiasecut.ui.inplace.ask_name", lambda *_a, **_k: ("another name", True)), \
                mock.patch("kiasecut.ui.layers.Menu") as menu, mock.patch("kiasecut.ui.layers.shortcuts.hint"):
            attempt("copy", lambda *_a: win.do_copy())
            attempt("double click", double_click)
            attempt("menu", lambda at, _row: APP.sendEvent(lst.viewport(), QContextMenuEvent(QContextMenuEvent.Mouse, at,
                                                                                            lst.viewport().mapToGlobal(at))))
            out["menu"] = out["menu"][0], menu.called
            attempt("eye", lambda _at, row: row.eye.click())
            attempt("lock", lambda _at, row: row.lock.click())
            with mock.patch.object(QListWidget, "startDrag") as drag:
                attempt("drag", lambda *_a: lst.startDrag(Qt.MoveAction))
            out["drag"] = out["drag"][0], drag.called
            attempt("media", drop_in(MEDIA_MIME, self.shape().encode()))
            for b in lp.findChildren(QPushButton):
                if b.text() in self.BUTTONS:
                    attempt(b.text(), lambda _at, _row, b=b: b.click())
            for name in self.KEYS:
                attempt(name, key(name))
        return out

    def shape(self):
        return assets.ident(next(a.key for a in assets.ASSETS if a.cat == "shape"), "#ffffff", "#000000")

    BUTTONS = ("文字", "上移", "下移", "群組", "複製", "刪除")
    KEYS = ("F2", "Shift+D", "Alt+D", "Ctrl+Shift+C", "Ctrl+G", "H", "Ctrl+Up", "Ctrl+X", "Ctrl+V", "Ctrl+T", "Alt+G", "Delete")

    def test_what_has_time_cannot_be_changed_in_the_list(self):
        win = self.window()
        win.set_page(DRAW)
        for ref, rows in ((win.proj["active_timeline"], ["u1", "u2", "u3", "u4"]), ("plain", ["a3", "a2", "a1"]), ("comp", ["d1"])):
            with self.subTest(ref=ref):
                win.open_in_tab(ref)
                run_for()
                self.assertTrue(win.layers.list.isVisible())
                self.assertEqual(self.rows(win), rows)
                got = self.attempts(win)
                self.assertEqual(got.pop("copy"), (False, False))              # (looking, and taking a copy along)
                self.assertEqual({k: v for k, v in got.items() if v != (True, False)}, {})

    def test_a_picture_is_edited_there_as_ever(self):
        win = self.window()
        win.set_page(DRAW)
        win.open_in_tab("plain")
        win.open_in_tab("still")
        run_for()
        got = self.attempts(win)
        self.assertEqual((got.pop("copy"), got.pop("下移")), ((False, False),) * 2)       # (the lowest one is picked)
        self.assertEqual({k: v for k, v in got.items() if v != (False, True)}, {})

    # what the menus ask of the window: every item of the menu bar, on what is selected - but for those that open another project or
    # another window, and two that are no edit and take gigabytes (every effect compiled, every font read)
    LEFT_OUT = {"結束", "關閉專案", "新專案…", "開啟專案…", "專案管理器…", "儲存專案", "另存新檔…", "全螢幕預覽", "復原", "重做", "返回上一層", "關閉目前分頁",
                "錄音", "新增分頁", "檢查所有效果", "重新掃描字體"}

    def menu_items(self, win):
        out, todo = [], [a for a in win.menuBar().actions()]
        while todo:
            a = todo.pop(0)
            if a.menu() is not None:
                if a.menu() in (win.layout_menu,):
                    continue
                todo += a.menu().actions()
            elif a.text() and a.isEnabled() and not a.isCheckable() and a.text() not in self.LEFT_OUT:
                out.append(a)
        return out

    def sweep(self, win, cid):
        """{menu item: whether 只讀 was said} of those that changed what is open or were refused, each on clip cid."""
        now = lambda: json.dumps(win.proj["compounds"]["plain"]["tracks"], sort_keys=True, default=str)
        changed, refused = set(), set()
        said = mock.Mock(wraps=win.page_rules.say_refused)
        nothing = mock.Mock(return_value=0)
        with mock.patch.object(win.page_rules, "say_refused", said), mock.patch("kiasecut.ui.inplace.ask_name", lambda *_a, **_k: ("n", True)), \
                mock.patch.object(QDialog, "exec", nothing), mock.patch.object(QMessageBox, "exec", nothing), \
                mock.patch.object(QDialog, "open", nothing), mock.patch.object(QDialog, "show", nothing), \
                mock.patch.object(QFileDialog, "getOpenFileName", lambda *_a, **_k: ("", "")), \
                mock.patch.object(QFileDialog, "getOpenFileNames", lambda *_a, **_k: ([], "")), \
                mock.patch.object(QFileDialog, "getSaveFileName", lambda *_a, **_k: ("", "")), \
                mock.patch.object(QFileDialog, "getExistingDirectory", lambda *_a, **_k: ""), \
                mock.patch.object(QInputDialog, "getText", lambda *_a, **_k: ("n", True)), \
                mock.patch.object(QInputDialog, "getInt", lambda *_a, **_k: (1, False)), \
                mock.patch.object(QMessageBox, "warning", nothing), mock.patch.object(QMessageBox, "information", nothing), \
                mock.patch.object(QMessageBox, "question", nothing), mock.patch.object(QMessageBox, "critical", nothing), \
                mock.patch.object(type(win), "open_wiki", nothing), mock.patch.object(type(win), "show_project_manager", nothing):
            for a in self.menu_items(win):
                win.open_in_tab("plain")                                       # (自己做縮圖 opens another)
                win.timeline.set_selection({cid}, cid)
                said.reset_mock()
                was, steps = now(), len(win.history.undo_stack)
                a.trigger()
                if now() != was:
                    changed.add(a.text())
                if said.called:
                    refused.add(a.text())
                while len(win.history.undo_stack) > steps:
                    win.do_undo()
                for w in APP.topLevelWidgets():                                # (a tool's own window: 調色盤)
                    if w is not win and w.isVisible():
                        w.close()
        return changed, refused

    def test_nothing_in_the_menus_changes_it(self):
        win = self.window()
        win.open_in_tab("plain")
        self.go_to(win, 60)
        win.timeline.set_selection({"a1"}, "a1")
        win.do_copy()
        changes, refused = self.sweep(win, "a1")                               # (on the 剪輯 page: what there is to refuse)
        self.assertEqual(refused, set())
        self.assertGreater(len(changes), 12)
        win.set_page(DRAW)
        changed, refused = self.sweep(win, "a1")
        self.assertEqual(changed, set())
        self.assertEqual(changes - refused, set())

    def test_the_panels_and_the_preview_change_nothing(self):
        win = self.window()
        win.set_page(DRAW)
        win.open_in_tab("plain")
        win.timeline.set_selection({"a1"}, "a1")
        run_for()
        was = json.dumps(win.container()["tracks"], sort_keys=True, default=str)
        for what, do in (("inspector", lambda: win.inspector.paramEdited.emit(["a1"], "transform", "x", 0.5)),
                         ("preview", lambda: win.on_preview_params("a1", "transform", {"x": 0.25})),
                         ("effect", lambda: win.on_filter_dropped("blur", "a1", "", 0)),
                         ("drop on the preview", lambda: win.preview_drop([self.shape()], [], 0, 0, "")),
                         ("a picture used in it deleted", lambda: win.apply_root("刪除複合片段", lambda r: edit.delete_compound(r, "still", force=True)))):
            with self.subTest(what), mock.patch.object(win.page_rules, "say_refused", wraps=win.page_rules.say_refused) as said:
                do()
                self.assertTrue(said.called)
                self.assertEqual(json.dumps(win.container()["tracks"], sort_keys=True, default=str), was)
                self.assertEqual(win.history.undo_stack, [])

    def test_nothing_is_asked_or_imported_for_nothing(self):
        win = self.window()
        win.add_marker(0)
        mark = edit.markers_of(win.view())[0]["id"]
        win.set_page(DRAW)
        with mock.patch("kiasecut.ui.inplace.ask_name") as ask, mock.patch.object(win, "drop_files") as files:
            win.on_clip_action("rename", "u1")
            win.on_track_action("rename", "t1")
            win.on_marker_action("rename", mark)
            win.timeline.set_selection({"u1"}, "u1")
            win.layers.list.setFocus()
            win.do_rename()
            win.preview_drop([], ["/somewhere/a.png"], 0, 0, "")
        ask.assert_not_called()
        files.assert_not_called()

    def test_a_value_typed_is_taken_back(self):
        win = self.window()
        win.set_page(DRAW)
        win.open_in_tab("plain")
        win.timeline.set_selection({"a1"}, "a1")
        run_for()
        box = win.inspector.widgets["content"]
        box.setFocus()
        box.setPlainText("typed")
        win.settle()
        self.assertEqual(edit.find(win.container(), "a1")[1]["text"]["content"], "a1")
        self.assertEqual(box.toPlainText(), "a1")

    def test_a_value_typed_before_is_kept(self):
        win = self.window()
        win.open_in_tab("plain")
        win.timeline.set_selection({"a1"}, "a1")
        run_for()
        win.inspector.widgets["content"].setPlainText("typed")                       # (not an edit yet when the page is changed)
        win.set_page(DRAW)
        self.assertEqual(edit.find(win.container(), "a1")[1]["text"]["content"], "typed")

    def test_what_is_no_edit_of_it_goes_through(self):
        win = self.window()
        win.set_page(DRAW)
        with mock.patch.object(win.page_rules, "say_refused") as said:
            win.apply_root("新增靜態複合片段", lambda root: root["compounds"].update(more=compound("more", [], FRAME, static=True)))
            win.apply_root("新資料夾", edit.add_compound_folder, "f", None)
            win.open_in_tab("plain")
            win.apply_root("重新命名複合片段", edit.rename_compound, "plain", "its name is not its content")
            win.apply_root("重新命名複合片段", edit.rename_compound, "still", "another")
            win.do_undo()
            win.do_redo()
        said.assert_not_called()
        self.assertIn("more", win.proj["compounds"])
        self.assertEqual(win.proj["compounds"]["still"]["name"], "another")
        win.open_in_tab("still")                                               # (a picture: edited as ever)
        win.apply("刪除", edit.delete, "b1")
        self.assertEqual([c["id"] for t in win.container()["tracks"] for c in t["clips"]], ["b2"])
        win.open_in_tab(win.proj["active_timeline"])
        win.do_undo()                                                          # (an undo is no edit, wherever it was made)
        self.assertEqual(len(win.proj["compounds"]["still"]["tracks"]), 2)

    def test_a_components_parameters_can_be_changed(self):
        win = self.window()
        win.set_page(DRAW)
        win.open_in_tab("comp")
        run_for()
        with mock.patch.object(win.page_rules, "say_refused") as said, \
                mock.patch("kiasecut.ui.window_numbers.QInputDialog.getText", lambda *_a, **_k: ("p", True)):
            win.layers.paramAdd.emit("text")
            pid = win.proj["compounds"]["comp"]["params"][0]["id"]
            win.page_rules.allow(win.layer_param_bind)(pid, "content", ["d1"])
            self.assertTrue(components.bound(win.container()))
            win.layers.paramUnbind.emit([(cid, prop) for cid, got in components.bound(win.container()).items() for _p, prop in got])
            self.assertFalse(components.bound(win.container()))
            win.layers.paramAction.emit("delete", pid)
        said.assert_not_called()
        self.assertEqual(win.proj["compounds"]["comp"]["params"], [])
        self.assertFalse(win.page_rules.letting)

    def test_work_begun_before_still_comes_in(self):
        win = self.window()
        win.open_in_tab("plain")
        then = json.loads(json.dumps(edit.find(win.container(), "a1")[1]))
        win.set_page(DRAW)
        done, _why = backtoclip.put(win, "plain", then, "防手震", lambda level: edit.set_param(level, "a1", "transform", "x", 0.5) or True, "", "")
        self.assertTrue(done)
        self.assertEqual(edit.find(win.container(), "a1")[1]["transform"]["x"], 0.5)
        then = json.loads(json.dumps(edit.find(win.container(), "a1")[1]))
        backtoclip.put(win, "plain", then, "名稱", lambda level: edit.rename_clip(level, "a1", "renamed") or True, "", "")
        self.assertIn("renamed", [win.layers.list.item(i).data(NAME) for i in range(3)])      # (the list, at once)

    def timed(self, win):
        return [c["id"] for t in win.proj["compounds"]["plain"]["tracks"] for c in t["clips"]]

    def begin(self):
        """The window on the 剪輯 page in the plain compound. What it is asked to do behind it (run_task) waits for finish()."""
        win = self.window()
        win.open_in_tab("plain")
        self.held = threading.Event()
        self.addCleanup(self.held.set)
        real = MainWindow.run_task

        def run_task(w, what, fn, *more):
            return real(w, what, lambda progress, held=self.held: (held.wait(60), fn(progress))[1], *more)
        for name, new in (("run_task", run_task), ("ensure_project", lambda _s: True)):
            p = mock.patch.object(MainWindow, name, new)
            p.start()
            self.addCleanup(p.stop)
        return win

    def finish(self):
        self.held.set()
        self.assertTrue(until(lambda: not WindowTest.win.tasks))

    def picture(self, name="a.png"):
        where = tempfile.mkdtemp(dir=HOME)
        path = os.path.join(where, name)
        im = QImage(20, 10, QImage.Format_ARGB32)
        im.fill(QColor("red"))
        im.save(path)
        return path

    # -- begun on the 剪輯 page, done on the 製圖 page ----------------------------------------------------
    def test_files_being_imported_still_go_in(self):
        for page, elsewhere in ((DRAW, None), (DRAW, "still"), (DRAW, "timeline"), (EDIT, None)):
            with self.subTest(page=page, elsewhere=elsewhere):
                win = self.begin()
                had, others = len(self.timed(win)), json.dumps(win.proj["compounds"]["still"], default=str)
                win.drop_files([self.picture()], None, ("", 0, False))
                win.set_page(page)
                if elsewhere:                                                  # (and something else opened meanwhile: not into that)
                    win.open_in_tab(win.proj["active_timeline"] if elsewhere == "timeline" else elsewhere)
                self.finish()
                self.assertEqual(len(self.timed(win)), had + 1)
                if page == DRAW and elsewhere is None:                         # (and the list has it at once)
                    self.assertEqual(sorted(self.rows(win)), sorted(self.timed(win)))
                self.assertEqual(json.dumps(win.proj["compounds"]["still"], default=str), others)
                self.assertEqual([c["id"] for c in win.proj["tracks"][1]["clips"]], ["u1", "u2", "u3", "u4"])

    def test_a_drop_on_the_picture_moves_nothing_of_another_level(self):
        win = self.begin()
        win.preview_drop([], [self.picture()], 0.5, 0.5, "")
        win.set_page(DRAW)
        win.open_in_tab(win.proj["active_timeline"])
        self.finish()
        self.assertEqual([c["transform"]["x"] for c in win.proj["tracks"][1]["clips"]], [0.0] * 4)

    def test_where_they_were_to_go_is_gone(self):
        win = self.begin()
        path = self.picture()
        win.drop_files([path], None, ("", 0, False))
        win.open_in_tab(win.proj["active_timeline"])
        win.apply_root("刪除複合片段", lambda root: edit.delete_compound(root, "plain", force=True))
        clips = [c["id"] for t in win.proj["tracks"] for c in t["clips"]]
        self.finish()
        self.assertEqual([c["id"] for t in win.proj["tracks"] for c in t["clips"]], clips)
        self.assertIn(os.path.basename(path), json.dumps(win.proj["library"]["items"], default=str))    # (kept in the project's media, at least)

    def test_words_in_a_field_can_be_cut(self):
        win = self.window()
        win.set_page(DRAW)
        with mock.patch.object(win, "_typing_widget") as field, mock.patch.object(win.page_rules, "say_refused") as said:
            win.do_copy(cut=True)
        field.return_value.cut.assert_called_once()
        said.assert_not_called()

    def test_a_model_being_read_still_goes_in(self):
        win = self.begin()
        had = len(self.timed(win))
        with mock.patch("kiasecut.models.convert", return_value=("/x/m.kmodel", [1.0, 1.0, 1.0])):
            win.import_models(["/x/m.obj"], "", 0)
            win.set_page(DRAW)
            self.finish()
        self.assertEqual(len(self.timed(win)), had + 1)

    def test_a_raw_photo_being_developed_still_goes_in(self):
        win = self.begin()
        path = os.path.join(tempfile.mkdtemp(dir=HOME), "a.dng")
        with open(path, "wb"):
            pass
        clip = edit.find(win.container(), "a1")[1]
        clip.update(type="image", media={"path": path, "width": 20, "height": 10, "raw": {"source": path, "settings": {}}})
        new = {"path": path + "2", "width": 20, "height": 10, "raw": {"source": path, "settings": {"exposure": 1}}}
        with mock.patch("kiasecut.raw.available", return_value=True), mock.patch("kiasecut.raw.media_of", return_value=new), \
                mock.patch("kiasecut.ui.raw_dialog.RawDialog"), mock.patch("kiasecut.ui.closedwindows.answer", return_value={"exposure": 1}):
            win.develop_raw("a1")
            win.set_page(DRAW)
            self.finish()
        self.assertEqual(edit.find(win.proj["compounds"]["plain"], "a1")[1]["media"]["path"], path + "2")

    def test_a_recording_still_goes_in(self):
        win = self.begin()
        win.proj["compounds"]["plain"]["tracks"].insert(0, {"id": "rec", "kind": "audio", "name": "A", "clips": []})
        r = win.record
        wav = os.path.join(tempfile.mkdtemp(dir=HOME), "r.wav")
        with wave.open(wav, "wb") as fh:
            fh.setparams((1, 2, 8000, 0, "NONE", ""))
            fh.writeframes(bytes(32000))
        r.start_us, r.proj, r.loop = 0, win.proj, None
        win.set_page(DRAW)
        with mock.patch.object(r.rec, "stop", return_value=[("rec", wav, 2 * S)]):
            r.stop()
        self.assertEqual([c["duration_us"] for c in win.proj["compounds"]["plain"]["tracks"][0]["clips"]], [2 * S])

    def test_what_is_worked_out_behind_the_window_still_goes_in(self):
        win = self.begin()
        win.set_page(DRAW)
        win.auto_subtitles.put("plain", [(0, S, "words")], None)
        self.assertEqual(len(self.timed(win)), 4)
        win.replace_fonts({"": "/f.ttf"})
        with mock.patch.object(win.page_rules, "say_refused") as said, mock.patch("kiasecut.edit.replace_fonts") as fonts:
            fonts.side_effect = lambda root, _swaps: edit.set_param(root["compounds"]["plain"], "a1", "transform", "x", 0.5) or 1
            win.replace_fonts({"a": "b"})
            plan = mock.MagicMock(up=[1], kept=[])
            plan.__bool__.return_value = True
            plan.apply.side_effect = lambda: edit.set_param(win.proj["compounds"]["plain"], "a1", "transform", "y", 0.5)
            with mock.patch("kiasecut.upright.waiting", return_value=True), mock.patch("kiasecut.upright.plan", return_value=plan):
                win.uprights.found()
        said.assert_not_called()
        tf = edit.find(win.proj["compounds"]["plain"], "a1")[1]["transform"]
        self.assertEqual((tf["x"], tf["y"]), (0.5, 0.5))

    def test_a_subject_being_cut_out_still_goes_in(self):
        win = self.begin()
        path = self.picture()
        edit.find(win.container(), "a1")[1].update(type="image", media={"path": path, "width": 20, "height": 10})
        win.timeline.set_selection({"a1"}, "a1")
        with mock.patch("kiasecut.ui.main_window.matting_dialog.MattingDialog") as dlg, mock.patch("kiasecut.edit.set_mask_cut") as cut:
            cut.side_effect = lambda level, cid, *_a: edit.set_param(level, cid, "transform", "x", 0.5) or True
            win.do_ai_cut()
            win.set_page(DRAW)
            dlg.return_value.cutReady.connect.call_args[0][0]({"mode": "frame", "paths": [], "t_us": 0, "feather": 0})
        self.assertEqual(edit.find(win.container(), "a1")[1]["transform"]["x"], 0.5)

    def press(self, win, x, y, kind=QEvent.MouseButtonPress):
        pv = win.preview
        r = pv._rect()
        at = QPointF(r.x() + x * r.width(), r.y() + y * r.height())
        e = QMouseEvent(kind, at, at, Qt.LeftButton, Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton, Qt.NoModifier)
        (pv.mousePressEvent if kind == QEvent.MouseButtonPress else pv.mouseReleaseEvent)(e)

    def drawing(self, win, *points):
        self.assertTrue(win.preview.pen_begin())
        for x, y in points or ((0.2, 0.2), (0.8, 0.2), (0.8, 0.8)):
            self.press(win, x, y)
            self.press(win, x, y, QEvent.MouseButtonRelease)

    def drawn(self, win):
        """Where there are drawn paths: {the compound's id: how many points each has}."""
        out = {}
        for kid, comp in win.proj["compounds"].items():
            for t in comp["tracks"] if kid != win.proj["active_timeline"] else win.proj["tracks"]:
                for c in t["clips"]:
                    if (c.get("asset") or {}).get("family") == "path":
                        out.setdefault(kid, []).append(len(c["asset"]["paths"][0]["nodes"]))
        return out

    def test_a_path_half_drawn_is_put_in_where_it_was_drawn(self):
        """Whatever ends it: it goes into the level it was begun in, or it is said that it is not kept."""
        def back(win):
            win.leave_compound()

        def esc(win):
            win.preview.pen_key(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))()

        def another_page(win):
            win.set_page(EDIT if win.retouch_open else DRAW)
            self.assertIsNotNone(win.preview.pen)                              # (it goes on)
            esc(win)

        def another_tab(win):
            win.open_in_tab("comp")

        def tab_closed(win):
            win.close_timeline(win.current_tab())

        def another_project(win):
            with mock.patch("kiasecut.ui.window_project.QMessageBox.question", return_value=QMessageBox.Discard) as asked, \
                    mock.patch("kiasecut.ui.closedwindows.answer", return_value=None):
                win.new_project()                                              # (given up in its window: the project is still open)
            asked.assert_called_once()                                         # (the path is a change that is not saved)

        def exported(win):
            with mock.patch.object(win, "export_despite_missing", return_value=False):
                win.export()

        for page, ref, scene in ((DRAW, "still", True), (DRAW, "still", False), (EDIT, "plain", False), (EDIT, "still", True)):
            for end in (back, esc, another_page, another_tab, tab_closed, another_project, exported):
                if scene and end is tab_closed:
                    continue                                                   # (not in a tab of its own)
                with self.subTest(page=page, ref=ref, scene=scene, end=end.__name__):
                    win = self.begin()
                    win.open_in_tab(win.proj["active_timeline"] if scene else ref)
                    win.set_page(page)
                    if scene:                                                  # (gone into from the timeline, as 3D 視角 does)
                        win.enter_scene(edit.find(win.container(), "u2")[1])
                    self.assertEqual(win.level_key(), ref)
                    win.set_page(page)
                    self.drawing(win)
                    with mock.patch.object(win.page_rules, "say_refused") as said:
                        end(win)
                    said.assert_not_called()
                    self.assertIsNone(win.preview.pen)
                    self.assertEqual(self.drawn(win), {ref: [3]})

    def test_a_path_whose_level_goes_is_not_kept_and_that_is_said(self):
        def undone(win):
            win.do_undo()

        def deleted(win):
            win.apply_root("刪除", lambda root: edit.delete_compound(root, "fresh", force=True))

        def project_replaced(win):
            win.dirty = False
            win.set_project(make())

        def closed(win):
            with mock.patch.object(win, "maybe_save", return_value=True):
                win.close_project()

        for page in (EDIT, DRAW):
            for gone in (undone, deleted, project_replaced, closed):
                with self.subTest(page=page, gone=gone.__name__):
                    win = self.begin()
                    win.open_in_tab(win.proj["active_timeline"])
                    win.apply_root("新增", lambda root: root["compounds"].update(
                        fresh=dict(json.loads(json.dumps(root["compounds"]["still"], default=str)), name="fresh")))
                    win.open_in_tab("fresh")
                    win.set_page(page)
                    self.drawing(win)
                    bar = win.statusBar()
                    with mock.patch.object(bar, "showMessage", wraps=bar.showMessage) as said:
                        gone(win)
                    self.assertIsNone(win.preview.pen)
                    self.assertTrue(any("沒有留下" in c.args[0] for c in said.call_args_list), said.call_args_list)
                    if win.proj:
                        self.assertEqual(self.drawn(win), {})

    def test_a_path_is_put_in_before_a_picture_is_gone_into(self):
        win = self.begin()
        tl = win.proj["active_timeline"]
        win.open_in_tab(tl)
        self.drawing(win)
        win.enter_scene(edit.find(win.container(), "u2")[1])
        self.assertIsNone(win.preview.pen)
        self.assertEqual((win.level_key(), self.drawn(win)), ("still", {tl: [3]}))

    def test_a_path_never_goes_into_another_level(self):
        """Even where the level changes without a word to the pen."""
        win = self.begin()
        self.drawing(win)
        with mock.patch.object(win.page_rules, "leaving"):
            win.open_in_tab("still")
        win.preview._pen_finish()
        self.assertEqual(self.drawn(win), {})

    def test_a_tool_that_is_only_chosen_stays(self):
        win = self.begin()
        win.preview.shape_begin("shape.rect")
        self.press(win, 0.2, 0.2)                                              # (begun, and given up)
        win.preview.shape_end()
        win.open_in_tab("still")
        self.assertTrue(win.preview.pen_begin())
        win.apply("改名", lambda level: edit.find(level, "b1")[1].update(name="other"))
        self.assertIsNotNone(win.preview.pen)
        win.preview.pen_end()

    def test_an_undo_that_keeps_the_level_keeps_the_path(self):
        win = self.begin()
        win.set_page(DRAW)
        win.open_in_tab("still")
        win.apply("改名", lambda level: edit.find(level, "b1")[1].update(name="other"))
        self.drawing(win)
        win.do_undo()
        self.assertEqual(len(win.preview.pen["paths"][0]["nodes"]), 3)
        win.preview._pen_finish()
        self.assertEqual(self.drawn(win), {"still": [3]})

    def test_a_stroke_or_shape_being_drawn_does_not_go_into_another_level(self):
        for tool in ("shape", "pencil"):
            with self.subTest(tool=tool):
                win = self.begin()
                win.set_page(DRAW)
                win.open_in_tab("still")
                clips = {k: len([1 for t in c["tracks"] for _ in t["clips"]]) for k, c in win.proj["compounds"].items()}
                pv = win.preview
                pv.shape_begin("shape.rect") if tool == "shape" else pv.pencil_begin()
                self.press(win, 0.2, 0.2)
                bar = win.statusBar()
                with mock.patch.object(bar, "showMessage", wraps=bar.showMessage) as said:
                    win.open_in_tab("stillcomp")
                self.assertIsNone(pv.shape_tool["a"] if tool == "shape" else pv.pencil["pts"])      # (nothing half drawn is shown there)
                self.press(win, 0.8, 0.8, QEvent.MouseButtonRelease)
                pv.shape_end()
                pv.pencil_end()
                self.assertEqual({k: len([1 for t in c["tracks"] for _ in t["clips"]]) for k, c in win.proj["compounds"].items()}, clips)
                self.assertTrue(any("沒有留下" in c.args[0] for c in said.call_args_list), said.call_args_list)

    def test_a_drawing_tool_begins_nothing(self):
        for ref, may in (("plain", False), ("still", True)):
            for tool in ("shape", "pencil", "pen"):
                with self.subTest(ref=ref, tool=tool):
                    win = self.begin()
                    win.set_page(DRAW)
                    win.open_in_tab(ref)
                    pv = win.preview
                    pv.set_scene(win.preview_view(), 0, None)
                    {"shape": lambda: pv.shape_begin("shape.rect"), "pencil": pv.pencil_begin, "pen": pv.pen_begin}[tool]()
                    with mock.patch.object(win.page_rules, "say_refused") as said:
                        self.press(win, 0.3, 0.3)
                    self.assertEqual(said.called, not may)                     # (as the button goes down, not once it is drawn)
                    begun = {"shape": lambda: pv.shape_tool["a"], "pencil": lambda: pv.pencil["pts"],
                             "pen": lambda: pv.pen["paths"][0]["nodes"] or pv.pen["drag"]}[tool]()
                    self.assertEqual(bool(begun), may)
                    self.press(win, 0.3, 0.3, QEvent.MouseButtonRelease)
                    pv.shape_end()
                    pv.pencil_end()
                    if pv.pen is not None:
                        pv.pen_end()

    # -- refused before anything is written ---------------------------------------------------------------
    def test_nothing_is_written_for_what_is_refused(self):
        win = self.begin()
        path = self.picture()
        win.set_page(DRAW)
        where = win.asset_media_dir()
        there = lambda: sorted(os.path.join(d, f) for top in (HOME, where) for d, _s, fs in os.walk(top) for f in fs)
        kept = lambda: (there(), json.dumps(win.proj, default=str, sort_keys=True), win.dirty, len(win.history.undo_stack), str(win.clipboard))
        image = QImage(path)
        shape = userlib.save_shape(tempfile.mkdtemp(dir=HOME), "s", assets.path_params([{"nodes": [[0] * 6, [90] * 6], "closed": False}], "#ffffff")[0])
        self.held.set()
        win.dirty = False
        win.clipboard = "what was copied"
        win.timeline.set_selection({"a1"}, "a1")
        ask = mock.Mock(return_value=("vector", True))
        win.raise_()
        win.activateWindow()
        self.assertTrue(until(win.isActiveWindow))
        win.layers.list.setFocus()                                             # (not a box where words are typed: they are cut there)
        for what, do in (("a picture", lambda: win.paste_outside("image", image)), ("files", lambda: win.paste_outside("files", [path])),
                         ("a drawing", lambda: win.paste_vector("<svg/>")), ("a drawing or its words", lambda: win.paste_svg("<svg/>", "text", "<svg/>")),
                         ("from KiaseDesign", lambda: win.paste_design({})), ("cut", lambda: win.do_copy(cut=True)),
                         ("files dropped", lambda: win.drop_files([path], None, ("", 0, False))),
                         ("a model", lambda: win.import_models(["/x/m.obj"], "", 0)), ("a shape", lambda: win.place_asset(self.shape(), "", 0)),
                         ("a shape drawn", lambda: win.on_shape_drawn("shape.rect", QRectF(0, 0, 9, 9))),
                         ("a path", lambda: win.add_path_clip([{"nodes": [[0] * 6, [9] * 6], "closed": False}], "x")),
                         ("a visualizer", lambda: win.add_visualizer("wave")), ("media replaced", lambda: win.replace_source(self.shape(), "a1")),
                         ("a transition", lambda: win.on_transition_dropped("builtin:fade", "a1")),
                         ("a group's lane", lambda: win.group_drop([], [path], "g", "", 0)),
                         ("a compound of the Library", lambda: win.place_library_compound(path, "", 0)),
                         ("A and B back", lambda: win.on_clip_action("summon:a", "a1")),
                         ("a shape of the Library", lambda: win.place_library_shape(shape)),
                         ("dropped on the nodes", lambda: win.on_node_media("", [assets.TEST_PREFIX + "x"], [path], 0, 0)),
                         ("files for the timeline", lambda: win.import_files([path], None, ("", 0, False))),
                         ("a RAW photo", lambda: win.develop_raw("a1")), ("a recording", lambda: win.record.start())):
            with self.subTest(what), self.still(win), mock.patch.object(win, "ask_paste_svg", ask), \
                    mock.patch.object(win.page_rules, "say_refused", wraps=win.page_rules.say_refused) as said:
                win.timeline.set_selection({"a1"}, "a1")
                self.quiet(win)                                                # (the window's own work, begun as it was activated)
                was = kept()
                do()
                self.assertTrue(said.called)
                self.assertEqual([t.what for _th, t in win.tasks], [])
                self.quiet(win)
                self.assertEqual(kept(), was)
                self.assertEqual((win.group_drop_at, win.added_watch), (None, None))
        ask.assert_not_called()
        with mock.patch.object(win, "design_links") as links, mock.patch("kiasecut.ui.window_media.kdesign.is_file", return_value=True), \
                mock.patch("kiasecut.ui.window_media.features.has_design", return_value=True):
            win.drop_files([path], None, ("", 0, False))                       # (a KiaseDesign file: read, and its artboards asked about)
        links.assert_not_called()

    def test_a_global_parameter_is_the_projects(self):
        win = self.window()
        rid = win.apply_root("新增全局參數", edit.add_rack_param, "amount", 0.5)["id"]
        win.open_in_tab("plain")
        win.apply("表達式", lambda level: edit.find(level, "a1")[1].update(expr={"transform.x": "amount * 2"}))
        win.set_page(DRAW)
        with mock.patch("kiasecut.ui.window_numbers.QInputDialog.getText", lambda *_a, **_k: ("other", True)), \
                mock.patch.object(win.page_rules, "say_refused") as said:
            win.rack_panel.action.emit(rid, "rename", None)
        said.assert_not_called()
        self.assertEqual(win.proj["rack"][0]["name"], "other")
        self.assertIn("other", edit.find(win.container(), "a1")[1]["expr"]["transform.x"])

    def test_the_list_is_gone_through_only_when_a_clip_changed(self):
        win = self.window()
        rid = win.apply_root("新增全局參數", edit.add_rack_param, "amount", 0.5)["id"]
        win.open_in_tab("plain")
        win.apply("名稱", edit.rename_clip, "a1", "one")
        counts = {}
        for page in (EDIT, DRAW):
            win.set_page(page)
            run_for()
            with mock.patch.object(LayerPanel, "_item_of", side_effect=LayerPanel._item_of) as rows, \
                    mock.patch.object(type(win.history.store), "scan", autospec=True, side_effect=type(win.history.store).scan) as reads:
                for v in (0.6, 0.7, 0.8):
                    win.rack_panel.action.emit(rid, "value", v)
                win.timeline.set_selection({"a2"}, "a2")
                counts[page] = rows.call_count, reads.call_count
                if page == DRAW:
                    self.assertEqual(rows.call_count, 0)
                    for _ in range(4):                                         # (the three values, then the name)
                        win.do_undo()
                    self.assertEqual(rows.call_count, 3)                       # (one time through its three layers)
        self.assertEqual(counts[DRAW], counts[EDIT])                           # (nor are the clips read more often than on the 剪輯 page)

    def test_a_layer_of_a_trimmed_group_is_dimmed_by_its_groups_time(self):
        p = make()
        inner = compound("g", [text("g1", S), dict(text("g2", 2 * S), start_us=2 * S)], 4 * S, canvas="parent")
        p["compounds"]["g"] = inner
        p["tracks"][1]["clips"].append({"id": "grp", "type": "group", "name": "g", "start_us": 20 * S, "duration_us": 2 * S,
                                        "source_start_us": S, "compound_id": "g",
                                        "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}})
        p["duration_us"] = 24 * S
        win = self.window(project.link(p))
        win.set_page(DRAW)
        win.layers.opened.add("grp")
        win.layers.set_layers(win.container(), set(), None)
        there = {}
        for t in (0, 20 * S, 20 * S + S // 2, 21 * S, 21 * S + S // 2, 22 * S):       # (from its second second on: g1 is over, g2 from 21 s)
            win.layers.set_time(t)
            there[t] = [e[0]["id"] for e, on in zip(win.layers._entries, win.layers._there) if on and e[0]["id"] in ("g1", "g2", "grp")]
        self.assertEqual(there, {0: [], 20 * S: ["grp"], 20 * S + S // 2: ["grp"], 21 * S: ["grp", "g2"], 21 * S + S // 2: ["grp", "g2"], 22 * S: []})

    def test_the_word_shows_and_goes(self):
        win = self.window()
        win.set_page(DRAW)
        run_for()
        win.page_rules.words.clear()
        win.timeline.set_selection({"u1"}, "u1")
        win.do_delete()
        word = win.page_rules.words[win.layers.list]
        self.assertTrue(word.isVisible())
        self.assertEqual((word.word, word.size()), ("只讀", win.layers.list.size()))
        self.assertTrue(word.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(win.timeline.selected_ids, {"u1"})
        self.assertTrue(until(lambda: word.level < 1.0))
        win.do_delete()                                                        # (again: whole again)
        self.assertEqual(word.level, 1.0)
        self.assertTrue(until(lambda: not word.isVisible()))

    def test_layers_are_dimmed_by_the_playhead(self):
        win = self.window()
        win.set_page(DRAW)
        run_for()
        lp, made = win.layers, []
        bright = lambda: [lp.list.item(i).data(ROLE) for i in range(lp.list.count()) if lp.row_of(lp.list.item(i)).plain]
        self.assertEqual(bright(), ["u1"])
        for frame, there in ((160, ["u2"]), (280, []), (310, ["u3"]), (0, ["u1"])):
            self.go_to(win, frame)
            self.assertTrue(until(lambda: bright() == there), (frame, bright()))
        rows = [lp.list.itemWidget(lp.list.item(i)) for i in range(lp.list.count())]
        looked = mock.MagicMock(wraps=lp._spans)
        looked.__getitem__.side_effect = lp._spans.__getitem__
        with mock.patch.object(lp, "_spans", looked), \
                mock.patch.object(LayerRow, "show_there", autospec=True, side_effect=lambda row, *_a: made.append(rows.index(row))):
            for frame in range(0, 200):
                win.after_frame(None, frame)
        self.assertEqual(made, [0, 1])                                         # (u1 went at 120, u2 came at 150: nothing at the other frames)
        self.assertLess(looked.__getitem__.call_count, 10)                     # (nor is any layer looked at)
        self.assertEqual(rows, [lp.list.itemWidget(lp.list.item(i)) for i in range(lp.list.count())])

    def test_the_blank_tab_offers_pictures_only(self):
        win = self.window()
        listed = lambda: [win.blank_list.item(i).data(Qt.UserRole) for i in range(win.blank_list.count())]
        win.add_blank_tab()
        self.assertEqual(set(listed()), {win.proj["active_timeline"], "plain", "still", "comp", "stillcomp"})
        win.set_page(DRAW)
        self.assertEqual(set(listed()), {"still", "stillcomp"})
        win.set_page(EDIT)
        self.assertEqual(len(listed()), 5)

    def test_a_layer_picked_there_shows_its_properties(self):
        win = self.window()
        win.set_page(DRAW)
        win.open_in_tab("plain")
        run_for()
        lst = win.layers.list
        QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, lst.visualItemRect(lst.item(1)).center())
        run_for()
        self.assertEqual(win.timeline.selected_ids, {"a2"})
        self.assertEqual(win.inspector.clip_ids, ["a2"])
        win.timeline.set_selection({"a1"}, "a1")                               # (and the other way round, the list as it is)
        self.assertEqual([it.data(ROLE) for it in lst.selectedItems()], ["a1"])

    def test_the_list_follows_an_edit(self):
        win = self.window()
        win.apply("刪除", lambda level: edit.delete(level, "u1"))
        win.set_page(DRAW)
        run_for()
        self.assertEqual(self.rows(win), ["u2", "u3", "u4"])
        win.do_undo()
        self.assertEqual(self.rows(win), ["u1", "u2", "u3", "u4"])

    def test_a_components_parameters_are_beside_its_layers(self):
        win = self.window()
        win.set_page(DRAW)
        for ref, shown in (("comp", True), ("plain", False), ("stillcomp", True), ("still", False)):
            win.open_in_tab(ref)
            run_for()
            self.assertEqual(win.layers.params_box.isVisible(), shown, ref)


class TableTests(WindowTest):
    """Every page with every kind of thing open: what is there and what is not."""
    PANELS = {EDIT: {"library", "assets", "vfx", "compounds", "transitions", "soundlib", "preview", "inspector", "effects", "mask", "beats",
                     "subtitles", "curves", "rack", "timeline", "nodes", "keysheet", "subtitle_list"},
              DRAW: {"assets", "library", "vfx", "compounds", "tools", "preview", "nodes", "inspector", "effects", "mask", "rack", "layers"}}
    # what is open at the end, and what shows then: the timeline, the layers (in the 時間線 panel's place / in their own / to look at only),
    # a component's parameters
    TABLE = {
        (EDIT, "timeline"): ("timeline", {"timeline"}),
        (EDIT, "plain"): ("plain", {"timeline"}),
        (EDIT, "still"): ("still", {"layers in the timeline's place"}),
        (EDIT, "comp"): ("comp", {"timeline", "parameters"}),
        (EDIT, "stillcomp"): ("stillcomp", {"layers in the timeline's place", "parameters"}),
        (SOUND, "timeline"): ("timeline", {"timeline", "mixer"}),
        (SOUND, "plain"): ("plain", {"timeline", "mixer"}),
        (SOUND, "still"): ("timeline", {"timeline", "mixer"}),
        (SOUND, "comp"): ("comp", {"timeline", "mixer"}),
        (SOUND, "stillcomp"): ("timeline", {"timeline", "mixer"}),
        (DRAW, "timeline"): ("timeline", {"layers panel", "read only"}),
        (DRAW, "plain"): ("plain", {"layers panel", "read only"}),
        (DRAW, "still"): ("still", {"layers panel"}),
        (DRAW, "comp"): ("comp", {"layers panel", "read only", "parameters"}),
        (DRAW, "stillcomp"): ("stillcomp", {"layers panel", "parameters"}),
    }

    def shown(self, win):
        lp = win.layers
        out = set()
        if win.timeline.isVisible():
            out.add("timeline")
        if win.audio_page_open():
            return out | {"mixer"}                        # (it lies over the editor's panels: none of them is seen)
        if lp.list.isVisible():
            out.add("layers panel" if lp.parent() is win.layers_dock else "layers in the timeline's place")
            if lp.read_only:
                out.add("read only")
        if win.tl_params.isVisible() or lp.params_box.isVisible():
            out.add("parameters")
        return out

    def test_the_fifteen(self):
        self.assertEqual(len(self.TABLE), 15)
        for page_first in (True, False):
            win = self.window()
            tl = win.proj["active_timeline"]
            for (page, ref), (opened, shown) in self.TABLE.items():
                if page_first and page == SOUND and ref.startswith("still"):
                    continue                              # (opened there it goes to the 製圖 page: SoundPageTests)
                with self.subTest(page=page, ref=ref, page_first=page_first):
                    win.page_tabs.setCurrentIndex(EDIT)
                    win.open_in_tab(tl)
                    ident = tl if ref == "timeline" else ref
                    if page_first:
                        win.page_tabs.setCurrentIndex(page)
                        win.open_in_tab(ident)
                    else:
                        win.open_in_tab(ident)
                        win.page_tabs.setCurrentIndex(page)
                    run_for()
                    self.assertEqual(win.page_tabs.currentIndex(), page)
                    self.assertEqual(win.open_kid() or "timeline", opened)
                    self.assertEqual(self.shown(win), shown)
                    if page != SOUND:
                        self.assertEqual(set(win.panels.layout.keys()), self.PANELS[page])
                    self.assertEqual(win.compounds.pictures_only, page == DRAW)


if __name__ == "__main__":
    unittest.main()
