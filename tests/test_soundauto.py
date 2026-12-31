"""自動化線 (soundauto.py, ui/autolanes.py) and 邊播邊錄 (ui/soundrec.py): the keyframes of faders, pans, 靜音 and the output's volume
are heard, edited on the lanes under the tracks with the mouse, and recorded while playing."""
import os
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import curves, dsp, edit, project, renderexport, soundauto, soundedit, soundfx  # noqa: E402
from kiasecut.ui import vfx_panel  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
import test_soundedit  # noqa: E402
import test_soundgraph  # noqa: E402
from test_soundgraph import REF, SR, rms  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
vfx_panel.Thumbs.get = vfx_panel.Thumbs.animation = lambda self, ref: None
S = 1_000_000
T, B, M = ("track", "t0"), ("bus", "b1"), ("master", "")


def keys(*points):
    return {"keys": [[int(t * S), v, 0.0, 0.0, 0.0, 0.0] for t, v in points]}


@unittest.skipUnless(dsp.available(), f"no sound library: {dsp.error()}")
class HeardTests(test_soundgraph.Base):
    """What is played and exported (both take it from the same engine)."""

    def one(self, **track):
        return self.view([dict({"clips": [self.clip("a", self.low)]}, **track)])

    def test_a_fader_with_keyframes_moves(self):
        v = self.one(gain=keys((0, 1.0), (1, 0.0)))
        self.assertTrue(soundfx.used(v))
        got = self.sound(v)
        self.assertAlmostEqual(rms(got, 0.05, 0.15) / REF, 0.9, delta=0.02)
        self.assertAlmostEqual(rms(got, 0.45, 0.55) / REF, 0.5, delta=0.02)
        self.assertAlmostEqual(rms(got, 0.85, 0.95) / REF, 0.1, delta=0.02)

    def test_it_is_the_same_from_the_middle(self):
        v = self.one(gain=keys((0, 1.0), (1, 0.0)), pan=keys((0, -1.0), (1, 1.0)))
        whole = self.sound(v)
        m = self.mixer(v)
        part = np.frombuffer(b"".join(m.mix(f, 30.0) for f in range(15, 24)), np.int16).reshape(-1, 2) / 32768.0
        np.testing.assert_allclose(part, whole[15 * 1600:24 * 1600], atol=2e-3)

    def test_a_pan_goes_from_side_to_side(self):
        got = self.sound(self.one(pan=keys((0, -1.0), (1, 1.0))))
        self.assertGreater(rms(got[:, 0], 0.05, 0.15), 4 * rms(got[:, 1], 0.05, 0.15))
        self.assertGreater(rms(got[:, 1], 0.85, 0.95), 4 * rms(got[:, 0], 0.85, 0.95))

    def test_muted_for_a_while_without_a_click(self):
        got = self.sound(self.one(muted=keys((0, False), (0.4, True), (0.7, False))))
        self.assertAlmostEqual(rms(got, 0.1, 0.35) / REF, 1.0, delta=0.02)
        self.assertLess(rms(got, 0.45, 0.65), 1e-4)
        self.assertAlmostEqual(rms(got, 0.75, 0.95) / REF, 1.0, delta=0.02)
        self.assertLess(np.abs(np.diff(got[:, 0])).max(), 0.02)          # (100 Hz at 0.25 moves 0.0033 a sample; a cut would jump 0.25)

    def test_the_output(self):
        v = self.one()
        v["master"] = {"gain": keys((0, 0.0), (1, 1.0))}
        v["master_gain"] = 0.1                                             # (what it was without keyframes: not on top of them)
        got = self.sound(v)
        self.assertAlmostEqual(rms(got, 0.45, 0.55) / REF, 0.5, delta=0.02)
        self.assertAlmostEqual(rms(got, 0.85, 0.95) / REF, 0.9, delta=0.02)

    def test_a_bus(self):
        v = self.view([{"clips": [self.clip("a", self.low)], "sends": [{"to": "b1"}]}], buses=[{"id": "b1", "name": "B", "gain": keys((0, 1.0), (1, 0.0))}])
        v["tracks"][0].pop("sends")
        soundedit.route_only(v, [("track", "t1")], "b1")
        got = self.sound(v)
        self.assertAlmostEqual(rms(got, 0.45, 0.55) / REF, 0.5, delta=0.02)


