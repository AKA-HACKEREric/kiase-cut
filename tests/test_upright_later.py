"""What is known of how a project's files are turned, and when (kiasecut/upright.py): looked at once and written down, remembered between
runs, files that come back later or cannot be read yet - and what the main window makes of it (ui/uprights.py)."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402

import test_upright as files  # noqa: E402
import test_upright_window as windows  # noqa: E402
from kiasecut import edit, library, project, relink, upright, userlib, videoreader  # noqa: E402
from kiasecut.importers import jianying  # noqa: E402
from kiasecut.interchange import build as interchange  # noqa: E402

S, UP, OLD = files.S, files.UP, windows.OLD
nothing, turned = windows.nothing, windows.turned


class Case(windows.Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.video, cls.flat = files.video(cls.tmp, 90), files.video(cls.tmp, 0)

    def setUp(self):
        self.restarted()
        if os.path.exists(upright._seen_file()):
            os.remove(upright._seen_file())

    def asked(self):
        """A list that gets the path of every video ffprobe is asked about from now on."""
        out, probe = [], videoreader._probe
        held = mock.patch.object(videoreader, "_probe", lambda path: (out.append(path), probe(path))[1])
        held.start()
        self.addCleanup(held.stop)
        return out

    def restarted(self):
        """The program was started again: what is only in memory is gone."""
        videoreader._info.clear()
        upright._seen = None

    def with_items(self, *paths):
        """An old project that has the files in its material library only."""
        p = project.new(files.W, files.H, 10)
        for i, path in enumerate(paths):
            video = path.endswith(".mp4")
            library.lib(p)["items"].append({"id": f"m{i}", "name": f"file {i}", "path": path, "folder": None, "kind": "video" if video else "image",
                                            "width": OLD[0], "height": OLD[1], **({"duration_us": 3 * S} if video else {})})
        return project.link(p)


class WrittenDown(Case):
    def silent(self):
        """A project of this format whose media say nothing of a turn, as the importers made them."""
        p = project.new(files.W, files.H, 10)
        for i, (path, size) in enumerate(((self.flat, UP), (self.video, UP), (self.plain, UP))):
            c = library.place_item(p, {"kind": "video" if path.endswith(".mp4") else "image", "name": str(i), "path": path, "width": size[0], "height": size[1],
                                       "turn": 0, "duration_us": 3 * S}, None, i * 3 * S)
            c["media"].pop("turn", None)
        project.refresh_duration(p)
        return project.link(p)

    def saved(self, p, name):
        path = f"{self.tmp}/{name}/{name}.kiasecut.json"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        project.save(p, path)
        Case.setUp(self)                                             # (nothing is remembered but what the file says)
        return path

    def test_imported_before(self):
        """One that is no turned one is not written into a file by reading it; what was seen is remembered beside it."""
        path = self.saved(self.silent(), "silent")
        asked = self.asked()
        p = project.load(path)
        self.assertEqual(sorted(asked), sorted([self.flat, self.video]))
        self.assertEqual((project.turned.up, project.turned.kept), ([], []))
        self.assertEqual([c["media"].get("turn") for c in sorted(project.all_clips(p), key=lambda c: c["start_us"])], [None, 90, None])
        self.restarted()
        asked.clear()
        project.load(path)
        self.assertEqual(asked, [])

    def test_other_programs_timelines(self):
        clip = lambda path, at: {"kind": "video", "path": path, "start_us": at, "duration_us": S, "source_start_us": 0}
        tl = {"width": 320, "height": 180, "fps": 10, "tracks": [{"kind": "video", "clips": [clip(self.video, 0), clip(self.flat, S), clip(self.photo, 2 * S)]}]}
        p, _said = interchange.to_project(tl)
        got = [c["media"] for c in sorted(project.all_clips(p), key=lambda c: c["start_us"])]
        self.assertEqual([(m["width"], m["height"], m["turn"]) for m in got], [(*UP, 90), (*UP, 0), (*UP, 90)])

    def test_a_jianying_draft(self):
        seg = lambda mid, at: {"material_id": mid, "target_timerange": {"start": at, "duration": S}, "source_timerange": {"start": 0, "duration": S}}
        videos = [{"id": k, "type": "video", "width": UP[0], "height": UP[1], "duration": 3 * S, "path": path} for k, path in (("a", self.flat), ("b", self.video))]
        path = f"{self.tmp}/draft_content.json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"canvas_config": {"width": 320, "height": 180}, "duration": 2 * S, "materials": {"videos": videos},
                       "tracks": [{"type": "video", "segments": [seg("a", 0), seg("b", S)]}]}, fh)
        p, _said = jianying.import_draft(path)
        self.assertEqual([c["media"]["turn"] for c in sorted(project.all_clips(p), key=lambda c: c["start_us"])], [0, 90])
        path = self.saved(p, "draft")
        asked = self.asked()
        project.load(path)
        self.assertEqual((asked, project.turned.up, project.turned.kept), ([], [], []), "the file says it")


class Remembered(Case):
    def old(self, name):
        p = project.new(files.W, files.H, 10)
        for i, path in enumerate((self.flat, self.video)):
            library.place_item(p, {"kind": "video", "name": str(i), "path": path, "width": OLD[0], "height": OLD[1], "turn": 0, "duration_us": 3 * S}, None, i * 3 * S)
        project.refresh_duration(p)
        return files.old_file(project.link(p), self.tmp, name)

    def test_between_runs(self):
        """A project that is opened and not saved: ffprobe is asked the first time only - and again of a file that is another one now."""
        path, asked = self.old("remembered"), self.asked()
        project.load(path)
        said = (len(project.turned.up), len(project.turned.kept))
        self.assertEqual((len(asked), said), (2, (1, 0)))
        self.restarted()
        asked.clear()
        project.load(path)
        self.assertEqual((asked, (len(project.turned.up), len(project.turned.kept))), ([], said))
        self.restarted()
        st = os.stat(self.flat)
        os.utime(self.flat, ns=(st.st_atime_ns, st.st_mtime_ns + 5 * 10 ** 9))
        project.load(path)
        self.assertEqual(asked, [self.flat])

    def test_what_is_kept_is_damaged(self):
        path = self.old("damaged")
        for text in ("{", "[]", '{"a": 3}', json.dumps({upright._key(self.video): ["x", None]})):
            os.makedirs(os.path.dirname(upright._seen_file()), exist_ok=True)
            with open(upright._seen_file(), "w", encoding="utf-8") as fh:
                fh.write(text)
            self.restarted()
            project.load(path)
            self.assertEqual(len(project.turned.up), 1, text)

    def test_never_more_than_so_many(self):
        with mock.patch.object(upright, "SEEN_MAX", 3):
            for i in range(5):
                upright._remember({f"file {i}": (0, (10, 10))})
            with open(upright._seen_file(), encoding="utf-8") as fh:
                self.assertEqual(sorted(json.load(fh)), ["file 2", "file 3", "file 4"])

    def test_one_that_could_not_be_read_is_not_remembered(self):
        bad = f"{self.tmp}/bad.mp4"
        with open(bad, "wb") as fh:
            fh.write(b"no video")
        self.assertEqual(upright._look_at({(bad, True)}), {(bad, True): None})
        self.restarted()
        self.assertNotIn(upright._key(bad), upright._known())


class LibraryOnly(Case):
    """A file that no clip uses yet, and that was not there when the project was opened."""

    def gone(self, src, name):
        return src, f"{self.tmp}/{name}"

    def test_back_and_dragged_in(self):
        for src, name in ((self.photo, "lib-later.jpg"), (self.video, "lib-later.mp4")):
            later = f"{self.tmp}/{name}"
            back = project.load(files.old_file(self.with_items(later), self.tmp, "lib-" + name[-3:]))
            it = library.lib(back)["items"][0]
            self.assertIsNone(it["turn"], "not known")
            self.assertFalse(upright.waiting(back))
            shutil.copy(src, later)
            videoreader._info.clear()
            self.assertTrue(upright.waiting(back))
            m = library.clip_from(it, 0)["media"]                    # (dragged in before anybody looked)
            self.assertEqual((m["width"], m["height"], m["turn"]), (*UP, 90), name)
            upright.plan(back).apply()
            self.assertEqual((it["width"], it["height"], it["turn"]), (*UP, 90), name)
            self.assertFalse(upright.waiting(back))
            m = library.clip_from(it, 0)["media"]
            self.assertEqual((m["width"], m["height"], m["turn"]), (*UP, 90), name)
            c = library.place_item(back, dict(it), None, 0)
            edit.replace_media(back, c["id"], dict(it, turn=None, width=OLD[0], height=OLD[1]))
            self.assertEqual((c["media"]["width"], c["media"]["height"], c["media"]["turn"]), (*UP, 90), name)
            os.remove(later)

    def test_dragged_in_while_it_is_gone(self):
        """Nothing is known of it: decided when it is back, as for any clip."""
        later = f"{self.tmp}/still-gone.jpg"
        back = project.load(files.old_file(self.with_items(later), self.tmp, "still-gone"))
        c = library.place_item(back, library.lib(back)["items"][0], None, 0)
        project.refresh_duration(back)
        self.assertIsNone(c["media"]["turn"])
        shutil.copy(self.photo, later)
        self.assertEqual(upright.plan(back).apply().up, [c["id"]])
        self.assertEqual((c["media"]["width"], c["media"]["height"], c["media"]["turn"]), (*UP, 90))
        os.remove(later)

    def test_relinked(self):
        later = f"{self.tmp}/moved.jpg"
        back = project.load(files.old_file(self.with_items(later), self.tmp, "moved"))
        relink.apply(back, {later: self.photo}, {self.photo: library.probe(self.photo)})
        upright.plan(back).apply()
        it = library.lib(back)["items"][0]
        self.assertEqual((it["width"], it["height"], it["turn"]), (*UP, 90))


class NotReadable(Case):
    """A photo that is there, but only half of it (still being synced)."""

    def test_not_settled(self):
        half = f"{self.tmp}/half.jpg"
        with open(half, "wb") as fh:
            fh.write(b"\xff\xd8\xff")
        self.assertIsNone(upright.look(half, False))
        path = self.old_project("half", nothing, path=half)
        p = project.load(path)
        (c,) = project.all_clips(p)
        self.assertIsNone(c["media"]["turn"])
        self.assertFalse(upright.plan(p).pending, "nothing new to write down for as long as it stays so")
        shutil.copyfile(self.photo, half)
        self.assertEqual(upright.plan(p).apply().up, [c["id"]])
        self.assertEqual((c["media"]["width"], c["media"]["height"], c["media"]["turn"]), (*UP, 90))

    def test_an_svg_has_none(self):
        path = f"{self.tmp}/a.svg"
        with open(path, "w") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg"/>')
        self.assertEqual(upright.look(path, False)[0], 0)


class Window(Case):
    def setUp(self):
        super().setUp()
        self.win = windows.MainWindow()
        self.win.show()
        self.win.statusBar().clearMessage()

    def tearDown(self):
        self.win.dirty = False
        self.win.close()
        windows.settle(0.05)

    said = windows.Window.said

    def test_the_list_follows_to_another_project(self):
        win = self.win
        in_compound = lambda p, c: (turned(p, c), edit.make_compound(p, p, [c["id"]]))
        win.open_path(self.old_project("first", in_compound))
        win.uprights.show_kept()
        dlg = win.uprights.dialog
        row = dlg.list.topLevelItem(0)
        kid, cid = row.data(0, Qt.UserRole)
        second = self.old_project("second", turned, turned)
        win.dirty = False
        self.assertTrue(win.open_path(second))
        shown = {dlg.list.topLevelItem(i).data(0, Qt.UserRole)[1] for i in range(dlg.list.topLevelItemCount())}
        self.assertEqual(shown, {c["id"] for _k, c in upright.kept(win.proj)})
        self.assertEqual(len(shown), 2)
        self.assertNotIn(kid, win.proj["compounds"])
        tab = win.current_tab()
        win.uprights.go_to(kid, cid)                                 # (a double click on a row that was gone by then)
        self.assertEqual(win.current_tab(), tab)
        dlg.close()

    def test_no_copy_no_turning(self):
        """The copy of the project could not be written, and nothing was put upright: nor is it when some file is imported later."""
        win = self.win
        with mock.patch.object(project, "original_copy", lambda *a: None):
            self.assertTrue(win.open_path(self.old_project("nocopy", nothing)))
            self.assertIn("備份寫不進", self.said())
            (c,) = project.all_clips(win.proj)
            win.uprights.found()
            self.assertIsNone(c["media"]["turn"])
        win.statusBar().clearMessage()
        win.uprights.found()                                         # (it can be written now)
        self.assertEqual(self.said(), "1 個直拍片段已轉正")
        self.assertTrue(os.path.exists(f"{self.tmp}/nocopy/Backup/nocopy.v21.kiasecut.json"))
        (c,) = project.all_clips(win.proj)
        self.assertEqual((c["media"]["width"], c["media"]["height"], c["media"]["turn"]), (*UP, 90))

    def test_a_library_file_that_comes_back(self):
        win, later = self.win, f"{self.tmp}/win-later.jpg"
        path = files.old_file(self.with_items(later), self.tmp, "win-lib")
        win.relink = lambda proj: True
        self.assertTrue(win.open_path(path))
        shutil.copy(self.photo, later)
        win.uprights.found()
        it = library.lib(win.proj)["items"][0]
        self.assertEqual((it["width"], it["height"], it["turn"]), (*UP, 90))
        self.assertEqual((self.said(), win.dirty), ("", False))

    def test_replaced_by_a_compound_of_the_library(self):
        """Said, as when one is put on the timeline."""
        def in_compound(p, c):
            self.kid = edit.make_compound(p, p, [c["id"]])["compound_id"]
        p = project.load(self.old_project("pack", in_compound), keep_original=False, put_upright=False)
        folder = os.path.join(project.LIBRARY_ROOT, "packs")
        os.makedirs(folder, exist_ok=True)
        path = userlib.save_compound(project.LIBRARY_ROOT, folder, "pack", p, self.kid)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["version"] = 21
        for comp in data["compounds"].values():
            for c in (c for t in comp["tracks"] for c in t["clips"]):
                for k in ("turn", "as_stored"):
                    (c.get("media") or {}).pop(k, None)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        win = self.win
        win.open_path(self.old_project("into", nothing, path=self.plain))
        (c,) = [c for t in win.proj["tracks"] for c in t["clips"]]
        win.statusBar().clearMessage()
        with mock.patch.object(win.ulib, "find", lambda ident: ("compounds", {"path": path, "kind": "compound"})):
            win.replace_source("mu1", c["id"])
        self.assertEqual(self.said(), "1 個直拍片段已轉正")


if __name__ == "__main__":
    unittest.main()
