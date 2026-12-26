"""Photos and videos that keep the look they had (upright.named: a path with a mark), in the preview of the main window: the pictures its
player sends are looked at. Every other comparison of them draws a still, which takes another way: on 2026-12-26 one such photo in a
project left the whole preview without a picture, and all those tests had passed (Ahead, which decodes pictures ahead of the
playhead, works only for the window's own view)."""
import builtins
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import numpy as np  # noqa: E402
from PySide6.QtWidgets import QDialog  # noqa: E402

import test_upright as files  # noqa: E402
from kiasecut import edit, fx, gpu, library, project, upright  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP, S, W, H, UP = files.APP, files.S, files.W, files.H, files.UP


def pump(until, secs=20.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        APP.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return False


class Recorder:
    """Every path with the mark in it that reaches the file system or a program: it is no path. (Some calls only say "not there".)"""

    def __init__(self, test):
        self.found = set()
        for owner, name in ((os, "stat"), (os.path, "exists"), (os.path, "isfile"), (os.path, "getsize"), (os.path, "getmtime"), (builtins, "open")):
            self.put(test, owner, name, self.told(name, getattr(owner, name)))
        real, look = subprocess.Popen, self.look

        class Popen(real):
            def __init__(self, args, *a, **k):
                look("Popen", *(args if isinstance(args, (list, tuple)) else (args,)))
                super().__init__(args, *a, **k)
        self.put(test, subprocess, "Popen", Popen)

    @staticmethod
    def put(test, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        test.addCleanup(p.stop)

    def look(self, name, *words):
        self.found |= {(name, w.replace("\0", "|")) for w in words if isinstance(w, str) and "\0" in w}

    def told(self, name, real):
        def fn(*a, **k):
            self.look(name, *a[:1])
            return real(*a, **k)
        return fn


# what a photo can be other than a clip's own media: {name: fn(project, the clip, path)}
def _whole(path, **more):
    return {"kind": "image", "image": path, "img_w": UP[1], "img_h": UP[0], "cx": 0.0, "cy": 0.0, "w": 1.0, "h": 1.0, "rotation": 0.0, **more}


def _mask(p, c, path):
    files.other(p)["mask"] = _whole(path, feather=0.0, invert=False, matte="luma")


def _source(p, c, path):
    k = files.other(p)
    e = edit.add_effect(p, k["id"], "builtin:split_tone")
    name = next(q.name for q in fx.get(e["filter"]).params if q.type == "color")
    edit.set_effect_source(p, k["id"], e["id"], name, "image")
    e["sources"][name] = _whole(path)
    e["params"].update({q.name: q.hi for q in fx.get(e["filter"]).params if q.type == "float"})


def _shape(**fields):
    def fn(p, c, path):
        a = files.other(p)["asset"]
        a.update({k: path if v is None else v for k, v in fields.items()})
    return fn


def _component(p, c, path):
    k = edit.make_compound(p, p, [files.other(p)["id"]], static=True, component=True)
    inner = next(x for t in k["compound"]["tracks"] for x in t["clips"])
    k["compound"]["params"] = [{"id": "p1", "name": "photo", "kind": "image", "default": "", "binds": [[inner["id"], "source"]]}]
    k["params"] = {"p1": path}


ROLES = {"a mask": _mask, "an effect's colour": _source, "a shape's fill": _shape(fill="image", fill_image=None),
         "a shape's outline": _shape(stroke="image", stroke_image=None, stroke_w=12), "a component's photo": _component}


class PreviewTests(files.Files):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.plain = {o: files.bare(cls.photos[o], cls.tmp) for o in (6, 3)}

    def window(self):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda p: True
        win.resize(1100, 700)
        win.show()
        win.failures, win.seen = [], {}
        win.player.worker.failed.connect(win.failures.append)
        win.player.worker.frameReady.connect(lambda img, pos: win.seen.__setitem__(pos, img.copy()))
        return win

    def pictures(self, win, name, change, path, kind="image", frames=(0, 7)):
        """{frame: the picture the player sent} of an old project, opened as a user opens it."""
        p, c = files.level_with(path, kind)
        change(p, c)
        project.refresh_duration(p)
        win.failures.clear()
        self.assertTrue(win.open_path(files.old_file(project.link(p), self.tmp, name)), name)
        self.counted = upright.kept(win.proj)
        out = {}
        for pos in frames:
            win.seen.clear()
            win.player.worker.request_seek(pos)
            self.assertTrue(pump(lambda: pos in win.seen or win.failures, 8), f"{name}: no picture for frame {pos}")
            self.assertEqual(win.failures, [], name)
            pump(lambda: False, 0.12)                      # (at rest: its sharpest)
            out[pos] = files.rgb(win.seen[pos]).astype(int)
        win.dirty = False
        return out

    def warm(self):
        """A window that has shown a project: the first one's first picture is made from other sizes of the photo than a later one's
        (two copies of a photo that say nothing of a turn differ there as well)."""
        win = self.window()
        self.pictures(win, "warm", files._keys, self.plain[3], frames=(0, 7))
        return win

    def same(self, win, name, change, turned, plain, kind="image", near=0):
        a = self.pictures(win, "turned", change, turned, kind)
        self.assertEqual(len(self.counted), 1, name)
        b = self.pictures(win, "plain", change, plain, kind)
        for pos, img in a.items():
            self.assertGreater(img.max(), 100, f"{name}: something is to be seen")
            self.assertLessEqual(np.abs(img - b[pos]).max(), near, f"{name}, frame {pos}")

    def test_kept_photos(self):
        """Pixel for pixel what the same photo shows that says nothing of a turn, which is how it always looked."""
        watch = Recorder(self)
        for on in (True, False):
            with mock.patch.object(gpu, "enabled", on):
                win = self.warm()
                for name, change in files.ADJUSTED.items():
                    with self.subTest(name, card=on):
                        self.same(win, name, change, self.photos[6], self.plain[6])
        self.assertEqual(watch.found, set())

    def test_photos_that_are_something_else(self):
        watch, plain, win = Recorder(self), files.photo(self.tmp, 1), self.warm()
        for name, put in ROLES.items():
            with self.subTest(name):
                shown = []
                for path in (self.photos[6], self.plain[6]):
                    shown.append(self.pictures(win, "role", lambda p, c, path=path: (c["media"].update(path=plain, width=UP[0], height=UP[1]), put(p, c, path)),
                                               plain, frames=(0, 7)))
                    if path == self.photos[6]:
                        self.assertEqual(len(self.counted), 1)
                for pos in shown[0]:
                    self.assertEqual(np.abs(shown[0][pos] - shown[1][pos]).max(), 0, pos)
        self.assertEqual(watch.found, set())

    def test_a_kept_photo_that_comes_later(self):
        """... leaves the pictures before it alone, played as well as jumped to."""
        win = self.window()
        plain = files.photo(self.tmp, 1)

        def later(p, c):
            first = library.place_item(p, {"kind": "image", "name": "first", "path": plain, "width": UP[0], "height": UP[1], "turn": 0}, None, 0)
            first["duration_us"] = 1 * S
            c.update(start_us=1 * S, duration_us=1 * S)
            files._turned(p, c)
        self.pictures(win, "later", later, self.photos[6], frames=(0, 5, 12, 2))
        win.seen.clear()
        win.player.worker.set_volume(0)
        win.player.worker.set_playing(True)
        self.assertTrue(pump(lambda: any(pos >= 12 for pos in win.seen) or win.failures))
        win.player.worker.set_playing(False)
        self.assertEqual(win.failures, [])
        self.assertGreater(len(win.seen), 5)

    def test_kept_videos(self):
        """Against the video squeezed beforehand: that one is scaled once more, so the two are close and not the same. (No picture of the
        first moment after a jump is compared: the sharp one is.)"""
        watch = Recorder(self)
        flat, win = files.squeezed(self.videos[90], self.tmp), self.warm()
        for name in ("turned by hand", "stretched", "in a group"):
            with self.subTest(name):
                a = self.pictures(win, "turned", files.ADJUSTED[name], self.videos[90], "video")
                self.assertEqual(len(self.counted), 1, name)
                b = self.pictures(win, "flat", files.ADJUSTED[name], flat, "video")
                for pos in a:
                    self.assertGreater(a[pos].max(), 100)
                    self.assertLessEqual(np.abs(a[pos] - b[pos]).mean(), 1.5, f"{name}, {pos}")
        self.assertEqual(watch.found, set())

    def test_one_that_was_put_upright(self):
        win = self.window()
        got = self.pictures(win, "up", lambda p, c: None, self.photos[6])
        self.assertEqual(self.counted, [])
        for pos, a in got.items():
            h, w = a.shape[:2]
            x0, x1 = round(w / 2 - h * UP[0] / UP[1] / 2), round(w / 2 + h * UP[0] / UP[1] / 2)
            self.assertEqual(files.look(a[:, x0 + 2:x1 - 2]), files.LOOK, pos)


class FoundAgainTests(PreviewTests):
    """Files that are not there when an old project is opened, and are pointed to then (素材找不到) or come back later."""
    test_kept_photos = test_photos_that_are_something_else = test_a_kept_photo_that_comes_later = test_kept_videos = test_one_that_was_put_upright = None

    def moved(self, name, path, kind="image", stored=UP, change=lambda p, c: None):
        """An old project whose file has gone to another folder: (its path, where the file was, where it is)."""
        was, now = f"{self.tmp}/{name}-was{os.path.splitext(path)[1]}", f"{self.tmp}/{name}-now{os.path.splitext(path)[1]}"
        shutil.copy(path, now)
        p, c = files.level_with(was, kind, stored)
        change(p, c)
        library.add_from_project(p)
        project.refresh_duration(p)
        return files.old_file(project.link(p), self.tmp, name), was, now

    def shown(self, win):
        for pos in (0, 7, 3):
            win.seen.clear()
            win.player.worker.request_seek(pos)
            self.assertTrue(pump(lambda: pos in win.seen or win.failures, 8), f"no picture for frame {pos}")
            self.assertEqual(win.failures, [])
            self.assertGreater(files.rgb(win.seen[pos]).max(), 100)

    def check(self, win, turn):
        m, = [c["media"] for c in project.all_clips(win.proj)]
        self.assertEqual((m["turn"], bool(m.get("as_stored")), upright.waiting(win.proj)), (turn, False, False))
        self.shown(win)
        return m

    def test_pointed_to_as_it_is_opened(self):
        """A photo that says nothing, one that is turned, a video: what is known of them now is written down, whether or not there is
        anything to tell."""
        for name, path, kind, stored, turn in (("plain", self.photos[1], "image", UP, 0), ("turned", self.photos[6], "image", (UP[1], UP[0]), 90),
                                               ("video", self.videos[0], "video", UP, 0)):
            with self.subTest(name):
                file, was, now = self.moved(name, path, kind, stored)
                win = self.window()
                del win.relink                                 # (the real one, answered)
                win.ask_relink = lambda proj, gone, **k: (QDialog.Accepted, ({was: now}, {now: library.probe(now)}, False))
                self.assertTrue(win.open_path(file))
                m = self.check(win, turn)
                self.assertEqual((m["path"], m["width"], m["height"]), (now, *UP))

    def test_back_while_it_is_open(self):
        """Nothing to tell: no undo step, and no unsaved change for it."""
        file, was, now = self.moved("later", self.photos[1])
        win = self.window()
        self.assertTrue(win.open_path(file))
        self.assertIsNone(next(project.all_clips(win.proj))["media"]["turn"])
        steps = len(win.history.undo_stack)
        shutil.copy(now, was)
        win.recheck_missing()
        self.check(win, 0)
        self.assertEqual((len(win.history.undo_stack), win.dirty), (steps, False))


if __name__ == "__main__":
    unittest.main()
