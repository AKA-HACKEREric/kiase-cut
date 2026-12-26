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
import tests  # noqa: E402,F401  (its home comes first: the folders set below are this file's own)
TMP = tempfile.mkdtemp(prefix="cutpaste-home-", dir=os.environ.get("TMPDIR") or None)
os.environ["XDG_CACHE_HOME"] = os.path.join(TMP, "cache")          # (KiaseDesign's cache: never the user's)

from PySide6.QtCore import QSettings  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, os.path.join(TMP, "settings"))     # (nor the user's settings)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.path.join(TMP, "settings"))
QSettings("KiaseCut", "KiaseCut").setValue("library_dir", os.path.join(TMP, "Library"))            # (nor the user's Library)
from PySide6.QtGui import QGuiApplication  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import components, edit, library, project, workspace  # noqa: E402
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
        self.addCleanup(self.cut.player.shutdown)                      # (after close: with a project open it stops nothing)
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


class DesignToCut(Base):
    def test_layers_become_one_static_compound_at_the_playhead(self):
        w, s = self.design()
        rid, eid = self.pick(s, "Rectangle", "Ellipse")
        keys = {"keys": [[0, 1.0, 0, 0, 0, 0], [20000, 0.2, 0, 0, 0, 0]]}
        s.apply("k", lambda lvl: edit.find(lvl, eid)[1]["transform"].update(opacity=json.loads(json.dumps(keys))))
        ext = document.extents(document.boxes(s.level(), 0, only={rid, eid}))
        w.copy_layers()
        self.cut.set_playhead(2_000_000) if hasattr(self.cut, "set_playhead") else None
        at = self.cut.edge_us()
        n = len(self.cut.history.undo_stack)
        self.cut.do_paste()
        self.assertEqual(len(self.cut.history.undo_stack), n + 1)
        (c,) = self.clips()
        self.assertEqual((c["type"], c["start_us"]), ("compound", at))
        comp = self.cut.proj["compounds"][c["compound_id"]]
        self.assertTrue(comp.get("static"))
        self.assertFalse(comp.get("kdesign"))                           # (no link to a .kdesign file)
        self.assertEqual((comp["width"], comp["height"]), (round(ext[2] - ext[0]), round(ext[3] - ext[1])))
        self.assertEqual(comp["name"], "Ellipse")                      # (the first layer's: the top one)
        self.assertEqual([k["name"] for k in edit.layers(comp)], [k["name"] for k in edit.layers(s.level()) if k["id"] in (rid, eid)])
        self.assertEqual(named(comp, "Ellipse")["transform"]["opacity"]["keys"], keys["keys"])      # (keyframes as they were)
        media = os.path.abspath(self.cut.asset_media_dir())
        for k in edit.layers(comp):
            self.assertTrue(os.path.abspath(k["media"]["path"]).startswith(media), k["media"]["path"])
            self.assertTrue(os.path.isfile(k["media"]["path"]))
        self.assertEqual(self.cut.timeline.selected_id, c["id"])
        self.cut.do_paste()                                            # (again: another one, on a track of its own)
        self.assertEqual(len(self.clips()), 2)
        self.assertEqual(len({id(t) for t in self.cut.proj["tracks"] if t["clips"]}), 2)

    def test_artboards_one_each_with_their_size_name_and_fill(self):
        w, s = self.design()
        a = s.kid
        s.root["compounds"][a].update(design_fill="#102030")
        b = s.add_artboard((300, 200))
        s.rename_artboard(b, "Small")
        s.pick_boards([a, b], a)
        w.copy_layers()
        self.cut.do_paste()
        got = self.clips()
        self.assertEqual(len(got), 2)
        comps = self.cut.proj["compounds"]
        by = {comps[c["compound_id"]]["name"]: comps[c["compound_id"]] for c in got}
        self.assertEqual(set(by), {s.root["compounds"][a]["name"], "Small"})
        big = by[s.root["compounds"][a]["name"]]
        self.assertEqual((big["width"], big["height"]), (1280, 840))
        self.assertEqual((by["Small"]["width"], by["Small"]["height"]), (300, 200))
        fill = edit.layers(big)[-1]                                    # (the artboard's fill: a layer under the others)
        self.assertEqual(fill["asset"]["family"], "solid")
        self.assertEqual(len(edit.layers(big)), len(edit.layers(s.root["compounds"][a])) + 1)
        self.assertEqual(len(edit.layers(by["Small"])), 1)

    def test_a_component_comes_along_once(self):
        w, s = self.design()
        self.pick(s, "Rectangle")
        w.create_component()
        (inst,) = s.selected_ids
        s.select({inst}, inst)
        w.copy_layers()
        self.cut.do_paste()
        self.cut.do_paste()
        comps = self.cut.proj["compounds"]
        mine = [k for k, v in comps.items() if components.is_component(v)]
        self.assertEqual(len(mine), 1)                                 # (the second paste shows the project's own)
        shown = [k["compound_id"] for c in self.clips() for k in edit.layers(comps[c["compound_id"]])]
        self.assertEqual(shown, mine * 2)


    def test_a_style_copied_there_is_not_pasted_as_the_clips_copied_before(self):
        self.cut.apply("t", edit.add_text, 0, "one")
        (c,) = self.clips()
        self.cut.timeline.set_selection({c["id"]}, c["id"])
        self.cut.do_copy()
        w, s = self.design()
        self.pick(s, "Rectangle")
        w.copy_style()
        self.cut.do_paste()
        self.assertEqual(len(self.clips()), 1)                         # (nothing: not the text copied before)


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
        with mock.patch.object(win, "paste_design") as design, mock.patch.object(win, "paste_outside") as outside:
            win.do_paste()
        design.assert_not_called()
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
