"""Switches with keyframes (edit.SWITCHES): 遮罩啟用, an effect's 啟用, 套用至背景, 翻轉, a group's 遮罩, 立體 ... hold until their next
keyframe, are drawn so by both renderers and heard so, survive a cut and a trim, and are kept as they always were once the
last keyframe is gone."""
import copy
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_PREVIEW_GL", "0")

import numpy as np  # noqa: E402
from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import curves, edit, fx, glrender, project, render, renderexport, soundedit  # noqa: E402
from kiasecut.ui import curve_editor  # noqa: E402
from kiasecut.ui.effects_panel import EffectsPanel  # noqa: E402
from kiasecut.ui.inspector import SWITCH_BOXES, Inspector  # noqa: E402
from test_compound_mask import HAVE_GL, Scene, rgb  # noqa: E402
from test_edit import S, clip, proj  # noqa: E402
import test_soundgraph as sg  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 64, 36
RED, BLUE, BLACK = (255, 0, 0), (0, 0, 255), (0, 0, 0)
RECT = {"kind": "rectangle", "invert": False, "cx": 0.0, "cy": 0.0, "w": 0.5, "h": 0.5, "rotation": 0.0, "feather": 0.0}
DEFAULT = object()


def held(*pairs):
    """Keyframes of a switch: (seconds, value) ..."""
    return {"keys": [[int(t * S), v, 0, 0, 0, 0] for t, v in pairs]}