class ExportTests(test_soundgraph.Base):
    def test_a_file_has_them(self):
        """Every way out: the sound file of the whole project."""
        p = project.new(64, 36, 30.0)
        p["tracks"][:] = [{"id": "t0", "kind": "audio", "name": "A1", "clips": [self.clip("a", self.low)], "gain": keys((0, 1.0), (1, 0.0)),
                           "muted": keys((0, False), (0.7, True))}]
        p["master"] = {"gain": keys((0, 0.5), (1, 0.5))}
        project.link(p)
        out = os.path.join(self.tmp.name, "out.wav")
        renderexport.export(p, out, (64, 36), 30.0, 0, 29, {"crf": 20, "preset": "fast"}, cache_dir=os.path.join(self.tmp.name, "c"),
                            spec={"format": "wav"})
        with wave.open(out) as w:
            got = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, w.getnchannels()) / 32768.0
        self.assertAlmostEqual(rms(got, 0.05, 0.15) / REF, 0.45, delta=0.02)
        self.assertAlmostEqual(rms(got, 0.45, 0.55) / REF, 0.25, delta=0.02)
        self.assertLess(rms(got, 0.75, 0.95), 1e-3)


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.p = test_soundedit.make()
        soundedit.add_bus(self.p)
        self.b = ("bus", soundedit.buses(self.p)[0]["id"])

    def test_every_lane_reads_writes_and_clears(self):
        p = self.p
        for target in (T, self.b, M, ("clip", "c1")):
            soundedit.add_effect(p, target, "eq")
        soundedit.set_route(p, T, self.b[1], True)
        soundedit.set_route_level(p, T, self.b[1], -6.0, None, 0)
        n = 0
        for target in (T, self.b, M, ("clip", "c1")):
            for _title, lanes in soundauto.lanes_of(p, target):
                for lane in lanes:
                    sp = soundauto.spec(p, lane)
                    self.assertIsNotNone(sp, lane)
                    was = soundauto.get(p, p, lane)
                    self.assertFalse(curves.is_animated(was))
                    soundauto.toggle_key(p, p, lane, 0)
                    v = True if sp.switch else sp.clean(sp.value_at(0.3))
                    soundauto.set_value(p, p, lane, v, S)
                    self.assertEqual(soundauto.value(p, p, lane, S), v)
                    self.assertEqual(soundauto.value(p, p, lane, 0), was)
                    self.assertIn(lane, soundauto.keyed_lanes(p, target))
                    soundauto.toggle_key(p, p, lane, S)
                    soundauto.toggle_key(p, p, lane, 0)
                    self.assertAlmostEqual(soundauto.get(p, p, lane), was, places=4)
                    n += 1
        self.assertGreater(n, 60)

    def test_heights_and_values_are_each_other(self):
        for sp in (soundauto.spec(self.p, (*T, "gain")), soundauto.spec(self.p, (*T, "pan"))):
            for f in (0, 0.1, 0.5, 0.9, 1.0):
                self.assertAlmostEqual(sp.unit_of(sp.value_at(f)), f)
        self.assertEqual(soundauto.spec(self.p, (*T, "gain")).text(0.0), "-∞ dB")

    def test_recording_is_few_points_and_goes_back_to_the_curve(self):
        sp = soundauto.spec(self.p, (*T, "gain"))
        samples = [(S + i * 33_333, 1.0 - 0.5 * min(1.0, i / 30)) for i in range(61)]       # (down in a second, then held)
        got = soundauto.recorded(sp, keys((0, 0.8), (10, 0.8)), samples, 33_333)
        self.assertLess(len(got["keys"]), 9)
        for t, v in samples:
            self.assertAlmostEqual(curves.value(got, t), v, delta=0.03)
        self.assertAlmostEqual(curves.value(got, 0.5 * S), 0.8, delta=0.01)
        self.assertAlmostEqual(curves.value(got, 6 * S), 0.8, delta=0.01)
        fresh = soundauto.recorded(sp, 1.0, samples, 33_333)
        self.assertEqual(curves.value(fresh, 0), 1.0)
        self.assertAlmostEqual(curves.value(fresh, 9 * S), 0.5, places=3)

    def test_expanding_a_compound_keeps_its_faders(self):
        p = self.p
        c = edit.make_compound(p, p, ["c1"])
        inner = c["compound"]["tracks"][0]
        inner["gain"], inner["muted"] = keys((0, 1.0), (2, 0.5)), keys((0, False), (3, True))
        edit.move(p, c["id"], S, next(t["id"] for t in p["tracks"] if c in t["clips"]))
        edit.expand_compound(p, p, c["id"])
        t = next(t for t in p["tracks"] if any(x["id"] == "c1" or x["type"] == "audio" for x in t["clips"]) and t.get("gain"))
        self.assertEqual([(k[0], k[1]) for k in t["gain"]["keys"]], [(S, 1.0), (3 * S, 0.5)])
        self.assertEqual([k[0] for k in t["muted"]["keys"]], [S, 4 * S])


