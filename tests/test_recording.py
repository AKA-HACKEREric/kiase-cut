"""錄音 on sound tracks: the R button readies a track (the view's, no undo step), 錄音 records from the playhead and the take
lands on its track - or on a new sound track right under it when that place is taken - with its file in Media/錄音 and in
the library folder 錄音. The microphone is stood in for (FakeRecorder): the real one is ui/recorder.py's Tap."""
import os
import shutil
import sys
import tempfile
import time
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import library, project, recording, workspace  # noqa: E402
from kiasecut.ui.timeline import Timeline  # noqa: E402
from test_edit import S, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])
NONE = Qt.KeyboardModifier.NoModifier


def wait(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


def write_tone(path, seconds, rate=48000):
    w = recording.WavWriter(path, 1, rate)
    t = np.arange(int(seconds * rate)) / rate
    w.write((np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16).tobytes())
    w.close()
    return w.duration_us()


class Pure(unittest.TestCase):
    def test_wav_and_peaks(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        dur = write_tone(tmp + "/a.wav", 0.5)
        self.assertEqual(dur, 500_000)
        with wave.open(tmp + "/a.wav") as w:
            self.assertEqual((w.getnchannels(), w.getframerate(), w.getnframes()), (1, 48000, 24000))
        pcm = (np.ones(4800, np.int16) * 16384).tobytes()
        got, rest = recording.peaks(pcm[:-100], 1, 48000)
        self.assertEqual(len(got), 9)                                     # 10 ms each; the rest waits for more
        self.assertAlmostEqual(got[0], 0.5)
        more, _ = recording.peaks(pcm[-100:], 1, 48000, rest)
        self.assertEqual(len(more), 1)
        self.assertAlmostEqual(recording.level(pcm), 0.5)

    def test_names_never_overwrite(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        name = recording.file_name("旁白/1")
        self.assertNotIn("/", name)
        a = recording.unique_path(tmp, name)
        open(a, "w").close()
        self.assertNotEqual(recording.unique_path(tmp, name), a)

    def test_place_free_or_new_track_under(self):
        p = proj()                                                        # t2 (sound) has c3 at 2..6 s
        clip = {"id": "r1", "type": "audio", "start_us": 7 * S, "duration_us": S, "media": {"path": "r.wav"}}
        self.assertEqual(recording.place(p, "t2", clip)["id"], "t2")      # free there
        p["tracks"][2]["rec_input"] = {"id": "ab", "name": "mic"}
        clip2 = {"id": "r2", "type": "audio", "start_us": 3 * S, "duration_us": S, "media": {"path": "r.wav"}}
        t = recording.place(p, "t2", clip2)                               # over c3: a new track right under it
        self.assertNotEqual(t["id"], "t2")
        ids = [x["id"] for x in p["tracks"]]
        self.assertEqual(ids.index(t["id"]), ids.index("t2") + 1)
        self.assertEqual(t["rec_input"], {"id": "ab", "name": "mic"})
        self.assertEqual([c["id"] for c in p["tracks"][2]["clips"]], ["c3", "r1"])   # nothing was cut


class Buttons(unittest.TestCase):
    def setUp(self):
        self.tl = Timeline()
        self.tl.resize(1000, 400)
        self.p = proj()
        self.tl.set_project(self.p)

    def row(self, tid):
        return next(i for i, t in enumerate(self.tl.rows) if t["id"] == tid)

    def test_r_readies_a_sound_track_without_an_edit(self):
        tl = self.tl
        self.assertNotIn("armed", dict(tl.header_buttons(self.row("t0"))))   # pictures have none
        r = dict(tl.header_buttons(self.row("t2")))["armed"]
        painted, changed = [], []
        tl.trackPaint.connect(lambda *a: painted.append(a))
        tl.armChanged.connect(lambda: changed.append(set(tl.armed)))
        QTest.mouseClick(tl, Qt.LeftButton, NONE, r.center().toPoint())
        self.assertEqual(tl.armed, {"t2"})
        QTest.mouseClick(tl, Qt.LeftButton, NONE, r.center().toPoint())
        self.assertEqual(tl.armed, set())
        self.assertEqual(changed, [{"t2"}, set()])
        self.assertEqual(painted, [])                                     # (nothing to undo)

    def test_padlock_columns_still_line_up(self):
        tl = self.tl
        xs = {dict(tl.header_buttons(i))["locked"].x() for i in range(len(tl.rows))}
        self.assertEqual(len(xs), 1)

    def test_another_project_lets_go(self):
        self.tl.armed = {"t2"}
        self.tl.set_project(proj(), keep_view=True)                      # (an edit: it stays)
        self.assertEqual(self.tl.armed, {"t2"})
        self.tl.set_project(proj())
        self.assertEqual(self.tl.armed, set())

    def test_live_clip_paints(self):
        self.tl.armed = {"t2"}
        self.tl.recording = {"t2": (0, 2 * S, [0.5] * 200)}
        self.tl.levels = {"t2": 0.7}
        self.tl.grab()                                                    # (draws without an error)


class EmptySpaceMenu(unittest.TestCase):
    def test_right_click_below_the_tracks_adds_tracks(self):
        from unittest import mock
        tl = Timeline()
        tl.resize(1000, 400)
        tl.set_project(proj())
        shown, got = [], []
        tl.trackAction.connect(lambda a, tid: got.append((a, tid)))
        from kiasecut.ui import timeline as tlmod
        real = tlmod.Menu

        def menu(*a, **k):
            m = real(*a, **k)
            m.exec = lambda *_a: shown.append([x.text() for x in m.actions()])
            return m
        with mock.patch.object(tlmod, "Menu", menu):
            pos = QPoint(500, int(tl.rows_end) + 40)
            QTest.mouseClick(tl, Qt.RightButton, NONE, pos)
        self.assertEqual(len(shown), 1)
        self.assertIn("新增音訊軌道", shown[0])
        self.assertIn("新增畫面軌道", shown[0])


class FakeRecorder:
    """Records a tone of `seconds` instead of a microphone."""

    def __init__(self, seconds=1.0):
        self.seconds, self.armed, self.files = seconds, {}, None

    recording = property(lambda self: self.files is not None)

    def set_armed(self, armed):
        if self.files is None:
            self.armed = {tid: "dev" for tid in armed}

    def take_levels(self):
        return {tid: 0.25 for tid in self.armed}

    def start(self, folder, names):
        self.files = {"dev": recording.unique_path(folder, recording.file_name(next(iter(names.values()))))}

    def live(self):
        return {tid: (500_000, [0.3] * 50) for tid in self.armed}

    def stop(self):
        path = self.files["dev"]
        dur = write_tone(path, self.seconds)
        self.files = None
        return [(tid, path, dur) for tid in self.armed]

    def close(self):
        pass


class InTheEditor(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        self.tmp = library.norm(tempfile.mkdtemp(prefix="rec-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        p["tracks"].append({"id": "a1", "kind": "audio", "name": "旁白", "clips": []})
        workspace.ensure_info(p, self.file)
        workspace.save(p, self.file, backup=False)
        self.win = MainWindow()
        self.addCleanup(self.close_window)
        self.assertTrue(self.win.open_path(self.file))
        self.win.record.rec = FakeRecorder()
        wait()

    def close_window(self):
        self.win.dirty = False
        if self.win.proj is not None:
            self.win.close_project()
        self.win.close()

    def track(self, tid):
        return next(t for t in self.win.proj["tracks"] if t["id"] == tid)

    def test_nothing_readied_says_so(self):
        self.win.record.toggle()
        self.assertFalse(self.win.record.busy())

    def test_record_lands_on_the_track_at_the_playhead(self):
        win = self.win
        win.timeline.armed = {"a1"}
        win.timeline.armChanged.emit()
        win.record.start_us = 0
        win.record.toggle()
        self.assertTrue(win.record.busy())
        wait(0.2)
        self.assertIn("a1", win.timeline.recording)                     # the red clip grows
        self.assertEqual(win.timeline.pos, round(0.5 * win.fps))         # nothing to play yet: the playhead goes on with the take
        win.toggle_play()                                                 # space stops it
        self.assertFalse(win.record.busy())
        clips = self.track("a1")["clips"]
        self.assertEqual(len(clips), 1)
        wait(0.3)
        self.assertEqual(win.pos, win.length - 1)                        # left at the take's end
        c = clips[0]
        self.assertEqual(c["start_us"], 0)
        self.assertAlmostEqual(c["duration_us"], S, delta=50_000)
        self.assertTrue(c["media"]["path"].startswith(workspace.media_dir(self.tmp + "/one") + "/錄音/"))
        self.assertTrue(os.path.isfile(c["media"]["path"]))
        lib = library.lib(win.proj)
        folder = next(f for f in lib["folders"] if f.get("recordings"))
        self.assertTrue(any(it["folder"] == folder["id"] and it["path"] == c["media"]["path"] for it in lib["items"]))
        self.assertEqual(win.timeline.armed, {"a1"})                     # still readied for the next take

        win.record.toggle()                                               # a second take over the first: a new track
        win.record.toggle()
        self.assertEqual(len(self.track("a1")["clips"]), 1)
        sounds = [t for t in win.proj["tracks"] if t["kind"] == "audio"]
        self.assertEqual(len(sounds), 2)
        self.assertEqual(len(sounds[1]["clips"]), 1)
        win.do_undo()
        self.assertEqual(len([t for t in win.proj["tracks"] if t["kind"] == "audio"]), 1)

    def test_a_press_too_short_is_thrown_away(self):
        self.win.record.rec = FakeRecorder(0.02)
        self.win.timeline.armed = {"a1"}
        self.win.timeline.armChanged.emit()
        self.win.record.toggle()
        self.win.record.toggle()
        self.assertEqual(self.track("a1")["clips"], [])
        self.assertEqual(os.listdir(workspace.media_dir(self.tmp + "/one") + "/錄音"), [])

    def test_empty_space_adds_a_track(self):
        n = len(self.win.proj["tracks"])
        self.win.on_track_action("add:audio", "")
        self.assertEqual(len(self.win.proj["tracks"]), n + 1)
        self.assertEqual(self.win.proj["tracks"][-1]["kind"], "audio")


if __name__ == "__main__":
    unittest.main()
