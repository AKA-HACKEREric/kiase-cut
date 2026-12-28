"""自動字幕 going on in the background (在背景下載) and 防手震 at work: what the user does meanwhile - another timeline, the clip moved and
undone, the same asked for again, the project closed, the program left. (That they go on at all: test_dialog_flows.py.)"""
import os
import copy
import subprocess
import sys
import threading
import time
import unittest
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_dialog_flows as flows  # noqa: E402  (first: it puts the tests' own home in place)
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QMessageBox, QProgressDialog, QPushButton  # noqa: E402

from kiasecut import autosub, edit, project, stabilize, tracking  # noqa: E402
from kiasecut.ui import ask, autosub_dialog, closedwindows, downloads, waitend  # noqa: E402
from kiasecut.ui.stabilize_dialog import Job  # noqa: E402
from kiasecut.ui.track_control import Task  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

S = flows.S


def wait_for(what, seconds=10):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        flows.turn(20)
    return bool(what())


class Work:
    """Stands in for a long piece of work on a thread: under way until go is set or it is told to stop."""

    def __init__(self, result, stopped):
        self.result, self.stopped = result, stopped
        self.go, self.under_way, self.told = threading.Event(), threading.Event(), threading.Event()
        self.calls = []
        self.deaf = False                                # (it waits for a program that does not answer: told to stop, it goes on)

    def __call__(self, *a, cancelled=None):
        self.calls.append(a)
        self.under_way.set()
        while not self.go.wait(0.02):
            if cancelled():
                self.told.set()
                if not self.deaf:
                    raise self.stopped
        return self.result(*a)


