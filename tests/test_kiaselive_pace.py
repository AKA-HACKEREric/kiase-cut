"""How much of the graphics card the KiaseLive editor's preview leaves to OBS's picture (kiaselive/pace.py, player.Worker.set_yields)."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut.i18n import tr  # noqa: E402
from kiasecut.ui import player  # noqa: E402
from kiaselive import follow, pace, show, wire  # noqa: E402

APP = QApplication.instance() or QApplication([])


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.j = pace.Judge()

    def hear(self, now, drawn, who=1, wanted=50):
        self.j.hear(who, wanted, drawn, now)
        return self.j.yields

    def fall(self, now, who=1):
        """Source who does not keep up; whether the preview holds back then."""
        for k in range(pace.TIMES):
            self.hear(now - (pace.TIMES - 1 - k) * 0.1, 20, who)
        return self.j.yields

    def test_nothing_is_held_back_while_obs_gets_its_frames(self):
        self.assertFalse(self.hear(0, 50) or self.hear(0.5, 49) or self.hear(1, 50))

    def test_a_hitch_is_nothing(self):
        """One half second with frames missing now and then (the project read again after an edit)."""
        for k in range(99):
            self.assertFalse(self.hear(k * 0.5, 40 if k % 3 == 0 else 50))
        self.assertFalse(self.hear(50, 40, who=1) or self.hear(50.1, 40, who=2))       # (one each of two sources)

    def test_held_back_until_it_has_kept_up_for_a_while(self):
        self.assertTrue(self.fall(0))
        for k in range(1, 6):
            self.assertTrue(self.hear(k * 0.5, 50))
        self.assertFalse(self.hear(pace.HOLD_S, 50))

    def test_longer_each_time_it_falls_behind_again(self):
        """(A scene that fits only while the preview holds back: it does not go to and fro every three seconds.)"""
        now, held = 0.0, []
        for _ in range(8):
            began = now
            self.assertTrue(self.fall(now))
            while self.hear(now, 50):
                now += 0.5
            held.append(now - began)
            now += 0.5
        self.assertEqual(held[:4], [3, 6, 12, 24])
        self.assertEqual(max(held), pace.MOST_S)
        now += pace.AGAIN_S
        self.fall(now)
        self.assertEqual(self.j.hold, pace.HOLD_S)

    def test_one_of_several(self):
        self.hear(0, 50, who=1)
        self.assertTrue(self.fall(0.2, who=2))
        self.assertTrue(self.hear(0.5, 50, who=1))

    def test_a_source_that_is_not_shown_any_more(self):
        self.fall(0)
        self.assertTrue(self.j.look(1))
        self.assertFalse(self.j.look(pace.GONE_S))

    def test_the_one_that_was_behind_goes(self):
        """Of two sources the one that kept up stays: what the other one asked for does not outlive it."""
        now = 0.0
        for _ in range(4):                                    # (fallen behind again and again: held back for a long time)
            self.fall(now)
            while self.hear(now, 50, who=1):
                now += 0.5
            now += 0.5
        self.assertTrue(self.fall(now))
        self.assertGreater(self.j.hold, 20)
        end = now + pace.GONE_S
        while now < end:
            now += 0.5
            self.hear(now, 50, who=2)
        self.assertFalse(self.j.yields)


class Slow:
    """In the place of Worker._show: takes so long, notes when."""

    def __init__(self, worker, takes):
        self.shown, self.takes, self.worker = [], takes, worker

    def __call__(self, pos):
        self.shown.append((time.monotonic(), pos, self.worker.view))
        time.sleep(self.takes)

    def since(self, at):
        return [s for s in self.shown if s[0] >= at]


class PreviewTests(unittest.TestCase):
    """The player's thread with a view that runs by itself; only the drawing is a stand-in."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.w = player.Worker()
        self.show = self.w._show = Slow(self.w, 0.02)
        self.w.set_view(self.view(), self.dir)
        thread = threading.Thread(target=self.w.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(self.w.stop)
        self.until(lambda: len(self.show.shown) > 3)

    @staticmethod
    def view(**more):
        return {"width": 64, "height": 36, "fps": 60.0, "duration_us": 10_000_000, "tracks": [], "live": True, **more}

    def until(self, true, seconds=10):
        end = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), end, "waited too long")
            time.sleep(0.002)

    def test_it_leaves_the_card_to_obs(self):
        """Another picture is begun only after the card was left alone for as long as its share says."""
        for to, period in (((8, 0.5), 1 / 8), ((0, 0.25), 0.02 / 0.25)):         # (so many a second; a share of the time)
            self.w.set_yields(to)
            n = len(self.show.shown) + 1                      # (one may be under way)
            self.until(lambda n=n: len(self.show.shown) >= n + 4)
            at = [s[0] for s in self.show.shown[n:]]
            self.assertGreaterEqual(at[-1] - at[0], (len(at) - 1) * period - player.WAKE_LATE_S - 0.005)
        self.w.set_yields(None)                               # (at once, not after the rest)
        self.assertEqual(self.w.rest_until, 0.0)
        n = len(self.show.shown)
        self.until(lambda: len(self.show.shown) >= n + 4)

    def test_the_newest_of_a_drag_is_drawn(self):
        """While it holds back, the steps of a drag in between are left out, never the last."""
        self.w.set_yields((4, 0.5))                           # (what is dragged: YIELD_DRAG_FPS all the same)
        n = len(self.show.shown)
        self.until(lambda: len(self.show.shown) > n)          # (its own just now: the next of those is a quarter of a second away)
        began, n, views = time.monotonic(), len(self.show.shown), []
        while len([s for s in self.show.shown[n:] if "step" in s[2]]) < 4:
            views.append(self.view(step=len(views)))
            self.w.set_view(views[-1], self.dir)
            time.sleep(0.004)
            self.assertLess(time.monotonic(), began + 10)
        self.assertLessEqual(self.w.ask_until, self.w.rest_until)
        self.until(lambda: self.show.shown[-1][2] is views[-1])
        self.assertGreater(len(views), len([s for s in self.show.shown[n:] if "step" in s[2]]))
        steps = [s for s in self.show.shown[n:] if "step" in s[2]]
        self.assertGreaterEqual(steps[-1][0] - steps[0][0], (len(steps) - 1) / player.YIELD_DRAG_FPS - player.WAKE_LATE_S - 0.005)

    def test_a_drag_does_not_wait_for_the_turn_of_a_still_picture(self):
        """At 4 pictures a second its first step was a quarter of a second behind."""
        w, began = player.Worker(), time.monotonic()          # (one whose thread does not run: nobody else writes into it)
        w.set_yields((4, 0.5))
        w._rest(began)
        self.assertAlmostEqual(w.rest_until - began, 1 / 4)
        self.assertAlmostEqual(w.ask_until - began, 1 / player.YIELD_DRAG_FPS)
        w.set_yields((15, 0.5))                               # (more often than that anyway: the same)
        w._rest(began)
        self.assertEqual(w.rest_until, w.ask_until)

    def test_every_step_of_a_drag_without_obs(self):
        """(Nobody else needs the card: as before.)"""
        view = self.view(step=0)
        self.w.user_input()
        self.w.set_view(view, self.dir)
        self.until(lambda: self.show.shown[-1][2] is view)
        self.assertEqual(self.w.rest_until, 0.0)

    def test_it_goes_on_while_the_mouse_is_at_work(self):
        """(It was held off meanwhile, once: the preview stood still for up to two seconds at a time.)"""
        n = len(self.show.shown)

        def more():
            self.w.user_input()
            return len(self.show.shown) >= n + 10
        self.until(more)

    def test_a_view_that_stands_still_is_drawn_when_it_is_asked_for(self):
        """KiaseCut's own previews: neither the mouse nor OBS holds them back."""
        self.w.set_yields((4, 0.5))
        view = self.view(live=False)
        self.w.set_view(view, self.dir)
        self.until(lambda: self.show.shown[-1][2] is view)
        for k in range(1, 6):
            self.w.user_input()
            self.w.request_seek(k)
            self.until(lambda k=k: self.show.shown[-1][1] == k)
            self.assertEqual(self.w._resting(), 0.0)


