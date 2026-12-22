"""One menu of what a number can follow (followmenu.py): a clip's number, an effect's, a sound effect's and a sound node's have the same
items; sound numbers take LFOs; several clips get theirs on the alike effect of each; the 關鍵幀 panel's rows have it as well."""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from kiasecut import curves, edit, lfo, mapping, project, rack, soundedit, soundfx  # noqa: E402
from kiasecut.ui import followmenu, lfodialog, sound_follow  # noqa: E402
from test_soundedit import make  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
CLIP = ("clip", "c1")


class FakeWin:
    def __init__(self, p):
        self.proj = p
        self.made = []

    def container(self, root=None):
        return root or self.proj

    def view(self):
        return self.proj

    def playhead_us(self):
        return 0

    def level_key(self):
        return "tl1"

    def lfo_controls(self):
        return {"amp": [], "rate": []}

    def apply_root(self, label, fn):
        self.made.append(label)
        fn(self.proj)


class FakePage:
    def __init__(self, win):
        self.win = win

    def level(self):
        return self.win.proj


def texts(menu):
    return [a.text().split("（")[0] for a in menu.actions() if a.text()]


class SoundTests(unittest.TestCase):
    def setUp(self):
        self.p = make()
        self.eid = soundedit.add_effect(self.p, CLIP, "gain")
        self.eid = self.eid if isinstance(self.eid, str) else soundedit.chain(self.p, CLIP)[0]["id"]
        self.e = soundedit.chain(self.p, CLIP)[0]
        self.spec = soundfx.EFFECTS["gain"]["params"][0]
        self.page = FakePage(FakeWin(self.p))
        lfodialog.copied = None

    def tearDown(self):
        lfodialog.copied = None

    def follower(self):
        return sound_follow._SoundNumber(self.page, CLIP, self.eid, self.spec, 0, lambda: None)

    def test_the_same_items_as_a_clips(self):
        rack_p = edit.add_rack_param(self.p, "loud", 1.0)
        self.assertTrue(rack_p)
        menu = QMenu()
        sound_follow.add_items(menu, self.page, CLIP, self.eid, self.spec, 0)
        mine = texts(menu)
        self.assertEqual(mine, ["綁定全局參數", "自訂表達式…", "LFO…"])
        other = QMenu()
        followmenu.add_items(other, self.p, followmenu.Follower())
        self.assertEqual(texts(other), mine)

    def test_an_lfo_is_asked_for_kept_copied_and_pasted(self):
        spec = lfo.make(amp=6.0, rate=2.0, offset=-3.0)
        with mock.patch.object(lfodialog, "ask_lfo", return_value=spec) as asked:
            self.follower().ask_lfo()
        self.assertEqual(asked.call_args.args[1], "LFO：" + self.spec["label"])
        self.assertEqual(self.e["expr"], {self.spec["name"]: spec})
        one = self.follower()
        self.assertIn("Hz", sound_follow.said(one.have))
        one.copy_lfo()
        menu = QMenu()
        followmenu.add_items(menu, self.p, one)
        self.assertEqual(texts(menu)[-3:], ["複製 LFO", "貼上 LFO", "解除綁定／清除表達式"])
        one.put("")
        self.assertNotIn("expr", self.e)
        self.follower().paste_lfo()
        got = self.e["expr"][self.spec["name"]]
        self.assertEqual((got["wave"], got["amp"], got["rate"]), ("sine", 6.0, 2.0))
        self.assertAlmostEqual(got["offset"], self.follower().current())

    def test_what_it_sounds_as(self):
        name = self.spec["name"]
        soundedit.set_expr(self.p, CLIP, self.eid, name, lfo.make(amp=6.0, rate=1.0, offset=-3.0))
        at = lambda t: soundfx.values(self.e, t, rack.values(self.p, t))[name]
        self.assertAlmostEqual(at(0), -3.0)
        self.assertAlmostEqual(at(S // 4), 3.0, places=5)
        self.assertAlmostEqual(at(3 * S // 4), -9.0, places=5)
        soundedit.set_expr(self.p, CLIP, self.eid, name, lfo.make(amp=1000.0, rate=1.0))
        self.assertEqual(at(S // 4), self.spec["max"])                            # (held to what the parameter takes)
        with self.assertRaises(edit.EditError):
            soundedit.set_expr(self.p, CLIP, self.eid, name, dict(lfo.make(), wave="nope"))

    def test_an_lfo_controlled_by_a_global_parameter(self):
        """Its amplitude is a parameter with keyframes along the timeline; the chain's clock starts where its clip does."""
        edit.add_rack_param(self.p, "much", 0.0)
        self.p["rack"][0]["value"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [4 * S, 1.0, 0, 0, 0, 0]]}
        name = self.spec["name"]
        soundedit.set_expr(self.p, CLIP, self.eid, name, lfo.make(amp=6.0, rate=1.0, amp_by="much"))
        got = soundfx.values(self.e, S // 4, rack.values(self.p, 2 * S + S // 4))[name]     # (a quarter second into a clip at 2 s)
        self.assertAlmostEqual(got, 6.0 * 2.25 / 4, places=4)
        edit.rename_rack_param(self.p, self.p["rack"][0]["id"], "more")
        self.assertEqual(self.e["expr"][name]["amp_by"], "more")

    def test_the_mix_swings(self):
        from kiasecut import audiomix, soundgraph
        name = self.spec["name"]
        soundedit.set_expr(self.p, CLIP, self.eid, name, lfo.make(wave="square", amp=20.0, offset=-20.0, rate=1.0))
        c = edit.find(self.p, "c1")[1]
        tone = np.full((audiomix.RATE * 3, 2), 8000, np.int16)

        def source(clip, s, win, rate):
            src = audiomix.Source_of(clip, s, win, rate)
            src.pcm, src.offset = tone, 0
            return src
        eng = soundgraph.Engine(source)
        eng.set_view(self.p)
        a = round(c["start_us"] / S * audiomix.RATE)
        out = eng.render(a, a + audiomix.RATE)
        first, second = np.abs(out[9600:19200]).max(), np.abs(out[33600:43200]).max()
        self.assertGreater(first, 5 * second)                                       # (0 dB, then -40 dB)


class ChannelTests(unittest.TestCase):
    """推桿, 聲像, what a line sends and the master's volume follow expressions and LFOs, in the units the mixer shows."""

    def setUp(self):
        from kiasecut import audiomix, soundauto
        self.auto, self.audiomix = soundauto, audiomix
        self.p = make()
        self.track = next(t for t in self.p["tracks"] if any(c["id"] == "c1" for c in t["clips"]))
        self.c = edit.find(self.p, "c1")[1]
        self.lane = ("track", self.track["id"], "gain")
        self.eng = None

    def heard(self, seconds=1.0, at=0.0):
        """[loudest of left, right] of each tenth of a second from `at` into the clip on."""
        from kiasecut import soundgraph
        R = self.audiomix.RATE
        tone = np.full((R * 4, 2), 8000, np.int16)

        def source(clip, s, win, rate):
            src = self.audiomix.Source_of(clip, s, win, rate)
            src.pcm, src.offset = (tone if clip["id"] == "c1" else tone[:0]), 0
            return src
        eng = soundgraph.Engine(source)
        eng.set_view(self.p)
        a = round((self.c["start_us"] / S + at) * R)
        out = eng.render(a, a + round(seconds * R))
        return np.array([np.abs(out[i:i + R // 10]).max(axis=0) for i in range(0, len(out) - 10, R // 10)])

    def test_a_fader_in_db(self):
        flat = self.heard()
        self.auto.follow(self.p, self.p, self.lane, "-20")
        self.assertTrue(soundfx.used(self.p))                                     # (it needs the engine now)
        self.assertLess(np.abs(self.heard()[2:] / flat[2:] - 0.1).max(), 0.01)
        soundedit.set_gain(self.p, self.lane[:2], 0.5)
        self.auto.follow(self.p, self.p, self.lane, "value - 6.0206")              # (its own number: -6.02 dB)
        self.assertLess(np.abs(self.heard()[2:] / flat[2:] - 0.25).max(), 0.01)
        self.auto.follow(self.p, self.p, self.lane, "-60")
        self.assertEqual(self.heard()[3:].max(), 0.0)                              # (the foot of a fader is silence)
        self.auto.follow(self.p, self.p, self.lane, "")
        self.assertNotIn("expr", self.track)

    def test_a_silent_fader_brought_up(self):
        soundedit.set_gain(self.p, self.lane[:2], 0.0)
        self.assertEqual(project.sounds(self.track, self.p["tracks"]), 0.0)
        self.auto.follow(self.p, self.p, self.lane, "0")
        self.assertGreater(self.heard()[3:].min(), 0.1)

    def test_pan_swings_from_side_to_side(self):
        start = self.c["start_us"] / S
        self.auto.follow(self.p, self.p, (*self.lane[:2], "pan"), f"time < {start + 0.5} ? -100 : 100")
        got = self.heard()
        self.assertEqual(got[2:4, 1].max(), 0.0)
        self.assertGreater(got[2:4, 0].min(), 0.1)
        self.assertEqual(got[7:9, 0].max(), 0.0)
        self.assertGreater(got[7:9, 1].min(), 0.1)

    def test_an_lfo_on_a_line_and_the_master(self):
        flat = self.heard()
        self.auto.follow(self.p, self.p, (*self.lane[:2], "send:" + soundfx.MASTER), "-20")
        self.assertLess(np.abs(self.heard()[2:] / flat[2:] - 0.1).max(), 0.01)
        self.auto.follow(self.p, self.p, (*self.lane[:2], "send:" + soundfx.MASTER), "")
        self.assertNotIn("routes", self.track)
        edit.set_master_gain(self.p, 0.5)
        master = self.auto.MASTER_LANE
        self.auto.follow(self.p, self.p, master, "value - 14")                     # (-6 dB of its own)
        self.assertAlmostEqual(self.auto.value(self.p, self.p, master, 0), 0.5)
        self.assertLess(np.abs(self.heard()[2:] / flat[2:] - 0.1).max(), 0.01)
        self.auto.follow(self.p, self.p, master, "")
        self.assertEqual(self.p["master_gain"], 0.5)                                # (one number of the project again)
        self.assertFalse(soundfx.used(self.p))

    def test_global_parameters(self):
        edit.add_rack_param(self.p, "low", -20.0)
        flat = self.heard()
        for lane in (self.lane, (*self.lane[:2], "send:" + soundfx.MASTER)):
            self.auto.follow(self.p, self.p, lane, "low / 2")
        self.assertEqual(rack.users(self.p, "low"), 2)
        self.assertLess(np.abs(self.heard()[2:] / flat[2:] - 0.1).max(), 0.01)
        edit.rename_rack_param(self.p, self.p["rack"][0]["id"], "down")
        self.assertEqual(rack.users(self.p, "down"), 2)
        self.assertLess(np.abs(self.heard()[2:] / flat[2:] - 0.1).max(), 0.01)

    def test_a_parameter_that_hears_the_track_cannot_turn_it(self):
        from kiasecut import soundmeter
        r = edit.add_rack_param(self.p, "loud", 0.0)
        edit.set_rack_sound(self.p, r["id"], soundmeter.make(self.p["active_timeline"], self.track["id"]))
        for what in ("gain", "pan", "send:" + soundfx.MASTER):
            q = project.link(copy.deepcopy(self.p))
            if what.startswith("send:"):
                edit.set_rack_sound(q, r["id"], soundmeter.make(q["active_timeline"], soundfx.MASTER))
            with self.assertRaises(edit.EditError, msg=what):
                self.auto.follow(q, q, (*self.lane[:2], what), "loud * 10")

    def test_switches_and_clips_do_not(self):
        self.assertFalse(self.auto.can_follow((*self.lane[:2], "muted")))
        self.assertFalse(self.auto.can_follow(("clip", "c1", "gain")))
        with self.assertRaises(edit.EditError):
            self.auto.follow(self.p, self.p, (*self.lane[:2], "muted"), "1")

    def test_saved_and_loaded(self):
        import json
        self.auto.follow(self.p, self.p, self.lane, lfo.make(amp=3.0))
        back = project.normalize(json.loads(project.dumps(self.p))) or None
        self.assertEqual(next(t for t in back["tracks"] if t["id"] == self.track["id"])["expr"], {"gain": lfo.make(amp=3.0)})


class WindowTests(unittest.TestCase):
    """The clips' side, in the window."""

    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile
        from kiasecut import workspace
        from kiasecut.ui.main_window import MainWindow
        from test_driven_numbers import shape
        cls.tmp = tempfile.mkdtemp(prefix="follow-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        p = project.new(640, 360, 30)
        p["tracks"][:] = []
        for i in range(2):
            c = shape(p, f"c{i}", start=i * 4 * S)
            edit.add_effect(p, c["id"], "builtin:blur")
        project.refresh_duration(p)
        f = os.path.join(cls.tmp, "a", "a.kiasecut.json")
        os.makedirs(os.path.dirname(f))
        workspace.ensure_info(p, f)
        workspace.save(p, f, backup=False)
        cls.win = MainWindow()
        cls.win.resize(1200, 800)
        cls.win.show()
        assert cls.win.open_path(f)

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close_project()
        cls.win.close()

    def clips(self):
        return [edit.find(self.win.proj, i)[1] for i in ("c0", "c1")]

    def test_each_clips_own_effect(self):
        """The effects of two clips have different ids: the number of the second is bound on the second's."""
        a, b = self.clips()
        ea, eb = a["effects"][0]["id"], b["effects"][0]["id"]
        self.assertNotEqual(ea, eb)
        self.win.set_prop_exprs("表達式", ["c0", "c1"], f"fxmix:{ea}.mix", "time * 10")
        a, b = self.clips()
        self.assertEqual((a["expr"], b["expr"]), ({f"fxmix:{ea}.mix": "time * 10"}, {f"fxmix:{eb}.mix": "time * 10"}))
        self.win.do_undo()                                                           # (one step)
        self.assertNotIn("expr", self.clips()[0])
        self.assertNotIn("expr", self.clips()[1])

    def test_an_lfo_on_both(self):
        a, _b = self.clips()
        prop = f"fxmix:{a['effects'][0]['id']}.mix"
        spec = lfo.make(amp=5.0, offset=50.0)
        with mock.patch.object(lfodialog, "ask_lfo_each", side_effect=lambda parent, title, specs, *x, **k: [spec for _ in specs]):
            self.win.ask_prop_lfo(["c0", "c1"], prop)
        self.assertEqual([list(c["expr"].values()) for c in self.clips()], [[spec], [spec]])
        self.win.do_undo()

    def test_the_key_sheets_rows_have_the_menu(self):
        c = self.clips()[0]
        ks = self.win.keysheet.sheet
        got = []
        with mock.patch.object(ks, "menu_extender", lambda menu, ids, prop: got.append((ids, prop))), \
                mock.patch("kiasecut.ui.keysheet.QMenu.exec"):
            ks.only_animated = False
            self.win.keysheet.set_clip(c, 0, 30)
            n = next(i for i, it in enumerate(ks.items) if it[0] == "row" and ks.rows[it[1]]["k"] == "x")

            class E:
                def globalPos(self):
                    from PySide6.QtCore import QPoint
                    return QPoint(0, 0)
            ks._extrap_menu(E(), n)
        self.assertEqual(got, [(["c0"], "transform.x")])

    def test_a_tracks_lane_and_strip(self):
        from kiasecut import soundauto
        w = self.win
        track = w.proj["tracks"][0]["id"]
        lane = ("track", track, "gain")
        menu = QMenu()
        w.timeline.auto.follow_items(menu, lane)
        self.assertEqual(texts(menu)[:3], ["綁定全局參數", "自訂表達式…", "LFO…"])
        one = sound_follow._LaneNumber(w, lane)
        self.assertEqual((one.current(), one.range), (0.0, (-60.0, 12.0)))
        one.put(lfo.make(amp=3.0, rate=2.0))
        self.assertEqual(soundauto.followed(w.container(), lane)["amp"], 3.0)
        w.timeline.auto.show([lane])
        self.assertIn("LFO", w.timeline.auto._head_text(w.timeline.auto.found[0]) if w.timeline.auto.found else "LFO")
        w.do_undo()
        self.assertIsNone(soundauto.followed(w.container(), lane))
        menu = QMenu()
        w.timeline.auto.follow_items(menu, ("track", track, "muted"))
        self.assertEqual(texts(menu), [])

    def test_the_same_words_everywhere(self):
        menu = QMenu()
        self.win.number_menu(menu, ["c0"], "transform.x")
        self.assertEqual(texts(menu)[:3], ["綁定全局參數", "自訂表達式…", "LFO…"])


if __name__ == "__main__":
    unittest.main()