class BehindSubtitles(flows.Flow):
    def setUp(self):
        super().setUp()
        with wave.open(f"{self.dir}/talk.wav", "wb") as w:
            w.setparams((1, 2, 8000, 16000, "NONE", ""))
            w.writeframes(b"\0\0" * 16000)
        self.cid = self.project_with("talk.wav", kind="audio", duration_us=2 * S)["id"]
        self.m = downloads.manager()
        self.work = Work(lambda clips, *a: [(clips[0]["start_us"], clips[0]["start_us"] + S, "words")], autosub.Cancelled())
        self.addCleanup(lambda: turn_out(self.work))
        self.patch(self.m, "start", lambda key: None)
        self.patch(ask, "notice", lambda *a: None)
        self.patch(autosub, "program", lambda: "whisper-cli")
        self.patch(autosub, "has_model", lambda name: False)
        self.patch(autosub, "transcribe_clips", lambda clips, stream, lang, model, step, cancelled, prompt, vad:
                   self.work(clips, cancelled=cancelled))

    def background(self, track=None):
        """自動字幕, 開始, 在背景下載."""
        def run():
            dlg, = [d for d in self.dialogs(autosub_dialog.AutoSubDialog) if d.isVisible()]
            if track is not None:
                dlg.track.setCurrentIndex(dlg.track.findData(track))
                self.assertEqual(dlg.track.currentData(), track)
            dlg.start()
            dlg.background.click()
        QTimer.singleShot(50, run)
        self.win.do_auto_subtitles()

    def ended(self, state=downloads.DONE, error=""):
        for key in [downloads.model_key(n) for n in ("small", "medium", "large-v3-turbo", "vad")]:
            self.m.jobs[key] = mock.Mock(state=state, error=error, done=1, total=1)
            self.addCleanup(self.m.jobs.pop, key, None)
            self.m.finished.emit(key, state)

    def recognising(self):
        self.ended()
        self.assertTrue(wait_for(self.work.under_way.is_set))

    def words(self):
        """{timeline or compound: [(the track's id, the words, where they start)]}"""
        return {k: [(t["id"], c["text"]["content"], c["start_us"]) for t in comp["tracks"] for c in t["clips"] if c["type"] == "text"]
                for k, comp in self.win.proj["compounds"].items()}

    def nothing_left(self):
        flows.sweeps()
        self.assertEqual((self.dialogs(autosub_dialog.AutoSubDialog), closedwindows._kept), ([], {}))

    def said(self):
        return self.win.statusBar().currentMessage()

    # -- another timeline is opened meanwhile

    def test_the_words_go_into_the_timeline_they_were_asked_for(self):
        first = self.win.proj["active_timeline"]
        self.background()
        self.recognising()
        self.win.apply_root("新增時間線", edit.add_timeline)
        second = self.win.proj["active_timeline"]
        self.assertNotEqual(first, second)
        self.work.go.set()
        self.nothing_left()
        got = self.words()
        self.assertEqual([w for _t, w, _at in got[first]], ["words"])
        self.assertEqual(got[second], [])
        self.assertEqual(self.win.proj["active_timeline"], second, "the user is left where they are")
        self.assertIn(project.timeline(self.win.proj, first)["name"], self.said(), "and told where the words went")
        self.win.do_undo()
        self.assertEqual(self.words()[first], [], "(one step to undo)")

    def test_a_chosen_track_is_that_of_its_own_timeline(self):
        first = self.win.proj["active_timeline"]
        track = self.win.apply("新增軌道", edit.add_track, "video")["id"]
        self.background(track)
        self.recognising()
        self.win.apply_root("新增時間線", edit.add_timeline)
        second = self.win.proj["active_timeline"]
        while track not in [t["id"] for t in self.win.proj["tracks"]]:
            self.win.apply("新增軌道", edit.add_track, "video")
        self.work.go.set()
        self.nothing_left()
        got = self.words()
        self.assertEqual((got[first], got[second]), ([(track, "words", 0)], []))

    def test_the_compound_they_were_asked_for_in_is_left(self):
        kid = self.win.apply_root("新增", edit.add_compound)
        self.win.proj["compounds"][kid]["tracks"] = project.new(320, 180, 10)["tracks"]
        top = self.win.proj["active_timeline"]
        self.win.open_compound_entry(kid)
        c = self.win.apply("放", lambda level: edit.add_track(level, "audio")["clips"].append(
            dict(edit.find(self.win.proj, self.cid)[1], id="talk2")) or edit.find(level, "talk2")[1])
        self.win.timeline.select(edit.find(self.win.container(), c["id"])[1])
        self.background()
        self.recognising()
        self.win.open_tab(top)
        self.work.go.set()
        self.nothing_left()
        got = self.words()
        self.assertEqual(([w for _t, w, _at in got[kid]], got[top]), (["words"], []))
        self.assertGreaterEqual(self.win.proj["compounds"][kid]["duration_us"], S)

    def test_a_timeline_that_was_deleted(self):
        first = self.win.proj["active_timeline"]
        self.background()
        self.recognising()
        self.win.apply_root("新增時間線", edit.add_timeline)
        self.win.apply_root("刪除時間線", edit.delete_timeline, first)
        self.work.go.set()
        self.nothing_left()
        self.assertEqual([w for level in self.words().values() for w in level], [])
        self.assertIn("沒有放進去", self.said())

    # -- the clip is moved meanwhile

    def test_a_clip_moved_and_undone_is_where_the_project_has_it(self):
        self.background()
        self.win.apply("移動", lambda level: edit.find(level, self.cid)[1].update(start_us=5 * S))
        self.win.do_undo()
        self.recognising()
        self.work.go.set()
        self.nothing_left()
        self.assertEqual([at for level in self.words().values() for _t, _w, at in level], [0])

    def test_a_clip_that_is_moved_takes_its_words_with_it(self):
        self.background()
        self.win.apply("移動", lambda level: edit.find(level, self.cid)[1].update(start_us=5 * S))
        self.recognising()
        self.work.go.set()
        self.nothing_left()
        self.assertEqual([at for level in self.words().values() for _t, _w, at in level], [5 * S])

    def test_a_clip_that_was_deleted(self):
        self.background()
        self.win.apply("刪除", lambda level: [t["clips"].clear() for t in level["tracks"]])
        self.ended()
        self.nothing_left()
        self.assertEqual(self.work.calls, [])
        self.assertIn("已經不在", self.said())

    # -- the download ends as the notice is read

    def test_a_download_that_fails_while_the_notice_is_open(self):
        def notice(_parent, key, *_a):
            self.assertEqual(key, "background_download")
            self.ended(downloads.FAILED, "boom")
            flows.turn()
            seen.append(self.said())
        seen = []
        self.patch(ask, "notice", notice)
        self.background()
        self.nothing_left()
        self.assertIn("boom", seen[0], "it is said")

    def test_a_download_that_is_done_while_the_notice_is_open(self):
        def notice(*_a):
            self.work.go.set()
            self.recognising()
            flows.turn(200)
        self.patch(ask, "notice", notice)
        self.background()
        self.nothing_left()
        self.assertEqual([w for level in self.words().values() for _t, w, _at in level], ["words"])

    # -- asked for again

    def again(self, press):
        """自動字幕 pressed while one is under way: the question's button `press`. What the question said."""
        said = []

        def answer():
            box = next((b for b in self.dialogs(QMessageBox) if b.isVisible()), None)
            other = next((d for d in self.dialogs(autosub_dialog.AutoSubDialog) if d.isVisible()), None)
            if other is not None:
                other.reject()
            if box is not None:
                said.append(box.text())
                next(b for b in box.buttons() if b.text() == press).click()
        QTimer.singleShot(50, answer)
        self.win.do_auto_subtitles()
        self.assertEqual(len(said), 1, "it says that one is under way")
        return said[0]

    def test_asked_for_again_there_is_one(self):
        self.background()
        self.again("繼續")
        self.recognising()
        self.again("繼續")
        self.assertEqual(len(self.dialogs(autosub_dialog.AutoSubDialog)), 1)
        self.work.go.set()
        self.nothing_left()
        self.assertEqual((len(self.work.calls), [w for level in self.words().values() for _t, w, _at in level]), (1, ["words"]))

    def test_the_one_under_way_can_be_stopped(self):
        self.background()
        self.recognising()
        self.again("停止")
        self.assertTrue(self.work.told.is_set())
        self.nothing_left()
        self.assertEqual([w for level in self.words().values() for w in level], [])
        self.work.go.set()
        self.background()                                  # (and another can be asked for)
        self.ended()
        self.nothing_left()
        self.assertEqual([w for level in self.words().values() for _t, w, _at in level], ["words"])

    def test_stopped_while_it_downloads_the_download_stops_too(self):
        cancelled = []
        self.patch(self.m, "cancel", cancelled.append)
        self.background()
        self.again("停止")
        self.assertIn(downloads.model_key("vad"), cancelled)
        self.nothing_left()

    # -- the project is closed

    def test_closing_the_project_stops_it(self):
        self.background()
        self.recognising()
        worker = self.dialogs(autosub_dialog.AutoSubDialog)[0].worker
        self.win.dirty = False
        self.assertTrue(self.win.close_project())
        self.assertTrue(self.work.told.is_set())
        self.assertFalse(worker.isRunning(), "waited for: Qt ends the program when a running thread is let go of")
        del worker
        self.nothing_left()

    def test_closing_the_project_while_it_downloads(self):
        cancelled = []
        self.patch(self.m, "cancel", cancelled.append)
        self.background()
        self.win.dirty = False
        self.assertTrue(self.win.close_project())
        self.nothing_left()
        self.assertEqual(cancelled, [], "(the model is the computer's, not the project's: it goes on)")
        self.ended()
        flows.turn()
        self.assertEqual(self.work.calls, [])

    def test_another_project_opened_stops_it(self):
        self.background()
        self.recognising()
        self.win.dirty = False
        self.win.set_project(project.new(320, 180, 10))
        self.assertTrue(self.work.told.is_set())
        self.nothing_left()


    def test_done_just_as_another_project_opens(self):
        """The words are on their way to the window (its event loop has not come to them yet): not into the project opened now."""
        self.background()
        self.recognising()
        worker = self.dialogs(autosub_dialog.AutoSubDialog)[0].worker
        self.work.go.set()
        self.assertTrue(worker.wait(5000))
        del worker
        self.win.dirty = False
        self.win.set_project(project.new(320, 180, 10))
        self.nothing_left()
        self.assertEqual([w for level in self.words().values() for w in level], [])

    def test_a_thread_that_does_not_stop_in_time(self):
        """Its dialog is left (Qt ends the program when a running thread is let go of), and closing asks again without harm."""
        self.background()
        self.recognising()
        self.work.deaf = True
        dlg, = self.dialogs(autosub_dialog.AutoSubDialog)
        said = answer_waiting(self, lambda d: d.go.click())
        closedwindows.stop(self.win)
        closedwindows.stop(self.win)
        self.assertEqual(said, ["正在停止：自動字幕的辨識"])                    # (once)
        flows.turn()
        self.assertEqual(list(closedwindows._kept.values()), [dlg])
        del dlg
        self.work.go.set()
        self.assertTrue(wait_for(lambda: not waitend._parked))
        self.nothing_left()

    def test_the_one_under_way_is_stopped_and_does_not_answer(self):
        self.background()
        self.recognising()
        self.work.deaf = True
        said = answer_waiting(self, lambda d: d.go.click())
        self.again("停止")
        self.assertEqual(said, ["正在停止：自動字幕的辨識"])
        self.work.go.set()
        self.assertTrue(wait_for(lambda: not waitend._parked))
        self.nothing_left()
        self.assertEqual([w for level in self.words().values() for w in level], [])