class HeavyTests(PreviewTests):
    """A picture that takes longer than the least there is to be of them."""

    def setUp(self):
        super().setUp()
        self.show.takes = 0.15                                # (longer than between two of a drag)

    def test_the_card_is_left_alone_at_least_half_the_time(self):
        self.w.set_yields((8, 0.5))
        n = len(self.show.shown) + 1
        view = None
        for k in range(200):
            self.w.user_input()
            view = self.view(step=k)
            self.w.set_view(view, self.dir)
            time.sleep(0.005)
        self.until(lambda: self.show.shown[-1][2] is view)
        at = [s[0] for s in self.show.shown[n:]]
        self.assertGreater(len(at), 2)
        self.assertGreaterEqual(at[-1] - at[0], (len(at) - 1) * 2 * 0.15 - player.WAKE_LATE_S - 0.01)


for _name in [n for n in dir(PreviewTests) if n.startswith("test_")]:
    setattr(HeavyTests, _name, None)                          # (those are of a picture that is quickly drawn)


class TogetherTests(unittest.TestCase):
    """An editor's window and a source's Show, joined as the two programs are."""

    def setUp(self):
        from kiaselive.window import LiveWindow
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        path = os.path.join(self.dir, "集合", "集合.kiasecut.json")
        self.win = LiveWindow()
        self.addCleanup(self.win.deleteLater)
        self.addCleanup(self.win.close)
        self.win.serve(path)
        self.win.show_scene({"project": path, "scene": "live1", "name": "一", "width": 640, "height": 360, "fps": 60.0})
        self.frames = [100, 100]                              # what OBS wants, what was drawn
        self.shown, self.air = True, wire.OFF_AIR
        for state in pace.STATES:                             # (each test begins with the rates of the start)
            self.win.settings().remove(state)
        self.s = show.Show({"project": path, "compound": "live1"}, 640, 360, 60.0)
        self.addCleanup(self.s.close)
        self.s.counts = lambda: (*self.frames, self.air) if self.shown else None

    def pump(self, true, seconds=20, drawn=0):
        end = time.time() + seconds
        while not true():
            self.assertLess(time.time(), end, "waited too long")
            APP.processEvents()
            self.frames[0] += 1
            self.frames[1] += drawn
            time.sleep(0.005)

    def test_the_editor_hears_it(self):
        worker = self.win.player.worker
        self.s.follow()
        self.pump(lambda: worker.yields)
        self.pump(lambda: not worker.yields, drawn=1)         # (it keeps up)
        self.pump(lambda: worker.yields)
        self.shown = False                                    # (OBS shows something else)
        self.pump(lambda: not worker.yields)
        self.assertEqual(len(self.win.teller.watchers), 1)    # (the connection that hears the changes is another one)

    def test_on_air_obs_goes_first(self):
        """Streaming or recording: few pictures; neither: the editor goes on nearly as before. As the user set it, at once."""
        worker, paces = self.win.player.worker, self.win.paces
        self.s.follow()
        idle, air = pace.RATES["75%"][1], pace.RATES["8"][1]
        self.pump(lambda: worker.yields == idle)
        self.air = wire.ON_AIR
        self.pump(lambda: worker.yields == air)
        paces.set_rate("obs_rate_air", "15")
        self.assertEqual(worker.yields, pace.RATES["15"][1])
        paces.set_rate("obs_rate_idle", "all")                # (the other state's: nothing now)
        self.assertEqual(worker.yields, pace.RATES["15"][1])
        self.air = wire.OFF_AIR
        self.pump(lambda: worker.yields is None)
        self.assertTrue(paces.judge.yields)
        self.air = 0                                          # (a plugin that does not say: as if it were neither)
        paces.set_rate("obs_rate_idle", "4")
        self.pump(lambda: worker.yields == pace.RATES["4"][1])

    def test_the_menu(self):
        menu = next(a.menu() for bar in self.win.menuBar().actions() for a in bar.menu().actions() if a.menu() and a.text() == tr("OBS 來不及時的預覽"))
        for sub, (state, (_words, first)) in zip([a.menu() for a in menu.actions()], pace.STATES.items()):
            checked = lambda: (sub.aboutToShow.emit(), [a.data() for a in sub.actions() if a.isChecked()])[1]
            self.assertEqual(checked(), [first])
            next(a for a in sub.actions() if a.data() == "30").trigger()
            self.assertEqual((self.win.paces.rate(state), checked()), ("30", ["30"]))
        self.win.settings().setValue("obs_rate_air", "what?")  # (of another version)
        self.assertEqual(self.win.paces.rate("obs_rate_air"), "8")

    def test_hidden_seen_again_and_gone(self):
        """OBS shows another scene for a while (the helper's connection stays), this one again, and is closed: the preview is let go
        each time. What looks whether a helper is still there had stopped with the first and was not started again."""
        worker = self.win.player.worker
        self.s.follow()
        self.pump(lambda: worker.yields)
        self.shown = False
        self.pump(lambda: not worker.yields and not self.win.paces.timer.isActive())
        self.shown = True
        self.pump(lambda: worker.yields)
        self.s.close()                                        # (or it crashed: nothing is said any more)
        self.pump(lambda: not worker.yields, seconds=6)

    def test_an_editor_opened_after_obs(self):
        """The helper looks for an editor in vain first; and the frames of that time are not held against anyone."""
        worker, path = self.win.player.worker, self.win.path
        self.win.server.close()
        self.s.follow()
        end = time.time() + 3 * pace.EVERY_S
        self.pump(lambda: time.time() > end)
        self.assertEqual((worker.yields, self.win.paces.judge.heard), (None, {}))
        self.win.serve(path)
        self.pump(lambda: worker.yields)

    def test_a_helper_started_again(self):
        """The one before is gone without a word, another takes its place, and keeps up."""
        worker = self.win.player.worker
        self.s.follow()
        self.pump(lambda: worker.yields)
        self.s.close()
        path = self.win.path
        again = show.Show({"project": path, "compound": "live1"}, 640, 360, 60.0)
        self.addCleanup(again.close)
        again.counts = lambda: (*self.frames, self.air)
        with mock.patch.object(pace.os, "getpid", lambda: 7):
            again.follow()
            self.pump(lambda: 7 in self.win.paces.judge.heard, drawn=1)
            self.pump(lambda: not worker.yields, seconds=8, drawn=1)

    def test_an_editor_from_before(self):
        """It does not say that it listens: nothing is sent to it (it would take that for 編輯)."""
        line = follow.Teller._line

        def old(teller):
            return line(teller).replace(b', "pace": 1', b"")
        self.win.teller._line = lambda: old(self.win.teller)
        asked = []
        self.win.show_scene = asked.append
        self.s.follow()
        self.pump(lambda: self.win.teller.watchers)
        end = time.time() + 3 * pace.EVERY_S
        self.pump(lambda: time.time() > end)
        self.assertEqual((asked, self.win.player.worker.yields, self.win.paces.judge.heard), ([], None, {}))


if __name__ == "__main__":
    unittest.main()
