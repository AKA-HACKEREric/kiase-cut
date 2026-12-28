"""The panels follow the page (剪輯 / 聲音 / 製圖), not the kind of compound that is open: page_rules.py, in a real window."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from kiasecut import edit, layouts, project  # noqa: E402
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
    def window(self, proj=None):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1600, 950)
        win.show()
        win.set_project(proj or make())
        run_for(0.3)
        return win


    def go_to(self, win, frame):
        self.assertTrue(until(lambda: win.length > frame))
        win.seek(frame)
        self.assertTrue(until(lambda: win.pos == frame))

    def open_still(self, win, kid):
        """Open it and wait until the player has it (one frame long): what comes from the player later is of what is opened next."""
        win.open_in_tab(kid)
        self.assertTrue(until(lambda: win.length == 1))

    def assert_playhead(self, win, frame):
        self.assertTrue(until(lambda: win.length > frame and win.pos == frame), (win.length, win.pos))


class LeaveTests(WindowTest):
    def test_esc_goes_back_to_where_the_playhead_was(self):
        win = self.window()
        for kid in ("still", "stillcomp"):
            self.go_to(win, 180)
            self.open_still(win, kid)
            self.assertEqual(win.open_kid(), kid)
            win.leave_compound()
            self.assertEqual(win.path_ids, [])
            self.assert_playhead(win, 180)
        win.open_in_tab("plain")                                               # (one with time: 120 frames)
        self.assertTrue(until(lambda: win.length == 120))
        win.leave_compound()
        self.assert_playhead(win, 180)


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
                    self.open_still(win, kid)
                    win.page_tabs.setCurrentIndex(SOUND)
                    self.assertEqual((win.path_ids, win.current_tab()), ([], tl))
                    self.assert_playhead(win, 180)                             # (the timeline as it was left, not its first frame)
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
        self.assertTrue(until(lambda: win.length == 1))
        win.set_page(SOUND)
        self.assertEqual(win.path_ids, [])
        self.assert_playhead(win, 150)                                         # (where the clip that shows it starts)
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

    def saved(self, win, name, state, closed):
        layouts.write(win.layout_dir(), name, state, closed)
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

    def test_a_layout_saved_on_the_design_page(self):
        win = self.window()
        win.set_page(DRAW)
        kept = self.saved(win, "drawn", win.panels.state(), win.panels.closed())
        self.assertIsNotNone(win.panels.layout.group_of("layers"))
        self.assertIn("timeline", win.panels.closed())
        win.set_page(EDIT)
        win.use_layout("user:drawn")
        self.assert_edit_page(win)
        self.assertTrue(win.panels.docks["tools"].isVisible())                 # (the rest as it was saved)
        win.reset_layout("user:drawn")                                         # 重設為檔案裡的排法
        self.assert_edit_page(win)
        self.assert_untouched(kept)

    def test_a_layout_with_the_layers_in_a_window_of_their_own(self):
        win = self.window()
        win.set_page(DRAW)
        win.use_layout("builtin:edit")                                         # (視窗 ▸ 佈局 there)
        win.panels.show("layers")
        win.panels.float_dock(win.panels.docks["layers"])
        kept = self.saved(win, "floating", win.panels.state(), win.panels.closed())
        win.set_page(EDIT)
        win.use_layout("user:floating")
        self.assert_edit_page(win)
        self.assertEqual(win.panels.layout.floats, [])
        self.assertEqual([w for w in win.panels.windows.values() if w.isVisible()], [])
        self.assert_untouched(kept)

    def test_a_timeline_closed_on_purpose_stays_closed(self):
        win = self.window()
        win.panels.close("timeline")
        self.saved(win, "bare", win.panels.state(), win.panels.closed())
        win.use_layout("builtin:edit", fresh=True)
        win.use_layout("user:bare")
        self.assertTrue(win.panels.docks["timeline"].user_closed)
        win.use_layout("builtin:edit", keep=False, fresh=True)

    def test_the_layers_opened_in_an_edit_layout_on_the_design_page(self):
        win = self.window()
        win.set_page(DRAW)
        win.use_layout("builtin:edit")
        g = win.panels.layout.group_of("timeline")
        g.panels.append(g.panels.pop(g.panels.index("timeline")))              # (its tab dragged behind the others)
        win.panels.rebuild()
        win.panels.show("layers")
        win.set_page(EDIT)
        self.assert_edit_page(win)
        self.assertEqual(win.layout_key, "builtin:edit")

    def test_projects_whose_edit_page_was_the_design_layout(self):
        win = self.window()
        win.set_page(DRAW)
        drawn = layouts.pack(win.panels.state(), win.panels.closed())
        win.set_page(EDIT)
        before = win.panels.state()
        for ws in ({"layout": "builtin:design", "panels": drawn}, {"layout": "builtin:design", "panels": drawn, "maximized": "layers"},
                   {"layout": "builtin:edit", "panels": drawn}, {"panels": drawn}):
            with self.subTest(layout=ws.get("layout"), maximized=ws.get("maximized")):
                p = make()
                p["view"] = {"workspace": ws}
                win.dirty = False
                win.set_project(p)
                self.assert_edit_page(win)
                self.assertFalse(win.retouch_open)
                if ws.get("layout") == "builtin:design":
                    self.assertEqual(json.loads(win.panels.state())["root"]["split"], json.loads(before)["root"]["split"])
                    self.assertTrue(win.panels.docks["tools"].user_closed)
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
            self.assertFalse(win.layers.to_component.isVisible())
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


if __name__ == "__main__":
    unittest.main()
