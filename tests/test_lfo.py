"""LFO: a number that swings along a wave (lfo.py), as a global parameter or on a clip's own number."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import assets, components, edit, lfo, propexpr, rack, render  # noqa: E402
from test_edit import proj  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


class MixedDialogTests(unittest.TestCase):
    def test_only_changed_fields_are_written(self):
        from kiasecut.ui import lfodialog
        a, b = lfo.make(rate=1, amp=5, offset=10), lfo.make(rate=2, amp=5, offset=20, wave="saw")
        d = lfodialog.LfoDialog(None, "x", a, "", True, [a, b])
        self.assertEqual(d.mixed, {"wave", "rate", "offset"})
        self.assertEqual(d.rate.lineEdit().text(), "--")
        d.amp.setValue(9)
        self.assertEqual(d.touched, {"amp"})
        self.assertEqual(d.spec()["rate"], 1.0)                      # (untouched: the preview uses the first's)


class WaveTests(unittest.TestCase):
    def test_sine_and_period(self):
        s = lfo.make("sine", rate=2, amp=3, offset=10)
        self.assertAlmostEqual(lfo.value(s, 0), 10.0)
        self.assertAlmostEqual(lfo.value(s, 0.125), 13.0)                      # (a quarter of a 0.5 s cycle)
        self.assertAlmostEqual(lfo.value(s, 0.5), 10.0)
        by_period = lfo.make("sine", unit="sec", rate=0.5, amp=3, offset=10)
        self.assertAlmostEqual(lfo.value(by_period, 0.125), 13.0)

    def test_phase_and_unipolar(self):
        s = lfo.make("saw", rate=1, phase=90, bipolar=False, amp=4)
        self.assertAlmostEqual(lfo.value(s, 0), 1.0)
        self.assertAlmostEqual(lfo.value(s, 0.75), 0.0, places=6)              # (wrapped round)

    def test_fade_in(self):
        s = lfo.make("square", rate=1, width=1.0, amp=2, fade=4)
        self.assertAlmostEqual(lfo.value(s, 1), 0.5)
        self.assertAlmostEqual(lfo.value(s, 8), 2.0)

    def test_fade_out(self):
        s = lfo.make("square", rate=1, width=1.0, amp=2, fade_out=4)
        self.assertAlmostEqual(lfo.value(s, 6, dur=10), 2.0)
        self.assertAlmostEqual(lfo.value(s, 9, dur=10), 0.5)
        self.assertAlmostEqual(lfo.value(s, 10, dur=10), 0.0)
        self.assertAlmostEqual(lfo.value(s, 9), 2.0)                           # (no clip end: no fade)

    def test_ramp_out(self):
        s = lfo.make("sine", rate=2, ramp_out=4, ramp_from=0.5)
        self.assertAlmostEqual(lfo.cycles(s, 6, 10), 12.0)                    # (full speed before the last 4 s)
        self.assertAlmostEqual(lfo.cycles(s, 10, 10), 12 + 4 * 2 * 0.75)      # (down to half: 0.75 on average)
        self.assertAlmostEqual(lfo.cycles(s, 6), 12.0)
        both = lfo.make("sine", rate=1, ramp=2, ramp_out=2, ramp_from=0.0)
        self.assertAlmostEqual(lfo.cycles(both, 4, 4), 2.0, places=6)

    def test_hold(self):
        s = lfo.make("sine", rate=2, hold=3)
        self.assertAlmostEqual(lfo.cycles(s, 7, 10), 14.0)
        self.assertAlmostEqual(lfo.cycles(s, 9, 10), 14.0)                    # (still for the last 3 s)
        self.assertAlmostEqual(lfo.cycles(s, 9), 18.0)
        both = lfo.make("sine", rate=1, ramp_out=2, ramp_from=0.0, hold=1)
        self.assertAlmostEqual(lfo.cycles(both, 10, 5), 4 - 1.0, places=6)    # (4 s: 2 at full speed, 1 s of slowing from 1 to 0)

    def test_the_fade_out_is_over_before_the_hold(self):
        s = lfo.make("square", rate=1, width=1.0, amp=10, hold=2, fade_out=2)
        self.assertAlmostEqual(lfo.value(s, 6, dur=10), 10.0)
        self.assertAlmostEqual(lfo.value(s, 7, dur=10), 5.0)
        for t in (8, 9, 10):                                                   # (still: it went on shrinking here)
            self.assertAlmostEqual(lfo.value(s, t, dur=10), 0.0)
        grow = lfo.make("square", rate=1, width=1.0, amp=10, hold=2, fade=10)
        self.assertAlmostEqual(lfo.value(grow, 8, dur=10), lfo.value(grow, 10, dur=10))

    def test_predelay(self):
        s = lfo.make("saw", rate=1, bipolar=False, predelay=2, fade=2)
        self.assertAlmostEqual(lfo.value(s, 1), 0.0)                          # (still at the start)
        self.assertAlmostEqual(lfo.value(s, 3.5), 0.75 * 0.5)                 # (1.5 s in: fade 3/4, the saw half way)
        out = lfo.make("square", width=1.0, fade_out=2, predelay=1)
        self.assertAlmostEqual(lfo.value(out, 9, dur=10), 0.5)

    def test_repeat_and_mirror(self):
        rep = lfo.make("saw", bipolar=False)
        mir = lfo.make("saw", bipolar=False, loop="mirror")
        self.assertAlmostEqual(lfo.wave(rep, 0.75), 0.75)
        self.assertAlmostEqual(lfo.wave(mir, 0.25), 0.5)
        self.assertAlmostEqual(lfo.wave(mir, 0.75), 0.5)
        self.assertAlmostEqual(lfo.wave(mir, 0.5), 1.0)

    def test_bezier_and_curve(self):
        b = lfo.make("bezier", bezier=(0, 0, 1, 1), bipolar=False)
        self.assertAlmostEqual(lfo.wave(b, 0.5), 0.5, places=3)
        c = lfo.make("curve", curve=[[0, 1, 0, 0, 0, 0], [1, 1, 0, 0, 0, 0]], bipolar=False)
        self.assertAlmostEqual(lfo.wave(c, 0.3), 1.0)

    def test_random_holds_a_cycle(self):
        s = lfo.make("random", rate=1)
        self.assertEqual(lfo.value(s, 0.1), lfo.value(s, 0.9))
        self.assertNotEqual(lfo.value(s, 0.5), lfo.value(s, 1.5))

    def test_check(self):
        self.assertIsNone(lfo.check(lfo.make()))
        self.assertIsNotNone(lfo.check(lfo.make(unit="sec", rate=0)))
        self.assertIsNotNone(lfo.check(lfo.make("bezier", bezier=(2, 0, 0.5, 1))))
        self.assertEqual(lfo.safe(lfo.make(rate=float("nan")), 1.0, 7.0), 7.0)


class BeatTests(unittest.TestCase):
    def test_a_cycle_lasts_so_many_beats(self):
        s = lfo.make("saw", unit="beat", rate=2, bpm=120, bipolar=False)        # (2 beats of half a second)
        self.assertAlmostEqual(lfo.hz(s), 1.0)
        self.assertAlmostEqual(lfo.value(s, 0.25), 0.25)
        self.assertIsNotNone(lfo.check(dict(s, rate=0.0)))
        self.assertIsNotNone(lfo.check(dict(s, bpm=0.0)))
        self.assertIn("120 BPM", lfo.label(s))

    def test_cycles_start_on_the_beat_whatever_their_length_and_the_predelay(self):
        for rate in (0.25, 1 / 3, 1, 4):
            for pre in (0.0, 0.3):
                s = lfo.make("saw", unit="beat", rate=rate, bpm=93, bipolar=False, beat0=-1.7, predelay=pre)
                x = -1.7 + rate * 60 / 93 * (40 if rate < 1 else 20)            # (whole cycles past beat 0)
                self.assertAlmostEqual(lfo.value(s, x + 1e-3), 1e-3 * lfo.hz(s), places=6)       # (just past the start of one)

    def test_the_beats_of_a_sound_on_the_clocks_of_clips(self):
        level = {"tracks": [{"id": "a", "kind": "audio", "clips": [
            {"id": "s0", "name": "early", "type": "audio", "start_us": 0, "duration_us": S, "beat": {"on": True, "bpm": 90.0, "offset_us": 0}},
            {"id": "s1", "name": "song", "type": "audio", "start_us": 2 * S, "duration_us": 20 * S, "source_start_us": S, "speed": 2.0,
             "beat": {"on": True, "bpm": 60.0, "offset_us": S + S // 2, "points": [{"time_us": 21 * S, "bpm": 75.0}]}},
            {"id": "s2", "type": "audio", "start_us": 0, "duration_us": S, "beat": {"on": False, "bpm": 100.0, "offset_us": 0}}]}]}
        got = edit.beats_for(level, [3 * S, 5 * S])
        self.assertEqual([g[0] for g in got], ["song", "early"])                # (the one that sounds there first; one that is off not)
        self.assertAlmostEqual(got[0][1], 120.0)                                # (played twice as fast)
        self.assertEqual(got[0][2], [-0.75, -2.75])                             # (beat 0: 0.5 s into the source it shows, at 2.25 s)
        grid = [t for t, _d in edit.beat_grid(dict(level["tracks"][0]["clips"][1], beat={"on": True, "bpm": 60.0, "offset_us": S + S // 2}))]
        self.assertAlmostEqual(grid[0] / S - 3, got[0][2][0])
        late = edit.beats_for(level, [15 * S])[0]                               # (past the change point: its own BPM and beat 0)
        self.assertAlmostEqual(late[1], 150.0)
        self.assertAlmostEqual(late[2][0], 12.0 - 15.0)

    def test_the_dialog_takes_a_sound_for_each_clip(self):
        from kiasecut.ui.lfodialog import LfoDialog
        a, b = lfo.make(rate=1), lfo.make(rate=3)
        d = LfoDialog(None, "x", a, "", True, [a, b], beats=lambda: [("song", 128.0, [0.5, -1.5])])
        d.unit.setCurrentIndex(d.unit.findData("beat"))
        d.unit.activated.emit(d.unit.currentIndex())
        got = d.specs()
        self.assertEqual([(s["unit"], s["bpm"], s["beat0"], s["rate"]) for s in got], [("beat", 128.0, 0.5, 1.0), ("beat", 128.0, -1.5, 3.0)])
        d.lengths_menu.actions()[1].trigger()
        self.assertAlmostEqual(d.specs()[1]["rate"], 1 / 3, places=6)
        d._untake()
        self.assertEqual([s["beat0"] for s in d.specs()], [None, None])
        one = LfoDialog(None, "x", lfo.make(rate=1.5))
        self.assertEqual(one.rate.text(), "1.5")
        self.assertEqual(one.specs(), [lfo.make(rate=1.5)])


class PresetAndPasteTests(unittest.TestCase):
    def test_the_presets_are_lfos(self):
        for name, shape in lfo.PRESETS:
            s = lfo.make(**shape)
            self.assertIsNone(lfo.check(s), name)
            seen = [lfo.value(s, i / 50) for i in range(400)]
            self.assertGreater(max(seen) - min(seen), 0.7, name)
            self.assertLessEqual(max(map(abs, seen)), 1.0001, name)

    def test_a_preset_leaves_how_far_and_about_what(self):
        from kiasecut.ui.lfodialog import LfoDialog
        a, b = lfo.make(amp=5, offset=10, rate=2, phase=3), lfo.make(amp=6, offset=20, rate=3, phase=3)
        d = LfoDialog(None, "x", a, "", True, [a, b])
        d.load(lfo.shape_of(lfo.make("noise", rate=2.0, fade=1.0)))
        self.assertEqual(d.rate.text(), "2")                                    # (it was the first one's own: no "--" is left)
        got = d.specs()
        self.assertEqual([(s["amp"], s["offset"]) for s in got], [(5, 10), (6, 20)])
        self.assertEqual([(s["wave"], s["rate"], s["fade"], s["phase"]) for s in got], [("noise", 2.0, 1.0, 0.0)] * 2)
        for name, shape in lfo.PRESETS:
            d.load(lfo.shape_of(shape))
            self.assertEqual(lfo.shape_of(d.specs()[1]), lfo.shape_of(shape), name)

    def test_my_presets_are_kept_and_bad_ones_left_out(self):
        import json
        import shutil
        import tempfile
        from kiasecut import toolsdata
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.assertEqual(toolsdata.load_lfos(root), [])
        mine = {"name": "我的", "lfo": lfo.shape_of(lfo.make("saw", rate=3))}
        toolsdata.save_lfos(root, [mine])
        self.assertEqual(toolsdata.load_lfos(root), [mine])
        with open(toolsdata.lfo_file(root), "w", encoding="utf-8") as fh:
            json.dump([mine, {"name": "x", "lfo": {"wave": "?"}}, 3, {"name": "y", "lfo": {"wave": "sine", "rate": "a"}},
                       {"name": "newer", "lfo": {"wave": "sine", "later": 1}}], fh)
        self.assertEqual([p["name"] for p in toolsdata.load_lfos(root)], ["我的", "newer"])

    def test_paste(self):
        s = lfo.make("saw", amp=10, offset=300, unit="beat", beat0=2.0)
        got = lfo.pasted(s, 50.0, 0.1, True, 0.5)
        self.assertEqual((got["wave"], got["amp"], got["offset"], got["beat0"]), ("saw", 1.0, 50.0, 1.5))
        self.assertIsNone(lfo.pasted(s, 50.0)["beat0"])
        added = lfo.make(amp=10, offset=4, rel=True)
        self.assertEqual((lfo.pasted(added, 50.0, 2.0)["offset"], lfo.pasted(added, 50.0, 2.0)["rel"]), (8.0, True))
        self.assertEqual((lfo.pasted(added, 50.0, clip=False)["offset"], lfo.pasted(added, 50.0, clip=False)["rel"]), (50.0, False))


class UseTests(unittest.TestCase):
    def setUp(self):
        p = proj()
        p["tracks"][0]["clips"] = p["tracks"][0]["clips"][:1]
        a = assets.make(assets.get("shape.rect"), "#ff0000", "#000000", 192, 108)
        a.update(w=40, h=40)
        edit.replace_media(p, "c1", assets.item(a, "/nowhere.svg"), a)
        self.p = p

    def test_rack_parameter(self):
        a = edit.add_rack_param(self.p, "a", 5)
        edit.set_rack_lfo(self.p, a["id"], lfo.make("sine", amp=2, offset=1))
        self.assertAlmostEqual(rack.values(self.p, S // 4)["a"], 3.0)
        edit.set_rack_expr(self.p, a["id"], "input * 2")                       # (the expression reads the LFO's output)
        self.assertAlmostEqual(rack.values(self.p, S // 4)["a"], 6.0)
        with self.assertRaises(edit.EditError):
            edit.set_rack_lfo(self.p, a["id"], lfo.make(unit="sec", rate=0))
        edit.set_rack_lfo(self.p, a["id"], None)
        self.assertNotIn("lfo", a)
        self.assertAlmostEqual(rack.values(self.p, S // 4)["a"], 10.0)

    def test_export_import_keeps_it(self):
        a = edit.add_rack_param(self.p, "a", 5)
        edit.set_rack_lfo(self.p, a["id"], lfo.make("triangle", rate=3))
        items = rack.parse_import(rack.export_text(self.p))
        self.assertEqual(items[0]["lfo"]["wave"], "triangle")

    def test_clip_number(self):
        c = edit.find(self.p, "c1")[1]
        prop = next(k for k in components.number_props_of(c) if k.endswith("rotation"))
        base = components.number_at(c, prop, 0)
        spec = lfo.make("square", rate=1, width=0.5, amp=10, offset=3, rel=True)
        edit.set_prop_expr(self.p, "c1", prop, spec)
        c = edit.find(self.p, "c1")[1]
        self.assertAlmostEqual(components.number_at(propexpr.at(c, S // 4), prop, 0), base + 3 + 10)
        self.assertAlmostEqual(components.number_at(propexpr.at(c, 3 * S // 4), prop, 0), base + 3 - 10)
        self.assertEqual(rack.users(self.p, "a"), 0)                          # (an LFO reads no names)
        edit.set_prop_expr(self.p, "c1", prop, "")
        self.assertNotIn("expr", edit.find(self.p, "c1")[1])

    def test_the_panel_shows_a_clip_whose_number_has_an_lfo_or_a_mapping(self):
        from kiasecut import mapping
        from kiasecut.ui.inspector import Inspector
        c = edit.find(self.p, "c1")[1]
        ins = Inspector()
        for spec, said in ((lfo.make("sine", rate=2), "LFO"), (mapping.make(src="a"), "映射：a"), ("value * 2", "表達式：value * 2")):
            c["expr"] = {"transform.rotation": spec}
            ins.show_clips([c], 0, 60)                                         # (the tip joined "表達式：" and a dict: TypeError)
            self.assertIn(said, ins.widgets[("transform", "rotation")].toolTip())


class LiveTests(unittest.TestCase):
    """What the dialog sets shows before it is an edit, with the moment the playhead is at."""

    def test_the_dialog_tells_what_is_set_once_it_can_be_worked_out(self):
        from kiasecut.ui.lfodialog import LfoDialog
        got = []
        a, b = lfo.make(rate=1, amp=5), lfo.make(rate=2, amp=7)
        d = LfoDialog(None, "x", a, "", True, [a, b], live=got.append, seconds=8.0)
        d._show_live()
        self.assertEqual(got, [[a, b]])
        d.amp.setValue(9)
        self.assertTrue(d.live_timer.isActive())
        d._show_live()
        self.assertEqual([(s["rate"], s["amp"]) for s in got[-1]], [(1, 9), (2, 9)])       # (the speeds stay each clip's own)
        d._show_live()
        self.assertEqual(len(got), 2)                                          # (nothing new: nothing to draw)
        d.unit.setCurrentIndex(d.unit.findData("sec"))
        d.touch("unit")                                                        # (as a pick from the list does)
        d.rate.setValue(0)                                                     # (0 s a cycle: no LFO)
        d._show_live()
        self.assertEqual(len(got), 2)
        d.done(0)

    def test_the_picture_ends_where_the_clip_does(self):
        from kiasecut.ui.lfodialog import LfoDialog
        d = LfoDialog(None, "x", lfo.make("square", width=1.0, amp=10, fade_out=2), "", True, seconds=8.0, now=lambda: 7.0)
        w = d.preview
        self.assertEqual(w.window(), (0.0, 8.0))                               # (it fades out: all of it is shown)
        w.pan(5)
        self.assertEqual(w.clip_end(), 8.0)                                    # (the end does not go along with the view)
        self.assertEqual(w.now, 7.0)
        w.resize(400, 200)
        w.grab()
        d.done(0)
        plain = LfoDialog(None, "x", lfo.make(rate=1), "", True, seconds=60.0)
        self.assertEqual(plain.preview.window(), (0.0, 3.0))                   # (the first cycles)

    def test_the_play_button_follows_the_preview(self):
        from kiasecut.ui.lfodialog import LfoDialog

        class Transport:
            on = False

            def playing(self):
                return self.on

            def toggle(self):
                self.on = not self.on
        t = Transport()
        d = LfoDialog(None, "x", lfo.make(), transport=t)
        d.play.click()
        d.follow()
        self.assertTrue(t.on and d.play.property("playing"))
        d.done(0)

    def test_holds_put_an_lfo_on_a_clip_and_on_a_global_parameter(self):
        from kiasecut import liveedit
        c = {"id": "c1", "type": "image", "start_us": 0, "duration_us": S, "expr": {"transform.y": "value"}}
        root = {"tracks": [{"id": "t", "kind": "video", "clips": [c]}],
                "rack": [{"id": "r1", "name": "a", "kind": "number", "value": 5.0, "sound": {"level": "x"}}]}
        holds, spec = liveedit.Holds(), lfo.make(amp=3)
        holds.set(("c1", "expr", "transform.x"), spec, "lfo", whole=True)
        holds.set((liveedit.RACK, "r1", "lfo"), spec, "lfo", whole=True)
        self.assertEqual(holds.clip(c, 0)["expr"], {"transform.y": "value", "transform.x": spec})
        self.assertEqual(c["expr"], {"transform.y": "value"})
        view = {"tracks": [{"id": "t", "kind": "video", "clips": [dict(c)]}], "rack": root["rack"]}
        holds.apply(view)
        self.assertEqual(view["tracks"][0]["clips"][0]["expr"]["transform.x"], spec)
        self.assertEqual(c["expr"], {"transform.y": "value"})                  # (the clip's own dict was not written into)
        for r in (view, holds.rack_root(root, 0)):
            self.assertAlmostEqual(rack.values(r, S // 4)["a"], 3.0)
        self.assertNotIn("lfo", root["rack"][0])


class RampTests(unittest.TestCase):
    def test_time_ramp_grows_the_speed_from_slow_to_full(self):
        s = lfo.make("sine", rate=4, ramp=2, ramp_from=0.25)
        self.assertAlmostEqual(lfo.cycles(s, 0), 0)
        self.assertAlmostEqual(lfo.cycles(s, 2), 1 * 2 + 3 * 2 / 2)         # 1 Hz -> 4 Hz over 2 s: 5 cycles
        self.assertAlmostEqual(lfo.cycles(s, 3), 5 + 4)                     # then 4 Hz
        self.assertAlmostEqual(lfo.cycles(lfo.make(rate=4), 3), 12)         # (no ramp: as before)

    def test_old_specs_without_ramp_still_work(self):
        s = lfo.make("sine", rate=2)
        del s["ramp"], s["ramp_from"]
        self.assertIsNone(lfo.check(s))
        self.assertAlmostEqual(lfo.value(s, 0.125), lfo.value(lfo.make("sine", rate=2), 0.125))

    def test_preview_zooms_and_resets(self):
        from kiasecut.ui.lfodialog import WavePreview
        w = WavePreview()
        w.resize(400, 200)
        auto = w.window()
        w.zoom(4.0, 200)
        self.assertAlmostEqual(w.window()[1], auto[1] * 4)
        w.pan(-5)                                                          # (never before 0 s)
        self.assertEqual(w.window()[0], 0.0)
        w.pan(2)
        self.assertAlmostEqual(w.window()[0], 2.0)
        w.mouseDoubleClickEvent(None)
        self.assertEqual(w.window(), auto)
        w.grab()

    def test_dialog_has_the_ramp_fields(self):
        from kiasecut.ui.lfodialog import LfoDialog
        d = LfoDialog(None, "t", lfo.make(ramp=3, ramp_from=0.5))
        self.assertEqual((d.spec()["ramp"], d.spec()["ramp_from"]), (3.0, 0.5))
        self.assertTrue(d.ramp_from.isEnabled())


if __name__ == "__main__":
    unittest.main()