class Steady(flows.Flow):
    """防手震: its analysis runs behind a progress window that does not hold the program."""

    def setUp(self):
        super().setUp()
        self.cid = self.project_with("v.mp4", kind="video", width=320, height=180, duration_us=2 * S)["id"]
        self.work = Work(lambda clip, fps: [[0, 0.0, 0.0, 0.0, 1.0], [S, 0.1, 0.0, 0.0, 1.0]], stabilize.StabilizeError("停止了"))
        self.addCleanup(lambda: turn_out(self.work))

        def analyse(clip, fps, progress=None, cancelled=None, reading=None):
            progress(1, 2)
            return self.work(clip, fps, cancelled=cancelled)
        self.patch(stabilize, "analyse", analyse)

    def start(self):
        self.win.do_stabilize(self.cid)
        self.assertTrue(wait_for(self.work.under_way.is_set))
        flows.sweeps()

    def effects(self):
        return edit.find(self.win.proj, self.cid)[1].get("effects") or []

    def nothing_left(self):
        flows.sweeps()
        self.assertEqual((self.dialogs(QProgressDialog), closedwindows._kept), ([], {}))

    def test_it_is_put_on_the_clip(self):
        self.start()
        self.assertEqual([d.value() for d in self.dialogs(QProgressDialog)], [50])
        self.work.go.set()
        self.assertTrue(wait_for(self.effects))
        self.nothing_left()

    def test_stopped_by_hand(self):
        self.start()
        self.dialogs(QProgressDialog)[0].findChild(QPushButton).click()
        self.assertTrue(wait_for(self.work.told.is_set))
        self.nothing_left()
        self.assertEqual(self.effects(), [])
        self.assertIn("停止了", self.win.statusBar().currentMessage())

    def test_done_just_as_the_project_closes(self):
        self.start()
        job = self.dialogs(QProgressDialog)[0].job
        self.work.go.set()
        self.assertTrue(job.wait(5000))
        del job
        with mock.patch.object(self.win, "apply") as applied:
            self.win.dirty = False
            self.assertTrue(self.win.close_project())
            self.nothing_left()
        applied.assert_not_called()

    def test_closing_the_project_stops_it(self):
        self.start()
        self.win.dirty = False
        self.assertTrue(self.win.close_project())
        self.assertTrue(self.work.told.is_set())
        self.nothing_left()


    # -- another timeline is open once it is done

    def said(self):
        return self.win.statusBar().currentMessage()

    def test_it_goes_to_the_clip_it_was_asked_for(self):
        """... which is on a timeline that is not the open one now: all of it was thrown away."""
        first = self.win.proj["active_timeline"]
        self.start()
        self.win.apply_root("新增時間線", edit.add_timeline)
        self.assertNotEqual(first, self.win.proj["active_timeline"])
        self.work.go.set()
        self.assertTrue(wait_for(lambda: "防手震" in self.said()))
        self.assertEqual(self.said(), f"防手震好了，放在「{project.timeline(self.win.proj, first)['name']}」裡的片段上")
        clip = edit.find(self.win.proj["compounds"][first], self.cid)[1]
        self.assertEqual([len(e["analysis"]["frames"]) for e in clip["effects"]], [2])
        self.nothing_left()
        self.win.do_undo()                                 # (one step)
        self.assertFalse(edit.find(self.win.proj["compounds"][first], self.cid)[1].get("effects"))

    def test_the_clip_is_gone(self):
        self.start()
        self.win.apply("刪除", lambda level: edit.delete(level, self.cid))
        self.work.go.set()
        self.assertTrue(wait_for(lambda: "防手震" in self.said()))
        self.assertEqual(self.said(), "防手震分析好了，但原本的片段已經不在，沒有放進去")
        self.nothing_left()

    def test_the_clip_was_changed_meanwhile(self):
        """What was worked out is of other pictures then: put there all the same, the whole clip was moved against its own shake."""
        level, cid = lambda: self.win.container(), self.cid

        def change(**what):
            self.win.apply("改", lambda lv: edit.find(lv, cid)[1].update(what))
        media = dict(edit.find(level(), cid)[1]["media"], path="/other.mp4")
        for name, do in (("cut at its beginning", lambda: change(source_start_us=S // 2, duration_us=3 * S // 2, start_us=S // 2)),
                         ("twice as fast", lambda: change(speed=2.0, duration_us=S)),
                         ("another file", lambda: change(media=media)),
                         ("longer", lambda: change(duration_us=5 * S // 2))):
            with self.subTest(name):
                self.work.go.clear()
                self.work.under_way.clear()
                self.start()
                do()
                self.work.go.set()
                self.assertTrue(wait_for(lambda: "改過" in self.said()), self.said())
                self.assertEqual(self.effects(), [])
                self.nothing_left()
                self.win.do_undo()
                self.win.statusBar().clearMessage()

    def test_the_clip_was_moved_or_cut_at_its_end(self):
        self.start()
        self.win.apply("移動", lambda lv: edit.find(lv, self.cid)[1].update(start_us=3 * S, duration_us=S))
        self.work.go.set()
        self.assertTrue(wait_for(self.effects))
        self.nothing_left()

    def test_asked_for_again(self):
        """The first one ends: only what was asked for last is put on the clip."""
        self.start()
        self.work.under_way.clear()
        self.work.told.clear()
        self.start()
        self.assertTrue(self.work.told.is_set())
        self.assertEqual(len(self.dialogs(QProgressDialog)), 1)
        self.work.go.set()
        self.assertTrue(wait_for(self.effects))
        self.assertEqual(len(self.effects()), 1)
        self.nothing_left()

    # -- its ffmpeg does not answer

    def test_closing_says_what_it_waits_for(self):
        """... and goes on by itself once that has ended."""
        self.start()
        self.work.deaf = True
        said = answer_waiting(self, lambda d: self.work.go.set())
        self.win.dirty = False
        self.assertTrue(self.win.close_project())
        self.assertEqual(said, ["正在停止：防手震的分析"])
        self.nothing_left()
        self.assertEqual(waitend._parked, [])

    def test_closing_without_waiting(self):
        """不等了: the project closes at once, the program after it without asking again, and the thread is held until it has ended."""
        self.start()
        self.work.deaf = True
        said = answer_waiting(self, lambda d: d.go.click())
        self.win.dirty = False
        began = time.monotonic()
        self.assertTrue(self.win.close_project())
        self.win.close()
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(said, ["正在停止：防手震的分析"])
        flows.sweeps()
        self.assertEqual((len(waitend._parked), len(closedwindows._kept)), (1, 1))
        self.assertEqual([d for d in self.dialogs(QProgressDialog) if d.isVisible()], [])
        self.work.go.set()
        self.assertTrue(wait_for(lambda: not waitend._parked))
        self.nothing_left()

    def test_leaving_with_other_work_that_does_not_end(self):
        go = threading.Event()
        self.addCleanup(go.set)
        self.win.run_task("複製素材", lambda progress: go.wait(60), lambda r: None, lambda m: None)
        self.win.dirty = False
        self.assertTrue(self.win.close_project())
        said = answer_waiting(self, lambda d: d.go.click())
        self.win.close()
        self.assertEqual(said, ["等它做完：複製素材（按「不等了」會中斷）"])       # (by its name, and not that it is told to stop: nothing tells it)
        self.assertEqual(len(waitend._parked), 1)
        go.set()
        self.assertTrue(wait_for(lambda: not waitend._parked))


class Following(flows.Flow):
    """動態追蹤: it follows the points on a thread, and the window stays free."""

    def setUp(self):
        super().setUp()
        self.cid = self.project_with("v.mp4", kind="video", width=320, height=180, duration_us=2 * S)["id"]
        self.work = Work(lambda *a: ([(0, [[0.5, 0.5, 1.0]]), (S // 2, [[0.6, 0.5, 1.0]])], "end"), None)
        self.addCleanup(lambda: turn_out(self.work))

        def track(clip, data, t0, t1, fps, progress=None, cancelled=None, reading=None):
            progress(S // 2, [[0.6, 0.5, 1.0]])
            try:
                return self.work(clip, cancelled=cancelled)
            except TypeError:                              # (told to stop: raise None)
                return [(0, [[0.5, 0.5, 1.0]])], "cancelled"
        self.patch(tracking, "track", track)
        self.control = self.win.track_control

    def start(self):
        self.win.timeline.select(edit.find(self.win.container(), self.cid)[1])
        self.win.seek(0)
        self.work.under_way.clear()
        self.control.start(1, False)
        self.assertTrue(wait_for(self.work.under_way.is_set))
        flows.turn()

    def track_of(self, level=None):
        return edit.find(level or self.win.container(), self.cid)[1].get("track")

    def said(self):
        return self.win.statusBar().currentMessage()

    def close(self):
        self.win.dirty = False
        return self.win.close_project()

    def test_it_goes_to_its_clip_when_another_timeline_is_open(self):
        """All of it was lost ("clip c2af not found"); and the playhead of the other timeline is left alone."""
        first = self.win.proj["active_timeline"]
        self.start()
        self.win.apply_root("新增時間線", edit.add_timeline)
        with mock.patch.object(self.win, "seek") as moved:
            self.control._found(self.control.task, S, [[0.7, 0.5, 1.0]])
            self.assertIsNone(self.win.preview.track_view)
            self.work.go.set()
            self.assertTrue(wait_for(lambda: self.control.task is None))
        moved.assert_not_called()
        self.assertEqual(self.said(), f"追蹤好了，放在「{project.timeline(self.win.proj, first)['name']}」裡的片段上")
        self.assertEqual(len(self.track_of(self.win.proj["compounds"][first])["samples"]), 3)
        self.win.do_undo()                                 # (one step)
        self.assertIsNone(self.track_of(self.win.proj["compounds"][first]))

    def test_the_clip_was_changed_meanwhile(self):
        self.start()
        self.win.apply("剪", lambda lv: edit.find(lv, self.cid)[1].update(source_start_us=S // 2, duration_us=S))
        self.work.go.set()
        self.assertTrue(wait_for(lambda: self.control.task is None))
        self.assertIn("改過", self.said())
        self.assertIsNone(self.track_of())

    def test_closing_the_project_stops_it(self):
        """It went on, and moved the playhead of the project opened after it."""
        self.start()
        task = self.control.task
        self.assertTrue(self.close())
        self.assertTrue(self.work.told.is_set())
        self.assertEqual((self.control.task, self.control.live, task.isRunning()), (None, None, False))

    def test_another_project_is_opened(self):
        self.start()
        self.win.dirty = False
        self.win.set_project(project.new(320, 180, 10.0))
        self.assertTrue(self.work.told.is_set())
        self.assertIsNone(self.control.task)

    def test_not_before_the_question_is_answered(self):
        """要不要存檔: 取消 - the project stays, and so does the tracking."""
        self.start()
        with mock.patch.object(self.win, "maybe_save", lambda: False):
            self.win.close()
        self.assertFalse(self.work.told.is_set())
        self.work.go.set()
        self.assertTrue(wait_for(lambda: self.control.task is None))
        self.assertEqual(len(self.track_of()["samples"]), 2)

    def test_not_waited_for_and_the_same_project_opened_again(self):
        """Its result came into the project opened anew, and took the playhead along."""
        proj = copy.deepcopy(self.win.proj)
        self.start()
        self.work.deaf = True
        said = answer_waiting(self, lambda d: d.go.click())
        self.assertTrue(self.close())
        self.assertEqual(said, ["正在停止：動態追蹤"])
        self.win.set_project(project.link(proj))
        self.win.dirty = False
        with mock.patch.object(self.win, "seek") as moved:
            self.work.go.set()
            self.assertTrue(wait_for(lambda: not waitend._parked))
            flows.turn(200)
        moved.assert_not_called()
        self.assertEqual((self.track_of(), self.win.dirty), (None, False))
        self.work.deaf = False                             # (and it can be tracked again)
        self.start()
        self.assertTrue(wait_for(lambda: self.control.task is None))
        self.assertEqual(len(self.track_of()["samples"]), 2)


    def test_the_one_before_ends_while_another_is_at_work(self):
        self.start()
        self.work.deaf = True
        old = self.control.task
        answer_waiting(self, lambda d: d.go.click())
        proj = copy.deepcopy(self.win.proj)
        self.assertTrue(self.close())
        self.win.set_project(project.link(proj))
        self.start()
        new, samples = self.control.task, len(self.control.live["data"]["samples"])
        self.control._found(old, S, [[0.9, 0.9, 1.0]])
        self.control._done(old, [(S, [[0.9, 0.9, 1.0]])], "end", "")
        self.assertIs(self.control.task, new)
        self.assertEqual((len(self.control.live["data"]["samples"]), self.track_of()), (samples, None))


class Closing(flows.Flow):
    """What the closing window tells to stop, and waits for."""

    def test_the_small_pictures_and_the_preview(self):
        """Both are told, and both waited for: a thread that runs when its window goes takes the program with it."""
        videos, stop, runs = self.win.layer_videos, self.win.player.stop, [True]
        self.patch(videos, "stop", lambda: None)
        self.patch(videos, "runs", lambda: runs[0])
        self.patch(self.win.player, "stop", lambda: None)

        def let_go(_dialog):
            runs[0] = False
            stop()
        said = answer_waiting(self, let_go)
        self.win.close()
        self.assertEqual(said, ["正在停止：預覽、圖層的縮圖"])
        self.assertFalse(self.win.player.thread.isRunning())

    def test_they_are_told(self):
        for owner in (self.win.layer_videos, self.win.player):
            told = mock.Mock(side_effect=owner.stop)
            self.patch(owner, "stop", told)
            owner.told = told
        self.win.close()
        self.win.layer_videos.told.assert_called_once()
        self.win.player.told.assert_called_once()

    def test_what_goes_on_without_a_project(self):
        """Begun after the project was closed, or left then: the closing window stops it too."""
        asked = []

        class Behind(QProgressDialog):
            def stop_behind(self):
                asked.append(self)
        closedwindows.keep(Behind(self.win))
        self.win.close()
        self.assertEqual(len(asked), 1)

    def test_another_project_forgets_the_small_pictures(self):
        videos = self.win.layer_videos
        videos.asked["key"] = {"c1"}
        videos.failed["key"] = videos.pictures["key"] = None
        self.win.set_project(project.new(320, 180, 10.0))
        self.assertEqual((dict(videos.asked), videos.failed, dict(videos.pictures)), ({}, {}, {}))


class WholeProgram(unittest.TestCase):
    """The program as it is started (main_window.run), left while work does not answer: it ends, by itself and well."""

    CODE = """
import os, sys, threading
sys.path.insert(0, {root!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tests
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from kiasecut.ui import main_window as mw, splash, waitend
mw.MainWindow.show_project_manager = mw.MainWindow.offer_start_guide = lambda self, *a, **k: None
real, timer = QApplication.exec, []

def look():
    app = QApplication.instance()
    for w in app.topLevelWidgets():
        if isinstance(w, waitend.WaitDialog) and w.isVisible():
            print(w.what.text(), flush=True)
            w.go.click()
        elif isinstance(w, mw.MainWindow) and not timer[1:]:
            timer.append(w)
            w.run_task("複製素材", lambda progress: threading.Event().wait(100), print, print)
            QTimer.singleShot(300, lambda w=w: (w.close(), app.quit()))

def run(*_a):
    timer.append(QTimer(interval=50))
    timer[0].timeout.connect(look)
    timer[0].start()
    return real()
QApplication.exec = staticmethod(run)
sys.exit(mw.run([]))
"""

    def test_left_with_work_that_does_not_end(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run([sys.executable, "-c", self.CODE.format(root=root)], capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ, PYTHONUTF8="1"), timeout=90)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "等它做完：複製素材（按「不等了」會中斷）"), r.stderr[-1500:])


class Leaving(unittest.TestCase):
    """The end of the program while a thread runs: Qt aborts when that is let go of (Linux SIGABRT, Windows 0xC0000409)."""

    CODE = """
import atexit, os, sys, threading
sys.path.insert(0, {root!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tests
from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QApplication
from kiasecut.ui import waitend
app = QApplication([])
class Stuck(QThread):
    def run(self):
        threading.Event().wait(60)
job = Stuck()
{start}
atexit.register(lambda: print("at the end", flush=True))
QTimer.singleShot(50, app.quit)
sys.exit(waitend.leave(app.exec()) or 3)
"""

    def run_it(self, start):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run([sys.executable, "-c", self.CODE.format(root=root, start=start)], capture_output=True, text=True, timeout=60)

    def test_with_a_thread_that_runs(self):
        for start in ("job.start(); waitend.park(job.isRunning, lambda: None, job)", "job.start()"):       # (also one nobody thought of)
            with self.subTest(start):
                r = self.run_it(start)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, "at the end"), r.stderr[-800:])

    @unittest.skipUnless(sys.platform.startswith("linux") and find_ffmpeg(), "Linux (Windows ends them by itself: winjob.py)")
    def test_an_ffmpeg_that_does_not_answer_goes_too(self):
        """... and nothing else that was started."""
        r = self.run_it("import subprocess\nfrom kiasecut.build import find_ffmpeg\n"
                        "a = subprocess.Popen([find_ffmpeg(), '-v', 'error', '-re', '-f', 'lavfi', '-i', 'testsrc', '-f', 'null', '-'], stdin=subprocess.DEVNULL)\n"
                        "b = subprocess.Popen(['sleep', '20'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                        "print(a.pid, b.pid, flush=True)")
        a, b = map(int, r.stdout.split("\n")[0].split())

        def there(pid):
            try:
                with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
                    return f.read().rpartition(")")[2].split()[0] != "Z"
            except OSError:
                return False
        self.assertTrue(wait_for(lambda: not there(a)))
        self.assertTrue(there(b))
        os.kill(b, 9)

    @unittest.skipUnless(sys.platform.startswith("linux") and find_ffmpeg(), "Linux (Windows ends them by itself: winjob.py)")
    def test_an_ffmpeg_that_was_only_just_started_goes_too(self):
        """For a moment the system does not say what it is: on a busy computer one in thirty was missed. That moment is made here."""
        r = self.run_it("import io, subprocess\nfrom kiasecut.build import find_ffmpeg\n"
                        "p = subprocess.Popen([find_ffmpeg(), '-v', 'error', '-re', '-f', 'lavfi', '-i', 'testsrc', '-f', 'null', '-'], stdin=subprocess.DEVNULL)\n"
                        "asked = []\n"
                        "def nameless(path, *a, **k):\n"
                        "    if path == f'/proc/{p.pid}/cmdline' and len(asked) < 3:\n        asked.append(path)\n        return io.BytesIO()\n"
                        "    return open(path, *a, **k)\n"
                        "waitend.open = nameless\n"
                        "waitend._end_ffmpegs()\n"
                        "try:\n    print('ended', p.wait(5), len(asked), flush=True)\nexcept subprocess.TimeoutExpired:\n    p.kill()")
        self.assertEqual(r.stdout.split("\n")[0], "ended -9 3", r.stderr[-800:])

    def test_as_ever_without(self):
        r = self.run_it("")
        self.assertEqual((r.returncode, r.stdout.strip()), (3, "at the end"), r.stderr[-800:])


def answer_waiting(case, what):
    """what(dialog) is done to each window that says what is waited for, once; -> what they say, as they come."""
    said, timer = [], QTimer(flows.APP, interval=50)
    seen = []

    def look():
        for d in flows.APP.topLevelWidgets():
            if isinstance(d, waitend.WaitDialog) and d.isVisible() and d not in seen:
                seen.append(d)
                said.append(d.what.text())
                what(d)
    timer.timeout.connect(look)
    timer.start()
    case.addCleanup(timer.stop)
    return said


def turn_out(work):
    """Whatever still runs is let end, so a test that fails does not take the process - or the next test - with it."""
    work.go.set()
    flows.turn(200)
    for w in list(closedwindows._kept.values()):
        w.deleteLater()
    flows.turn()


class ReadingThePictures(unittest.TestCase):
    def test_an_ffmpeg_that_does_not_answer(self):
        """The shake's analysis waits for a frame that never comes: 停止 ends that at once, and the ffmpeg."""
        started, real = [], subprocess.Popen

        def popen(cmd, **kw):
            started.append(real([sys.executable, "-c", "import time; time.sleep(60)"], **kw))
            return started[-1]
        clip = {"type": "video", "start_us": 0, "source_start_us": 0, "duration_us": S, "media": {"path": "/no/v.mp4"}}
        with mock.patch.object(tracking.subprocess, "Popen", popen), mock.patch.object(tracking, "find_ffmpeg", lambda: "ffmpeg"), \
                mock.patch.object(tracking, "probe", lambda path: (320, 180, 10.0)):
            job = Job(clip, 10)
            job.start()
            self.assertTrue(wait_for(lambda: started))
            flows.turn(200)
            job.stop()
            self.assertTrue(job.wait(5000))
            task = Task(clip, tracking.new_track(1), 0, S, 10)                       # (動態追蹤 reads the same way)
            said = []
            task.done.connect(lambda _task, _samples, why, error: said.append((why, error)), Qt.DirectConnection)
            task.start()
            self.assertTrue(wait_for(lambda: len(started) > 1))
            flows.turn(200)
            task.halt()
            self.assertTrue(task.wait(5000))
        self.assertEqual(said, [("cancelled", "")])
        self.assertTrue(all(p.poll() is not None for p in started))


class ReadingTheSound(unittest.TestCase):
    def test_it_can_be_stopped(self):
        """ffmpeg reading hours of sound: 停止 and closing the project do not wait for its end."""
        real = subprocess.Popen
        with mock.patch.object(autosub.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", "import time; time.sleep(60)"], **kw)), \
                mock.patch.object(autosub, "find_ffmpeg", lambda: "ffmpeg"), mock.patch.object(autosub, "audio_streams", lambda p: []):
            t = threading.Timer(0.5, lambda: stop.append(1))
            stop = []
            t.start()
            clip = {"start_us": 0, "duration_us": S, "media": {"path": "/no/long.wav"}}
            began = time.monotonic()
            with self.assertRaises(autosub.Cancelled):
                autosub.mix_wav([clip], 0, "/no/out.wav", lambda: bool(stop))
            self.assertLess(time.monotonic() - began, 30)


if __name__ == "__main__":
    unittest.main()