class Window(unittest.TestCase):
    def setUp(self):
        self.win = win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        p = test_soundedit.make()
        soundedit.add_bus(p)
        win.set_project(p)
        win.resize(1500, 900)
        win.show()
        win.set_audio_page(True)
        win.pos = 0
        self.down = False
        win.held_down = lambda: self.down
        self.views = []
        win.player.worker.set_view = lambda view, cache=None: self.views.append(view)
        self.tl, self.auto, self.rec = win.timeline, win.timeline.auto, win.sound_auto
        self.tl.resize(1200, 600)
        self.tl.px_per_s, self.tl.scroll_s = 100.0, 0.0
        self.tl._layout()

    def lane(self, what, target=T):
        self.auto.show([(*target, what)])
        return self.auto._of((*target, what))

    def get(self, what, target=T):
        return soundauto.get(self.win.proj, self.win.proj, (*target, what))

    def put(self, what, param, target=T):
        self.auto.edited.emit("移動自動化點", [((*target, what), param)])

    def at(self, s, t, v):
        """The place of (seconds, value) on lane s."""
        s = self.auto._of(s.lane)
        return QPointF(self.auto._x(s, t * S), self.auto._y(s, v))

    def mouse(self, kind, pos, mods=Qt.NoModifier, button=Qt.LeftButton):
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
        QApplication.sendEvent(self.tl, QMouseEvent(kind, pos, self.tl.mapToGlobal(pos), button if kind != QEvent.MouseMove else Qt.NoButton,
                                                    buttons, mods))

    def drag(self, a, b, mods=Qt.NoModifier):
        self.mouse(QEvent.MouseButtonPress, a, mods)
        for f in (0.3, 0.7, 1.0):
            self.mouse(QEvent.MouseMove, a + (b - a) * f, mods)
        self.mouse(QEvent.MouseButtonRelease, b, mods)

    def undos(self):
        return len(self.win.history.undo_stack)