class EditTests(unittest.TestCase):
    """Every switch, one after another: put a keyframe on it, change it later, cut, trim, take the keyframes off."""

    def cases(self):
        """(name, group, key, a project with clip c1 that has it)"""
        def new(**kw):
            p = proj()
            c = edit.find(p, "c1")[1]
            c.update(copy.deepcopy(kw))
            return p, c
        for key in edit.SWITCHES["transform"]:
            yield "transform", key, new()[0]
        yield "mask", "enabled", new(mask=RECT)[0]
        yield "mask", "hair_on", new(mask=dict(RECT, hair={"w": 1}))[0]
        for key in ("on", "hide"):
            yield "backdrop", key, new()[0]
        for key in ("cast", "receive"):
            yield "shade", key, new()[0]
        p, _c = new()
        edit.add_effect(p, "c1", "builtin:invert")
        yield "fxon:" + edit.find(p, "c1")[1]["effects"][0]["id"], "on", p
        p, c = new()
        c["sound_effects"] = [{"id": "s1", "effect": "gain", "params": {}}]
        yield "sfxon:s1", "enabled", p
        p, c = new()
        c.pop("media")
        c.update(type="light", light={"kind": "point", "power": 1.0})
        yield "light", "shadow", p

    def test_a_key_holds_until_the_next(self):
        for group, key, p in self.cases():
            with self.subTest(group=group, key=key):
                before = copy.deepcopy(edit.find(p, "c1")[1])
                was = edit.switch_param(before, group, key)
                self.assertTrue(edit.has_param(before, group, key))
                edit.toggle_key(p, "c1", group, key, 0)
                edit.set_param(p, "c1", group, key, not was, S)
                c = edit.find(p, "c1")[1]
                now = edit.switch_param(c, group, key)
                self.assertEqual([curves.on(now, t) for t in (0, S - 1, S, 2 * S)], [was, was, not was, not was])
                self.assertIn((group, key), [(g, k) for g, k, _v in edit.animated_slots(c)])
                # cut in two at 1.5 s and the first one's front trimmed by 0.5 s: every keyframe stays where it is on the timeline
                q = copy.deepcopy(p)
                project.link(q)
                edit.split(q, "c1", int(1.5 * S))
                a, b = sorted(q["tracks"][0]["clips"], key=lambda x: x["start_us"])[:2]
                gb = group if ":" not in group else group.split(":")[0] + ":" + \
                    (b["effects"] if group[0] == "f" else b["sound_effects"])[0]["id"]
                self.assertTrue(curves.on(edit.switch_param(b, gb, key), 0) is (not was))
                edit.trim_start(q, a["id"], S // 2)
                a = edit.find(q, a["id"])[1]
                self.assertEqual([curves.on(edit.switch_param(a, group, key), t) for t in (0, S // 2 - 1, S // 2)], [was, was, not was])
                # the keyframes taken away one by one: as it always was stored
                edit.toggle_key(p, "c1", group, key, S)
                edit.toggle_key(p, "c1", group, key, 0)
                c = edit.find(p, "c1")[1]
                self.assertFalse(curves.is_animated(edit.switch_param(c, group, key)))
                self.assertEqual(edit.switch_param(c, group, key), was)
                self.assertNotIn("on", (c.get("effects") or [{}])[0])

    def test_setting_a_keyed_switch_needs_a_time(self):
        p = proj()
        edit.find(p, "c1")[1]["mask"] = dict(RECT, enabled=held((0, True), (1, False)))
        with self.assertRaises(edit.EditError):
            edit.set_mask_enabled(p, "c1", False)
        edit.set_mask_enabled(p, "c1", True, int(1.5 * S))
        self.assertEqual(len(edit.find(p, "c1")[1]["mask"]["enabled"]["keys"]), 3)

    def test_another_shape_keeps_the_keyframes(self):
        p = proj()
        edit.find(p, "c1")[1]["mask"] = dict(RECT, enabled=held((0, True), (1, False)))
        edit.set_mask(p, "c1", "circle")
        self.assertTrue(curves.is_animated(edit.find(p, "c1")[1]["mask"]["enabled"]))

    def test_an_effect_off_is_stored_as_before(self):
        p = proj()
        edit.add_effect(p, "c1", "builtin:invert")
        eid = edit.find(p, "c1")[1]["effects"][0]["id"]
        edit.set_effect_enabled(p, "c1", eid, False)
        e = edit.find(p, "c1")[1]["effects"][0]
        self.assertEqual((e.get("disabled"), "on" in e), (True, False))
        edit.set_effect_enabled(p, "c1", eid, True)
        self.assertFalse(e.get("disabled") or "on" in e)

    def test_rows_of_the_curve_editor(self):
        for group, key, p in self.cases():
            with self.subTest(group=group, key=key):
                edit.toggle_key(p, "c1", group, key, 0)
                rows = [(r[0], r[1]) for r in curve_editor.choice_rows(edit.find(p, "c1")[1])]
                self.assertIn((group, key), rows)


class PictureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.s = Scene(cls.dir)
        path = os.path.join(cls.dir, "half.png")                 # left red, right blue
        im = QImage(160, 90, QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor("#ff0000"))
        p = QPainter(im)
        p.fillRect(QRectF(80, 0, 80, 90), QColor("#0000ff"))
        p.end()
        im.save(path)
        cls.half = path
        try:
            fx.Engine()
            cls.fx = True
        except Exception:
            cls.fx = False

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def view(self, *clips, **compounds):
        return {"width": 1920, "height": 1080, "fps": 30, "duration_us": 2 * S, "compounds": compounds,
                "tracks": [{"id": f"t{i}", "kind": "video", "name": "v", "clips": [c]} for i, c in enumerate(clips)]}

    def seen(self, view, points):
        """For each renderer the colours at points, at 0.5 s and at 1.5 s."""
        out = []
        for r in [render.Renderer()] + ([glrender.GLRenderer()] if HAVE_GL else []):
            out.append([[tuple(255 if v > 128 else 0 for v in rgb(r.render(view, frame, W, H), *q)) for q in points]
                        for frame in (15, 45)])
        for other in out[1:]:
            self.assertEqual(out[0], other)                      # (both renderers alike)
        return out[0]

    def test_mask(self):
        c = self.s.pic("c", self.s.red)
        c["mask"] = dict(RECT, enabled=held((0, True), (1, False)))
        self.assertEqual(self.seen(self.view(c), [(2, 2), (32, 18)]), [[BLACK, RED], [RED, RED]])
        self.assertTrue(renderexport._blend_or_mask_keys(c))      # (MLT cannot: the export draws it itself)

    def test_flip(self):
        c = self.s.pic("c", self.half)
        c["transform"]["flip_h"] = held((0, False), (1, True))
        self.assertEqual(self.seen(self.view(c), [(8, 18), (56, 18)]), [[RED, BLUE], [BLUE, RED]])

    def test_effect(self):
        if not self.fx:
            self.skipTest("needs OpenGL for filters")
        c = self.s.pic("c", self.s.red)
        c["effects"] = [{"id": "e1", "filter": "builtin:invert", "params": {}, "on": held((0, False), (1, True))}]
        self.assertEqual(self.seen(self.view(c), [(32, 18)]), [[RED], [(0, 255, 255)]])

    def test_backdrop(self):
        if not self.fx:
            self.skipTest("needs OpenGL for filters")
        bg, c = self.s.pic("bg", self.s.red), self.s.pic("c", self.s.blue)
        c["transform"]["scale"] = 0.5
        c["effects"] = [{"id": "e1", "filter": "builtin:invert", "params": {}}]
        c["backdrop"] = {"on": held((0, False), (1, True)), "hide": False}
        self.assertEqual(self.seen(self.view(bg, c), [(2, 2), (32, 18)]), [[RED, (255, 255, 0)], [RED, (0, 255, 255)]])

    def test_group_mask(self):
        """The bottom object cuts the rest from 1 s on, for the clip that has the keyframes alone."""
        low, top = self.s.pic("low", self.s.blue), self.s.pic("top", self.s.red)
        low["transform"]["scale"] = 0.5
        comp = {"name": "g", "width": 1920, "height": 1080, "duration_us": 2 * S, "matte": dict(edit.GROUP_MATTE_DEFAULT),
                "tracks": [{"id": "g0", "kind": "video", "name": "v", "clips": [low]}, {"id": "g1", "kind": "video", "name": "v", "clips": [top]}]}
        g = {"id": "g", "type": "group", "name": "g", "start_us": 0, "duration_us": 2 * S, "source_start_us": 0,
             "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0},
             "tracks": comp["tracks"], "matte": comp["matte"], "matte_keys": {"on": held((0, False), (1, True))}}
        v = self.view(g)
        self.assertEqual(self.seen(v, [(2, 2), (32, 18)]), [[RED, RED], [BLACK, RED]])
        del g["matte_keys"]
        self.assertEqual(self.seen(v, [(2, 2)]), [[RED], [RED]])

    def test_a_clip_without_keyed_switches_is_left_alone(self):
        c = self.s.pic("c", self.s.red)
        self.assertFalse(project.switched(c))
        self.assertIs(project.at_switches(c, 0), c)


class SoundTests(sg.Base):
    def test_an_effect_comes_on(self):
        e = sg.fx("gain", "s1", gain=-60.0) if "gain" in sg.soundfx.EFFECTS else None
        if e is None:
            self.skipTest("no gain effect")
        for place in ("clip", "track"):
            e["enabled"] = held((0, False), (0.5, True))
            c = self.clip("c", self.low)
            t = {"clips": [c]}
            (c if place == "clip" else t)["sound_effects"] = [copy.deepcopy(e)]
            x = self.sound(self.view([t]))
            first, last = np.abs(x[4800:19200]).max(), np.abs(x[28800:43200]).max()
            self.assertGreater(first, 0.2, place)
            self.assertLess(last, 0.01, place)
            jump = np.abs(np.diff(x[:, 0])).max()
            self.assertLess(jump, 0.02, place)                    # (no click where it comes on)

    def test_panel_edits(self):
        p = proj()
        c = edit.find(p, "c1")[1]
        c["sound_effects"] = [sg.fx(next(iter(sg.soundfx.EFFECTS)), "s1")]
        target = ("clip", "c1")
        soundedit.set_enabled(p, target, "s1", False)
        self.assertIs(c["sound_effects"][0]["enabled"], False)
        soundedit.set_enabled(p, target, "s1", True)
        self.assertNotIn("enabled", c["sound_effects"][0])
        soundedit.toggle_enabled_key(p, target, "s1", 0)
        soundedit.set_enabled(p, target, "s1", False, S)
        e = c["sound_effects"][0]
        self.assertEqual([curves.on(e["enabled"], t) for t in (0, S)], [True, False])
        soundedit.toggle_enabled_key(p, target, "s1", S)
        soundedit.toggle_enabled_key(p, target, "s1", 0)
        self.assertNotIn("enabled", e)


class PanelTests(unittest.TestCase):
    def test_inspector_shows_the_time_it_is_at(self):
        p = proj()
        c = edit.find(p, "c1")[1]
        c["mask"] = dict(RECT, enabled=held((0, True), (1, False)))
        c["transform"].update(flip_h=held((0, False), (1, True)))
        shown = {}
        for ins, names in ((Inspector(), ("flip_h",)), (Inspector(part="mask"), ("mask_on",))):
            for t in (0, S, int(1.5 * S)):
                ins.show_clip(c, t, 30)
                for name in names:
                    shown.setdefault(name, []).append((ins.widgets[name].isChecked(),
                                                       ins.widgets[("key", *SWITCH_BOXES[name])].property("key")))
        self.assertEqual(shown["flip_h"], [(False, "on"), (True, "on"), (True, "off")])
        self.assertEqual(shown["mask_on"], [(True, "on"), (False, "on"), (False, "off")])

    def test_effects_panel(self):
        p = proj()
        edit.add_effect(p, "c1", "builtin:invert")
        c = edit.find(p, "c1")[1]
        eid = c["effects"][0]["id"]
        c["effects"][0]["on"] = held((0, True), (1, False))
        c["backdrop"] = {"on": held((0, False), (1, True)), "hide": False}
        panel = EffectsPanel()
        got, forms = [], set()
        for t in (0, S, int(1.5 * S)):
            panel.show_clips([c], t, 30)
            forms.add(id(panel.widgets[("on", eid)]))
            got.append((panel.widgets[("on", eid)].isChecked(), panel.widgets["backdrop"][0].isChecked(),
                        panel.widgets[("key", "fxon:" + eid, "on")].property("key"), panel.widgets[("key", "backdrop", "on")].property("key")))
        self.assertEqual(got, [(True, False, "on", "on"), (False, True, "on", "on"), (False, True, "off", "off")])
        self.assertEqual(len(forms), 1)                          # (the form is kept as the playhead moves)
        # ◆ pressed: the signal says which switch
        asked = []
        panel.keyToggled.connect(lambda ids, g, k: asked.append((ids, g, k)))
        panel.widgets[("key", "fxon:" + eid, "on")].click()
        self.assertEqual(asked, [(["c1"], "fxon:" + eid, "on")])


if __name__ == "__main__":
    unittest.main()
