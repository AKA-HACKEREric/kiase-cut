"""The sound of a group in the window: what is said as clips are grouped or moved in, 取消群組裡的靜音 in its menu, and 剪下 / 貼上 and
刪除 - each one undo step."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

import test_group_sound as gs  # noqa: E402
from kiasecut import edit, project, soundedit  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

MOVED = "軌道的音量、聲像等設定已移進群組，解散時會放回"
SOLO = "群組所在的軌道已設為獨奏，整組都會有聲音"
EXPR = "推桿有 LFO 或表達式，組成群組後聲音可能會變"


class GroupSoundWindow(unittest.TestCase):
    sound, mixer, clip = (getattr(gs.GroupSound, n) for n in ("sound", "mixer", "clip"))

    @classmethod
    def setUpClass(cls):
        gs.GroupSound.setUpClass.__func__(cls)
        cls.win = MainWindow()
        cls.win.show()

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()
        gs.GroupSound.tearDownClass.__func__(cls)

    def open(self, **tracks):
        p = gs.GroupSound.scene(self, **tracks)
        soundedit.mix_holder(p)["buses"] = copy.deepcopy(gs.GroupSound.BUS)
        self.win.dirty = False
        self.win.set_project(project.link(p))
        self.win.apply("x", lambda lvl: None)
        self.win.statusBar().clearMessage()

    def level(self):
        return self.win.container()

    def said(self):
        return self.win.statusBar().currentMessage()

    def group(self, *ids):
        self.win.make_group(list(ids))
        return edit.layer_parent(self.level(), ids[0])

    def pick(self, *ids):
        self.win.timeline.set_selection(set(ids), ids[0])

    def tracks(self):
        return [{k: v for k, v in t.items() if k != "clips"} for t in self.level()["tracks"]]

    def test_what_is_said(self):
        to, lfo = [{"to": "b1"}], {"gain": "value - 30"}
        for on, want in (({"v2": {"gain": 0.5}}, MOVED), ({"a1": {"solo": True}}, SOLO), ({"v2": {"routes": to}}, "整組改送到「B」"),
                         ({"a1": {"routes": to}}, "整組改送到「Master」"), ({"a1": {"expr": lfo}}, EXPR),
                         ({"v2": {"routes": []}}, "群組所在的軌道沒有接到任何輸出，整組不會有聲音"),
                         ({"a1": {"solo": True, "gain": 0.5, "routes": to, "expr": lfo}}, "；".join((MOVED, SOLO, "整組改送到「Master」", EXPR)))):
            with self.subTest(want):
                self.open(**on)
                self.group("a1", "v2")
                self.assertEqual(self.said(), want)
        self.open()
        self.group("a1", "v2")
        for text in (MOVED, SOLO, EXPR, "整組"):
            self.assertNotIn(text, self.said())

    def test_moved_in(self):
        self.open(a2={"solo": True, "routes": [{"to": "b1"}], "gain": 0.5})
        gid = self.group("a1", "v1")
        n = len(self.win.history.undo_stack)
        self.win.move_into_group(["a2"], gid)
        self.assertEqual(self.said(), "；".join((MOVED, SOLO, "移入的片段改送到「Master」")))
        self.assertEqual(len(self.win.history.undo_stack), n + 1)

    def test_unmute_what_is_in_it(self):
        self.open(a1={"muted": True})
        gid = self.group("a1", "v2")
        self.pick(gid)
        n = len(self.win.history.undo_stack)
        self.win.on_clip_action("group_unmute", gid)
        self.assertEqual(len(self.win.history.undo_stack), n + 1)
        self.assertFalse(edit.muted_inside(self.level(), [gid]))
        self.win.do_undo()
        self.assertTrue(edit.muted_inside(self.level(), [gid]))

    def test_deleted_and_cut(self):
        for ripple in (False, True):
            self.open(v2={"gain": 0.5}, a1={"gain": 0.4})
            was = self.tracks()
            gid = self.group("a1", "v2")
            inside = self.tracks()
            self.assertNotEqual(inside, was)
            self.pick(gid)
            self.win._delete(ripple)
            self.assertEqual(self.tracks(), was)
            self.win.do_undo()                                   # (one step)
            self.assertEqual(self.tracks(), inside)
            self.pick(gid)
            self.win.do_copy(cut=True)
            self.assertEqual(self.tracks(), inside)
            self.win.seek(0)
            self.win.do_paste()
            self.assertEqual(self.tracks(), inside)
            g = next(c for t in self.level()["tracks"] for c in t["clips"] if project.is_group(c))
            self.win.ungroup(g["id"])
            self.assertEqual(self.tracks(), was)

    def test_cut_and_pasted_on_another_level(self):
        """What is copied says which timeline or compound it is from: pasted on another one and deleted, its tracks are left alone (they
        have the same ids)."""
        def level(tid):
            self.win.apply_root("x", lambda root: root["compounds"][tid].update(tracks=copy.deepcopy(empty)))
            self.win.open_in_tab(tid)
        for back in (False, True):
            with self.subTest(back):
                self.open(v2={"gain": 0.5}, a1={"gain": 0.4})
                was, first = self.tracks(), self.win.proj["active_timeline"]
                empty = [dict({k: v for k, v in t.items() if k in ("id", "kind", "name")}, clips=[]) for t in self.level()["tracks"]]
                kids = [self.win.apply_root("x", lambda root: edit.add_compound(root)) for _ in range(2)]
                gid = self.group("a1", "v2")
                self.pick(gid)
                self.win.do_copy(cut=True)
                self.assertIs(self.win.clipboard["from"][0], self.win.proj)
                self.assertEqual(self.win.clipboard["from"][1], first)
                if not back:
                    level(kids[0])
                    self.win.seek(0)
                self.win.do_paste()
                plain = self.tracks()
                g = next(c for t in self.level()["tracks"] for c in t["clips"] if project.is_group(c))
                self.pick(g["id"])
                if not back:                                     # (and from the compound it is in now to another)
                    self.win.do_copy(cut=True)
                    self.assertEqual(self.win.clipboard["from"][1], kids[0])
                    level(kids[1])
                    self.win.do_paste()
                    self.pick(next(c for t in self.level()["tracks"] for c in t["clips"] if project.is_group(c))["id"])
                self.win._delete(False)
                self.assertEqual(self.tracks(), was if back else plain)
                self.assertEqual(any("gain" in t for t in self.tracks()), back)


if __name__ == "__main__":
    unittest.main()