class LaneTests(Window):
    def test_room_under_the_track(self):
        was, end = self.tl.row_h(1), self.tl.rows_end
        s = self.lane("gain")
        self.assertEqual(self.tl.row_h(1), was + s.h)
        self.assertEqual(self.tl.rows_end, end + s.h)
        self.assertEqual(self.tl.base_h(1), was)
        self.assertEqual(s.y, self.tl.tops[1] + was)
        c = self.tl.rows[1]["clips"][0]
        self.assertIs(self.tl._hit(QPointF(self.tl.header_w + 50, self.tl.tops[1] + 20))[1], c)
        self.assertIsNone(self.tl._hit(QPointF(self.tl.header_w + 50, s.y + 20))[1])
        self.auto.toggle(T)
        self.assertEqual(self.tl.row_h(1), was)
        self.auto.toggle(T)
        self.assertEqual(self.tl.row_h(1), was + s.h)
        self.tl.grab()
        state = self.tl.view_state()
        self.auto.lanes = []
        self.auto.refresh()
        self.tl.set_view_state(state)
        self.assertEqual(self.auto.lanes, [(*T, "gain")])

    def test_buses_and_master_at_the_bottom(self):
        self.assertEqual([n for _t, n, _y in self.auto.heads], ["Bus 1", "Master"])
        _t, _n, y = self.auto.heads[1]
        self.mouse(QEvent.MouseButtonPress, QPointF(40, y + 10))                      # (a click opens it: 主音量)
        self.mouse(QEvent.MouseButtonRelease, QPointF(40, y + 10))
        self.assertEqual(self.auto.lanes, [(*M, "gain")])
        self.win.set_audio_page(False)
        self.assertEqual([n for _t, n, _y in self.auto.heads], ["Master"])
        self.tl.grab()

    def test_add_move_and_delete_points(self):
        s = self.lane("pan")
        n = self.undos()
        self.mouse(QEvent.MouseButtonDblClick, self.at(s, 1.0, 0.5))
        self.assertEqual(self.undos(), n + 1)
        (k,) = self.get("pan")["keys"]
        self.assertEqual(k[0], S)
        self.assertAlmostEqual(k[1], 0.5, delta=0.02)
        self.mouse(QEvent.MouseButtonDblClick, self.at(s, 2.0, -0.5))
        self.drag(self.at(s, 2.0, -0.5), self.at(s, 3.0, 0.0), Qt.ControlModifier)
        got = self.get("pan")["keys"]
        self.assertEqual([k[0] for k in got], [S, 3 * S])
        self.assertAlmostEqual(got[1][1], 0.0, delta=0.05)
        self.assertEqual(self.undos(), n + 3)
        self.drag(self.at(s, 3.0, got[1][1]), self.at(s, 0.2, 0.0), Qt.ControlModifier)      # (never past the one before it)
        got = self.get("pan")["keys"]
        self.assertGreater(got[1][0], S)
        self.win.do_delete()
        self.assertEqual(len(self.get("pan")["keys"]), 1)
        self.assertTrue(self.win.proj["tracks"][0]["clips"])
        self.mouse(QEvent.MouseButtonDblClick, self.at(s, 1.0, self.get("pan")["keys"][0][1]))
        self.assertFalse(curves.is_animated(self.get("pan")))
        for _ in range(6):
            self.win.do_undo()
        self.assertEqual(self.get("pan"), 0.0)

    def test_drag_the_line(self):
        s = self.lane("gain")
        self.drag(self.at(s, 1.0, 1.0), self.at(s, 1.0, 0.5))                     # no points: the plain value
        self.assertAlmostEqual(self.get("gain"), 0.5, delta=0.03)
        self.put("pan", keys((0, -0.5), (2, 0.5)))
        s = self.lane("pan")
        self.drag(self.at(s, 1.0, 0.0), self.at(s, 1.0, 0.25))                    # between two: both of them
        got = self.get("pan")["keys"]
        self.assertAlmostEqual(got[0][1], -0.25, delta=0.03)
        self.assertAlmostEqual(got[1][1], 0.75, delta=0.03)
        a, b = got[0][1], got[1][1]
        self.drag(self.at(s, 1.0, (a + b) / 2), self.at(s, 1.0, 0.6), Qt.AltModifier)       # Alt: bent
        after = self.get("pan")
        self.assertEqual([after["keys"][0][1], after["keys"][1][1]], [a, b])
        self.assertAlmostEqual(curves.value(after, S), 0.6, delta=0.03)
        self.auto.sel = {(s.lane, 0)}
        i, side = self.auto._handles(self.auto._of(s.lane), after["keys"])[0]
        x, y = self.auto._handle_xy(self.auto._of(s.lane), after["keys"][i], side)
        self.drag(QPointF(x, y), QPointF(x + 30, y))
        self.assertGreater(self.get("pan")["keys"][0][4], after["keys"][0][4])
        # Shift: across or up and down alone, the other as it was before the drag - also pressed only in the middle of it
        for by, moves, stays in ((QPointF(-25, 9), 4, 5), (QPointF(9, -25), 5, 4)):
            for late in (False, True):
                k = self.get("pan")["keys"][0]
                at = QPointF(*self.auto._handle_xy(self.auto._of(s.lane), k, side))
                self.mouse(QEvent.MouseButtonPress, at)
                self.mouse(QEvent.MouseMove, at + by / 2, Qt.NoModifier if late else Qt.ShiftModifier)
                self.mouse(QEvent.MouseMove, at + by, Qt.ShiftModifier)
                self.mouse(QEvent.MouseButtonRelease, at + by, Qt.ShiftModifier)
                now = self.get("pan")["keys"][0]
                self.assertEqual(now[stays], k[stays])
                self.assertNotAlmostEqual(now[moves], k[moves], places=3)
                self.win.do_undo()

    def test_a_box_picks_points_of_several_lanes(self):
        a, b = self.lane("gain"), self.lane("pan")
        self.put("gain", keys((1, 1.0), (2, 0.5), (3, 1.0)))
        self.put("pan", keys((1, 0.0), (2, 0.5)))
        a, b = self.auto._of(a.lane), self.auto._of(b.lane)
        self.drag(QPointF(self.auto._x(a, 0.5 * S), a.y + 3), QPointF(self.auto._x(b, 2.5 * S), b.y + b.h - 2))
        self.assertEqual(len(self.auto.sel), 4)
        self.drag(self.at(b, 2.0, 0.5), self.at(b, 2.0, 0.5), Qt.ControlModifier)                     # (a click with Ctrl: no longer one of them)
        self.assertEqual(len(self.auto.sel), 3)
        self.auto.sel = {(a.lane, 2 * S), (b.lane, 2 * S)}
        self.drag(self.at(b, 2.0, 0.5), self.at(b, 2.5, 0.5))
        self.assertEqual([k[0] for k in self.get("gain")["keys"]], [S, 2.5 * S, 3 * S])
        self.assertEqual([k[0] for k in self.get("pan")["keys"]], [S, 2.5 * S])

    def test_copy_paste_and_shapes(self):
        s = self.lane("gain")
        self.put("gain", keys((0, 1.0), (1, 0.5)))
        self.auto.select_lane(self.auto._of(s.lane))
        self.win.do_copy()
        self.win.pos = self.tl.pos = 60
        self.win.do_paste()
        self.assertEqual([(k[0], k[1]) for k in self.get("gain")["keys"]], [(0, 1.0), (S, 0.5), (2 * S, 1.0), (3 * S, 0.5)])
        self.auto.shape((0.42, 0.0, 0.58, 1.0), {(s.lane, 0)})
        self.assertAlmostEqual(curves.value(self.get("gain"), S / 2), 0.75, places=3)
        self.assertGreater(curves.value(self.get("gain"), S / 4), 0.9)
        self.auto.shape(None, {(s.lane, S)})
        self.assertEqual(curves.value(self.get("gain"), 1.9 * S), 0.5)

    def test_a_switch(self):
        s = self.lane("muted")
        self.mouse(QEvent.MouseButtonDblClick, self.at(s, 1.0, True))
        self.assertEqual([(k[0], k[1]) for k in self.get("muted")["keys"]], [(0, False), (S, True)])
        self.assertFalse(self.tl.flag_on(self.tl.rows[1], "muted"))
        self.win.after_frame(None, 45)
        self.tl.set_position(45)
        self.assertTrue(self.tl.flag_on(self.tl.rows[1], "muted"))
        self.win.set_track_flags("muted", ["t0"], False)
        self.assertEqual([(k[0], k[1]) for k in self.get("muted")["keys"]], [(0, False), (S, True), (1.5 * S, False)])

    def test_a_clips_effect(self):
        eid = soundedit.add_effect(self.win.proj, ("clip", "c1"), "gain")
        self.win.rebuild()
        self.win.proj["tracks"][0]["clips"][0]["start_us"] = S
        self.win.rebuild()
        s = self.lane(f"fx:{eid}:gain", ("clip", "c1"))
        self.assertEqual((s.start, s.row), (S, "t0"))
        self.mouse(QEvent.MouseButtonDblClick, self.at(s, 1.0, -10.0))
        self.assertEqual(soundedit.effect(self.win.proj, ("clip", "c1"), eid)["params"]["gain"]["keys"][0][0], S)
        self.mouse(QEvent.MouseButtonDblClick, QPointF(self.auto._x(s, -0.5 * S), s.y + 20))        # (before the clip: nothing)
        self.assertEqual(len(soundedit.effect(self.win.proj, ("clip", "c1"), eid)["params"]["gain"]["keys"]), 1)

    def test_menus(self):
        """Every place's menu opens, and its choices do what they say."""
        from kiasecut.ui import autolanes
        seen = []

        def make(parent):
            menu = was(parent)
            menu.exec = lambda *_a: seen.append(menu)
            return menu
        was, autolanes.Menu = autolanes.Menu, make
        self.addCleanup(setattr, autolanes, "Menu", was)
        words = lambda: [a.text() for a in seen[-1].actions() if not a.isSeparator()]
        at = self.tl.mapToGlobal(self.tl.rect().topLeft())
        s = self.lane("gain")
        self.put("gain", keys((1, 1.0), (2, 0.5)))
        self.assertTrue(self.auto.menu(self.at(s, 1.0, 1.0), at))
        self.assertIn("刪除點", words())
        self.assertTrue(self.auto.menu(self.at(s, 1.5, 0.75), at))
        next(a for a in seen[-1].actions() if a.text() == "在這裡加一個點").trigger()
        self.assertEqual(len(self.get("gain")["keys"]), 3)
        self.assertAlmostEqual(curves.value(self.get("gain"), 1.5 * S), 0.75, delta=0.01)
        self.auto.menu(self.at(s, 1.5, 0.75), at)
        self.auto.menu(QPointF(self.tl.header_w + 300, s.y + s.h - 3), at)
        next(a for a in seen[-1].actions() if a.text() == "清除這條線的關鍵幀").trigger()
        self.assertFalse(curves.is_animated(self.get("gain")))
        self.auto.menu(QPointF(40, self.auto.heads[0][2] + 5), at)
        next(a for a in seen[-1].actions() if a.text() == "聲像").trigger()
        self.assertIn("pan", [x[2] for x in self.auto.lanes])
        self.auto.menu(QPointF(20, s.y + 10), at)
        next(a for a in seen[-1].actions() if a.text() == "全部收起").trigger()
        self.assertEqual([x for x in self.auto.lanes if x[:2] == T], [])

    def test_paints_with_everything_there(self):
        for what in ("gain", "pan", "muted"):
            self.lane(what)
        self.put("gain", keys(*[(i / 50, 0.5 + 0.4 * (i % 2)) for i in range(400)]))
        self.auto.select_lane(self.auto._of((*T, "gain")))
        self.auto.set_recording({(*T, "pan"): [(0, 0.0), (S, 0.5)]})
        self.assertFalse(self.tl.grab().isNull())
        self.auto.set_recording({})
        self.win.do_undo()


