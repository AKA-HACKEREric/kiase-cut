"""The 效果 panel is filled for a selection only while it can be seen (kiasecut/ui/latefill.py): each clip with effects needs a form of
its own, and with the panel behind another tab a click on a layer built it for nobody. One coming into view shows the clip as it is then."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NO_WIKI_DEMOS", "1")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, edit, library, project, workspace  # noqa: E402
from kiasecut.ui.effects_panel import EffectsPanel  # noqa: E402
from kiasecut.ui.inspector import Inspector, SpinBox  # noqa: E402
from test_inspector_kept_forms import looks  # noqa: E402

APP = QApplication.instance() or QApplication([])


def numbers(panel):
    return {str(k): w.value() for k, w in panel.widgets.items() if isinstance(w, SpinBox)}


def wait(s=0.2):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class Window(unittest.TestCase):
    """KiaseCut's window with three clips on three tracks: one with a blur, one with a glow, one plain."""

    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="fxhidden-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, file)
        params = assets.make(assets.get("solid.2"), "#808080", "#000000", 640, 360)
        path = assets.store(workspace.media_dir(self.tmp + "/one"), params)
        self.ids = []
        for i in range(3):
            c = library.place_item(p, assets.item(params, path), None, i * 6_000_000)
            c["asset"] = dict(params)
            self.ids.append(c["id"])
        edit.add_effect(p, self.ids[0], "builtin:blur")
        edit.add_effect(p, self.ids[1], "builtin:glow")
        workspace.save(p, file, backup=False)
        self.win = w = MainWindow()
        self.addCleanup(self.close_window)
        w.resize(1200, 800)
        w.show()
        self.assertTrue(w.open_path(file))
        w.panels.show("inspector")
        wait()
        self.assertFalse(w.panels["effects"].isVisible())
        self.fills = []
        real = EffectsPanel.show_clips

        def show_clips(panel, clips, *more):
            self.fills.append([c["id"] for c in clips])
            real(panel, clips, *more)
        p = mock.patch.object(EffectsPanel, "show_clips", show_clips)
        p.start()
        self.addCleanup(p.stop)

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def clip(self, i):
        return edit.find(self.win.proj, self.ids[i])[1]

    def select(self, i):
        self.win.timeline.select(None if i is None else self.clip(i))
        wait(0.05)


class HiddenEffectsPanel(Window):
    def test_nothing_is_built_while_it_is_hidden(self):
        for i in (0, 1, 2, 0, None, 1):
            self.select(i)
        self.assertEqual(self.fills, [])

    def test_it_shows_the_selection_as_it_comes_into_view(self):
        w = self.win
        for i in (0, 1):
            self.select(i)
        eid = self.clip(1)["effects"][0]["id"]
        w.apply("調整", lambda lvl: edit.set_param(lvl, self.ids[1], "fxmix:" + eid, "mix", 0.25))
        self.assertEqual(self.fills, [])
        w.panels.show("effects")
        self.assertEqual([f for f in self.fills if f != [self.ids[1]]], [])
        self.assertEqual(w.effects.clip["id"], self.ids[1])
        self.assertEqual(w.effects.widgets[("fxmix:" + eid, "mix")].value(), 25)
        was = numbers(w.effects)
        self.assertGreater(len(was), 1)
        w.show_selection_props()                               # (seen: filled at once, and the same)
        self.assertEqual(numbers(w.effects), was)
        self.select(2)                                         # (one without effects, and nothing)
        self.assertEqual((w.effects.clip["id"], [k for k in w.effects.widgets if k[0] == "fxmix:" + eid]), (self.ids[2], []))
        self.select(None)
        self.assertIsNone(w.effects.clip)

    def test_seen_it_follows_every_selection(self):
        self.win.panels.show("effects")
        del self.fills[:]
        for i in (0, 1, 2):
            self.select(i)
            self.assertIn([self.ids[i]], self.fills)
            self.assertEqual(self.win.effects.clip["id"], self.ids[i])

    def test_what_another_selection_ends_ends_while_it_is_hidden(self):
        """編輯遮罩 of an effect, and a number that was still being typed when the tab was changed: that is the first clip's."""
        w = self.win
        eid = self.clip(0)["effects"][0]["id"]
        w.apply("遮罩", lambda lvl: edit.set_effect_mask(lvl, self.ids[0], eid, "circle"))
        w.panels.show("effects")
        self.select(0)
        w.effects.set_mask_edit(eid)
        self.assertEqual(w.effects.mask_edit, eid)
        w.panels.show("inspector")
        wait()
        self.select(1)
        self.assertIsNone(w.effects.mask_edit)
        w.panels.show("effects")
        self.select(0)
        w.effects._queue("fxmix:" + eid, "mix", 0.5)
        w.panels.show("inspector")
        self.select(1)
        self.assertEqual(self.clip(0)["effects"][0]["mix"], 0.5)
        self.assertEqual(self.clip(1)["effects"][0].get("mix", 1.0), 1.0)


class GroupForms(Window):
    """The property form of a group is made of what is in it: kept while nothing is edited."""

    def setUp(self):
        super().setUp()
        self.built = []
        real = Inspector._build

        def build(panel, c, *a, **k):
            if panel.part == "main":
                self.built.append(c and c["type"])
            real(panel, c, *a, **k)
        p = mock.patch.object(Inspector, "_build", build)
        p.start()
        self.addCleanup(p.stop)
        self.win.make_group(self.ids[:2])
        wait(0.05)
        self.group = next(c for t in self.win.proj["tracks"] for c in t["clips"] if project.is_group(c))["id"]

    def show(self, cid):
        self.win.timeline.select(edit.find(self.win.proj, cid)[1])
        wait(0.05)

    def test_going_back_and_forth_builds_nothing(self):
        for cid in (self.group, self.ids[2]):
            self.show(cid)
        self.show(self.group)
        was = looks(self.win.inspector)
        del self.built[:]
        for cid in (self.ids[2], self.group) * 2:
            self.show(cid)
        self.assertEqual(self.built, [])
        self.assertEqual(looks(self.win.inspector), was)

    def test_after_an_edit_it_is_built_anew(self):
        self.show(self.group)
        self.show(self.ids[2])
        for do in (lambda: self.win.apply("移動", lambda lvl: edit.set_param(lvl, self.ids[2], "transform", "x", 0.1)), self.win.do_undo):
            do()
            del self.built[:]
            self.show(self.group)
            self.assertEqual(self.built, ["group"])
            self.show(self.ids[2])


if __name__ == "__main__":
    unittest.main()
