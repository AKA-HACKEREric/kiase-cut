"""設定 > 緩存大小上限: the least recently used cache files go when the caches are over it; nothing else does."""
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import audiomix, cachelimit, workspace  # noqa: E402


def put(path, size, age=0, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data * size)
    t = time.time() - age
    os.utime(path, (t, t))


class Trim(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.cache = os.path.join(self.top, "0123456789abcdef")        # (a project's, next to the others')
        self.other = os.path.join(self.top, "fedcba9876543210")
        self.addCleanup(shutil.rmtree, self.top, True)

    def test_oldest_goes_first_across_projects_and_new_ones_stay(self):
        put(os.path.join(self.cache, "audio", "old.npy"), 1000, age=5000)
        put(os.path.join(self.other, "audio", "older.npy"), 1000, age=9000)
        put(os.path.join(self.cache, "audio", "now.npy"), 1000, age=0)
        freed = cachelimit.trim(self.top, 2000)
        self.assertEqual(freed, 1000)
        self.assertFalse(os.path.exists(os.path.join(self.other, "audio", "older.npy")))
        self.assertTrue(os.path.exists(os.path.join(self.cache, "audio", "old.npy")))

    def test_used_a_moment_ago_is_spared_for_the_limit_but_not_when_the_disk_is_full(self):
        put(os.path.join(self.cache, "audio", "a.bin"), 1000, age=10)
        self.assertEqual(cachelimit.trim(self.top, 100), 0)
        self.assertEqual(cachelimit.free_up(self.top, 500, spare_recent=False), 1000)

    def test_only_cache_kinds_and_never_a_part(self):
        put(os.path.join(self.cache, "audio", "w.npy.part"), 1000, age=9000)
        put(os.path.join(self.cache, "notes", "n.txt"), 1000, age=9000)
        put(os.path.join(self.cache, "peaks", "p.bin"), 1000, age=9000)
        cachelimit.trim(self.top, 1)
        self.assertTrue(os.path.exists(os.path.join(self.cache, "audio", "w.npy.part")))
        self.assertTrue(os.path.exists(os.path.join(self.cache, "notes", "n.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.cache, "peaks", "p.bin")))

    def test_a_proxy_video_goes_with_its_parts_and_notes(self):
        d = os.path.join(self.cache, "proxy")
        for n in ("video-ab12.mp4", "video-ab12-0.mp4", "video-ab12-1.mp4", "video-ab12.json"):
            put(os.path.join(d, n), 100, age=9000)
        put(os.path.join(d, "video-cd34.mp4"), 100, age=9000)
        cachelimit.trim(self.top, 100)
        left = os.listdir(d)
        self.assertEqual(len(left), 1 if left == ["video-cd34.mp4"] else 4)          # one family goes whole, never half
        self.assertTrue(left in (["video-cd34.mp4"],) or all(n.startswith("video-ab12") for n in left))

    def test_a_sound_still_being_filled_is_not_taken(self):
        f = os.path.join(self.cache, "audio", "k.npy")
        put(f, 2000, age=60, data=b"\0")
        with open(f, "r+b") as fh:
            fh.write(audiomix._npy_header(0))
        self.assertEqual(cachelimit.free_up(self.top, 10, spare_recent=False), 0)

    def test_no_limit_means_nothing_goes(self):
        put(os.path.join(self.cache, "audio", "a.npy"), 1000, age=9000)
        self.assertEqual(cachelimit.trim(self.top, 0), 0)

    def test_top_of(self):
        self.assertEqual(cachelimit.top_of("/x/y/Cache"), os.path.abspath("/x/y/Cache"))
        self.assertEqual(cachelimit.top_of("/x/projects/abc"), os.path.abspath("/x/projects"))
        self.assertEqual(cachelimit.top_of("/x/cache/unsaved/k1"), os.path.abspath("/x/cache"))


class FolderOfTheUser(unittest.TestCase):
    """緩存位置 > 自訂 can be any folder, with the user's own files next to the project caches: only what is in the folders the
    program made itself (<cache_id>/<kind>, unsaved/<key>/<kind>) is cache."""

    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top, True)

    def make(self, *paths, age=9000):
        files = [os.path.join(self.top, *p.split("/")) for p in paths]
        for f in files:
            put(f, 1000, age=age)
        return files

    def caches(self):
        """The cache folders of a saved and of an unsaved project as the program names them, in top."""
        from kiasecut.ui.main_window import MainWindow
        saved = workspace.cache_id({"info": {"created": "2026-01-01T00:00:00+00:00"}}, "/x")
        with mock.patch("kiasecut.ui.main_window.QStandardPaths.writableLocation", lambda _where: self.top):
            unsaved = MainWindow.cache_dir(SimpleNamespace(root=None, proj={}))
        return saved, os.path.relpath(unsaved, self.top).replace("\\", "/")

    def test_the_users_files_stay_and_the_cache_goes(self):
        saved, unsaved = self.caches()
        mine = self.make("素材/audio/x.wav", "notes/text/a.txt", "audio/song.wav", "proxy/video-ab12.mp4", "unsaved/text/b.txt",
                         "unsaved/mine/audio/c.wav", "素材/" + saved + "/audio/d.wav", saved + "/other/audio/e.wav", age=90000)
        cache = self.make(saved + "/audio/a.npz", saved + "/text/k_frames/0.png", unsaved + "/peaks/p.bin")
        self.assertEqual(cachelimit.total(self.top), 3000)
        self.assertEqual(cachelimit.trim(self.top, 1), 3000)
        self.assertEqual([f for f in mine if not os.path.exists(f)], [])
        self.assertEqual([f for f in cache if os.path.exists(f)], [])

    def test_a_full_disk_takes_only_cache(self):
        saved, _unsaved = self.caches()
        mine, = self.make("素材/audio/x.wav", age=90000)
        cache, = self.make(saved + "/audio/a.npz")
        with mock.patch("shutil.disk_usage", lambda p: mock.Mock(free=0)):
            self.assertFalse(cachelimit.make_room(os.path.join(self.top, saved), 10 ** 9))
        self.assertTrue(os.path.exists(mine))
        self.assertFalse(os.path.exists(cache))

    def test_a_folder_of_the_user_named_cache_is_not_a_projects_own(self):
        self.top = os.path.join(self.top, "Cache")
        saved, _unsaved = self.caches()
        mine, = self.make("audio/x.wav", age=90000)
        cache, = self.make(saved + "/audio/a.npz")
        with mock.patch("shutil.disk_usage", lambda p: mock.Mock(free=0)):
            cachelimit.make_room(os.path.join(self.top, saved), 10 ** 9)
        self.assertTrue(os.path.exists(mine))
        self.assertFalse(os.path.exists(cache))

    def test_the_cache_in_a_project_still_goes(self):
        self.top = os.path.join(self.top, "Cache")
        mine, = self.make("media/audio/x.wav", age=90000)
        cache, = self.make("audio/a.npz")
        with mock.patch("shutil.disk_usage", lambda p: mock.Mock(free=0)):
            cachelimit.make_room(self.top, 10 ** 9)
        self.assertTrue(os.path.exists(mine))
        self.assertFalse(os.path.exists(cache))

    def test_other_folders_are_not_looked_through(self):
        saved, _unsaved = self.caches()
        self.make("素材/audio/x.wav", saved + "/audio/a.npz")
        seen, scandir = [], os.scandir
        with mock.patch("os.scandir", lambda p: seen.append(str(p)) or scandir(p)):
            cachelimit.total(self.top)
        self.assertTrue(seen)
        self.assertEqual([p for p in seen if "素材" in p], [])


class FullDisk(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.cache = os.path.join(self.top, "0123456789abcdef")
        self.addCleanup(shutil.rmtree, self.top, True)

    def usage(self, free):
        return mock.patch("shutil.disk_usage", lambda p: mock.Mock(free=free()))

    def test_old_files_are_removed_for_room_and_nothing_said(self):
        f = os.path.join(self.cache, "audio", "old.npy")
        put(f, 5000, age=5000)
        said = []
        with mock.patch.object(cachelimit, "say", said.append), mock.patch.object(cachelimit, "MARGIN", 0):
            with self.usage(lambda: 10000 + (0 if os.path.exists(f) else 6000)):
                self.assertTrue(cachelimit.make_room(self.cache, 12000))
        self.assertFalse(os.path.exists(f))
        self.assertEqual(said, [])

    def test_no_room_even_then_says_so_once_and_a_short_one_is_not_said(self):
        said = []
        with mock.patch.object(cachelimit, "say", said.append), mock.patch.object(cachelimit, "MARGIN", 0):
            with self.usage(lambda: 100):
                self.assertFalse(cachelimit.make_room(self.cache, 10 ** 9))
                self.assertFalse(cachelimit.make_room(self.cache, 10 ** 9, warn=False))
        self.assertEqual(len(said), 1)

    def test_a_long_sound_with_no_room_is_not_decoded(self):
        key = ("x.wav", 0, audiomix.RAM_MAX_US + 10 ** 6, 0)
        with mock.patch.object(audiomix, "media_start", lambda p, s: 0.0), mock.patch.object(cachelimit, "make_room", lambda *a, **k: False):
            with self.assertRaises(OSError):
                audiomix.decode(self.cache, key)


if __name__ == "__main__":
    unittest.main()