class MixerTests(Window):
    def strip(self, target=T):
        return self.win.audio_page.strips[target]

    def test_the_strip_follows_the_playhead_and_sets_points(self):
        self.put("gain", keys((0, 1.0), (2, 0.5)))
        self.put("pan", keys((0, -1.0), (2, 1.0)))
        strip = self.strip()
        self.win.after_frame(None, 30)
        self.assertAlmostEqual(strip.fader.value() / 10, 20 * np.log10(0.75), delta=0.1)
        self.assertEqual(strip.pan.value(), 0)
        self.assertEqual(strip.gain_key.text(), "◈")
        strip.gain_key.click()
        self.assertEqual(strip.gain_key.text(), "◆")
        strip.fader.setValue(-200)
        self.assertAlmostEqual(curves.value(self.get("gain"), S), 0.1, places=3)
        self.assertEqual(len(self.get("gain")["keys"]), 3)
        self.assertIn((*T, "gain"), [s.lane for s in self.auto.found] or [(*T, "gain")])

    def test_the_master(self):
        strip = self.strip(M)
        strip.fader.setValue(-60)
        self.assertAlmostEqual(self.win.proj["master_gain"], 10 ** (-6 / 20), places=3)
        strip.gain_key.click()
        self.assertTrue(curves.is_animated(self.get("gain", M)))
        self.assertIn((*M, "gain"), self.auto.lanes)                           # (its first point opens its lane)
        self.win.after_frame(None, 60)
        strip.fader.setValue(0)
        self.assertEqual([k[0] for k in self.get("gain", M)["keys"]], [0, 2 * S])
        self.win.after_frame(None, 30)
        self.assertAlmostEqual(self.win.meter.gain(), (10 ** (-6 / 20) + 1) / 2, delta=0.01)
        strip.gain_key.click()
        for t in (0, 30, 60):
            self.win.after_frame(None, t)
            strip.gain_key.click()
        self.assertFalse(curves.is_animated(self.get("gain", M)))

    def test_another_project_opened_inside_a_compound(self):
        c = self.win.apply_root("複合片段", lambda root: edit.make_compound(root, root, ["c1"]))
        self.win.path_ids = [c["compound_id"]]
        p = test_soundedit.make()
        p["master_gain"] = 0.5
        self.win.set_project(p)
        self.assertAlmostEqual(self.win.meter.gain(), 0.5, delta=0.01)

    def test_the_open_compound_is_undone(self):
        c = self.win.apply_root("複合片段", lambda root: edit.make_compound(root, root, ["c1"]))
        self.win.path_ids = [c["compound_id"]]
        self.win.do_undo()
        self.assertEqual(self.win.path_ids, [])
        self.assertAlmostEqual(self.win.meter.gain(), 1.0, delta=0.01)


