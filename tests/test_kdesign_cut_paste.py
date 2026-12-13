"""KiaseCut <-> KiaseDesign 互貼 (design/kdesign-copy-paste-plan.md, 第三段): what KiaseDesign copied becomes 靜態複合片段 on
KiaseCut's timeline; clips KiaseCut copied become layers in KiaseDesign (videos and sounds left out); and KiaseCut pasting
its own clips does what it always did."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="cutpaste-home-", dir=os.environ.get("TMPDIR") or None)
os.environ["XDG_CACHE_HOME"] = os.path.join(TMP, "cache")          # (KiaseDesign's cache: never the user's)

from PySide6.QtCore import QSettings  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(TMP, "settings"))     # (nor the user's settings)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.path.join(TMP, "settings"))
QSettings("KiaseCut", "KiaseCut").setValue("library_dir", os.path.join(TMP, "Library"))            # (nor the user's Library)
from PySide6.QtGui import QGuiApplication  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, library, project, workspace  # noqa: E402
from kiasecut.ui import systempaste  # noqa: E402
from kiasedesign import document, shots, sysclip  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def wait(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if c.get("name") == name)


def tearDownModule():
    QGuiApplication.clipboard().clear()            # (PySide crashes on exit while it holds a QMimeData made here)
    shutil.rmtree(TMP, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        from kiasecut.ui.main_window import MainWindow
        MainWindow.show_project_manager = lambda self, *a, **k: None    # (a window closed opens it: a dialog no one answers)
        self.tmp = library.norm(tempfile.mkdtemp(prefix="cutpaste-", dir=os.environ.get("TMPDIR") or None))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.file = self.tmp + "/one/one.kiasecut.json"
        os.makedirs(self.tmp + "/one")
        p = project.new(640, 360, 30)
        workspace.ensure_info(p, self.file)
        workspace.save(p, self.file, backup=False)
        self.cut = MainWindow()
        self.addCleanup(self.cut.close)
        self.addCleanup(lambda: setattr(self.cut, "dirty", False))
        self.assertTrue(self.cut.open_path(self.file))
        wait()
        self.addCleanup(QGuiApplication.clipboard().clear)

    def design(self):
        w = DesignWindow(*document.demo())
        w.warn = lambda text, detail="": None
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        return w, w.session

    def clips(self):
        return [c for t in self.cut.proj["tracks"] for c in t["clips"]]

    def pick(self, s, *names):
        ids = [named(s.level(), n)["id"] for n in names]
        s.select(set(ids), ids[0])
        return ids


class CutToDesign(Base):
    def fill(self):
        """A text, a shape, a video and a sound on the timeline; their ids."""
        win = self.cut
        win.apply("t", edit.add_text, 1_000_000, "字幕")
        tid = self.clips()[-1]["id"]
        keys = {"keys": [[0, 0.0, 0, 0, 0, 0], [400000, 0.5, 0, 0, 0, 0]]}
        win.apply("k", lambda p: edit.find(p, tid)[1]["transform"].update(x=json.loads(json.dumps(keys))))

        def more(p):
            v = {"id": edit.new_clip_id(), "type": "video", "name": "v", "start_us": 3_000_000, "duration_us": 1_000_000,
                 "source_start_us": 0, "media": {"path": self.tmp + "/none.mp4", "width": 640, "height": 360, "duration_us": 5_000_000},
                 "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}
            a = {"id": edit.new_clip_id(), "type": "audio", "name": "a", "start_us": 0, "duration_us": 1_000_000,
                 "source_start_us": 0, "media": {"path": self.tmp + "/none.wav", "duration_us": 5_000_000}}
            p["tracks"].append({"id": edit.new_track_id(p), "kind": "video", "name": "v", "clips": [v]})
            p["tracks"].append({"id": edit.new_track_id(p), "kind": "audio", "name": "a", "clips": [a]})
            return [v["id"], a["id"]]
        vid, aid = win.apply("m", more)
        return tid, vid, aid, keys

    def test_clips_become_layers_on_the_one_frame_without_videos_and_sounds(self):
        tid, vid, aid, keys = self.fill()
        self.cut.timeline.set_selection({tid, vid, aid}, tid)
        self.cut.do_copy()
        md = QGuiApplication.clipboard().mimeData()
        self.assertTrue(md.hasFormat(systempaste.CLIPS_MIME))
        self.assertIsNone(md._made)                                    # (nothing made for KiaseDesign until it asks)
        w, s = self.design()
        said = []
        w.toast = said.append
        n = len(edit.layers(s.level()))
        (c,) = w.paste_layers()
        self.assertEqual(len(edit.layers(s.level())), n + 1)
        self.assertEqual((c["type"], c["text"]["content"]), ("text", "字幕"))
        self.assertEqual(c["start_us"], 0)
        self.assertEqual(c["duration_us"], s.level()["duration_us"])
        self.assertEqual(len(c["transform"]["x"]["keys"]), 2)          # (its keyframes stay)
        self.assertEqual(said, ["略過 2 個 KiaseDesign 用不到的片段"])
        self.cut.timeline.set_selection({vid, aid}, vid)               # (nothing a still picture can use)
        self.cut.do_copy()
        said.clear()
        self.assertIsNone(w.paste_layers())
        self.assertEqual(said, ["略過 2 個 KiaseDesign 用不到的片段"])


class CutToCut(Base):
    def test_its_own_paste_is_what_it_was(self):
        """The clipboard in memory, edit.paste_clips at the playhead - with the new format beside the mark."""
        win = self.cut
        win.apply("t", edit.add_text, 0, "one")
        (c,) = self.clips()
        win.timeline.set_selection({c["id"]}, c["id"])
        win.do_copy()
        md = QGuiApplication.clipboard().mimeData()
        self.assertEqual(set(md.formats()), {systempaste.CLIPS_MIME, systempaste.LAYERS_MIME})
        self.assertEqual(systempaste.read(md), (None, None))
        self.assertIsNone(systempaste.svg_of(md))
        want = json.loads(json.dumps(project.detached(win.proj), default=str))
        edit.ROOTS.append(want)
        project.link(want)
        made = edit.paste_clips(want, want, win.clipboard, win.edge_us(), False)
        edit.ROOTS.pop()
        with mock.patch.object(win, "paste_outside") as outside:
            win.do_paste()
        outside.assert_not_called()
        self.assertIsNone(md._made)                                    # (its own paste never asks for the other format)
        got = self.clips()
        self.assertEqual(len(got), 2)
        new = next(k for k in got if k["id"] != c["id"])
        strip = lambda k: {a: b for a, b in k.items() if a not in ("id", "compound")}       # noqa: E731
        self.assertEqual(strip(new), strip(made[0]))
        self.assertEqual([[k["start_us"] for k in t["clips"]] for t in win.proj["tracks"]],
                         [[k["start_us"] for k in t["clips"]] for t in want["tracks"]])
        systempaste.mark_clips()                                       # (the plain mark is as it was)
        self.assertEqual(QGuiApplication.clipboard().mimeData().formats(), [systempaste.CLIPS_MIME])

    def test_what_it_offers_kiasedesign_is_a_layers_payload(self):
        win = self.cut
        win.apply("t", edit.add_text, 0, "one")
        (c,) = self.clips()
        win.timeline.set_selection({c["id"]}, c["id"])
        win.do_copy()
        got = sysclip.get(QGuiApplication.clipboard().mimeData())
        self.assertEqual((got["kind"], got["source"], got["size"]), ("layers", "KiaseCut", [640, 360]))
        self.assertEqual(got["clips"]["items"][0]["clip"]["text"]["content"], "one")


if __name__ == "__main__":
    unittest.main()