class RecordTests(Window):
    def play(self, seconds):
        self.win.playing = True
        self.win.after_frame(None, round(seconds * self.win.fps))

    def record(self, move, a=1.0, b=2.0, release=None):
        self.play(a)
        self.down = True
        for i in range(31):
            self.play(a + (b - a) * i / 30)
            move(i / 30)
        release()
        self.down = False

    def fader(self, strip, lo=-200):
        strip.fader.setSliderDown(True)
        return lambda f: strip.fader.setValue(round(lo * f))

    def test_a_fader_with_keyframes(self):
        self.put("gain", keys((0, 1.0), (4, 1.0)))
        strip = self.win.audio_page.strips[T]
        n = self.undos()
        self.record(self.fader(strip), release=lambda: strip.fader.setSliderDown(False))
        self.assertEqual(self.undos(), n + 1)
        got = self.get("gain")
        self.assertLess(len(got["keys"]), 9)
        self.assertAlmostEqual(curves.value(got, 1.5 * S), 10 ** (-10 / 20), delta=0.03)
        self.assertAlmostEqual(curves.value(got, 2 * S), 0.1, delta=0.03)
        self.assertAlmostEqual(curves.value(got, 3 * S), 1.0, delta=0.03)          # (then as it was)
        self.assertEqual(self.auto.recording, {})
        self.win.do_undo()
        self.assertEqual(len(self.get("gain")["keys"]), 2)

    def test_without_keyframes_only_when_armed(self):
        strip = self.win.audio_page.strips[T]
        self.record(self.fader(strip), release=lambda: strip.fader.setSliderDown(False))
        self.assertAlmostEqual(self.get("gain"), 0.1, places=3)
        self.win.do_undo()
        self.win.audio_page.arm.setChecked(True)
        self.record(self.fader(strip), release=lambda: strip.fader.setSliderDown(False))
        got = self.get("gain")
        self.assertTrue(curves.is_animated(got))
        self.assertAlmostEqual(curves.value(got, 0.5 * S), 1.0, delta=0.02)
        self.assertAlmostEqual(curves.value(got, 3.5 * S), 0.1, delta=0.02)
        self.assertIn((*T, "gain"), self.auto.lanes)

    def test_stop_ends_it(self):
        self.put("gain", keys((0, 1.0), (4, 1.0)))
        strip = self.win.audio_page.strips[T]
        n = self.undos()
        move = self.fader(strip)
        self.down = True
        for i in range(10):
            self.play(1 + i / 30)
            move(i / 30)
        self.win.playing = False
        self.rec.cut()
        self.assertEqual(self.undos(), n + 1)
        move(1.0)
        strip.fader.setSliderDown(False)
        self.down = False
        self.assertEqual(self.undos(), n + 1)                                      # (the rest of that drag is nobody's)
        strip.fader.setValue(-30)
        self.assertEqual(self.undos(), n + 2)

    def test_going_round_the_loop(self):
        self.put("gain", keys((0, 1.0), (4, 1.0)))
        strip = self.win.audio_page.strips[T]
        n = self.undos()
        move = self.fader(strip)
        self.down = True
        for i in range(20):
            self.play(1 + i / 30)
            move(i / 30)
        self.play(0.0)
        self.assertEqual(self.undos(), n + 1)
        strip.fader.setSliderDown(False)
        self.down = False
        self.assertEqual(self.undos(), n + 1)

    def test_an_effects_slider_and_the_mute(self):
        page = self.win.audio_page
        eid = self.win.apply("新增聲音效果", soundedit.add_effect, T, "gain")
        page.select(T, eid)
        self.win.audio_page.arm.setChecked(True)
        _spin, slider, _key = next(b for b in page.chain.findChildren(type(page.chain).__mro__[1]) if getattr(b, "rows", None)).rows["gain"]
        slider.setSliderDown(True)

        def move(f):
            slider.setValue(round(500 * (1 - f)))
            slider.sliderMoved.emit(slider.value())
        self.record(move, release=lambda: slider.setSliderDown(False))
        self.assertTrue(curves.is_animated(self.get(f"fx:{eid}:gain")))
        self.play(3.0)
        page.strips[T].mute.click()
        self.assertEqual([(k[0], k[1]) for k in self.get("muted")["keys"]], [(0, False), (3 * S, True)])

    def test_the_pan_bar(self):
        self.put("pan", keys((0, 0.0), (4, 0.0)))
        bar = self.win.audio_page.strips[T].pan_bar
        bar.held = True

        def release():
            bar.held = False
            bar.done.emit(bar.value)
        self.record(lambda f: bar._go(round(60 * f)), release=release)
        self.assertAlmostEqual(curves.value(self.get("pan"), 2 * S), 0.6, delta=0.03)


if __name__ == "__main__":
    unittest.main()
