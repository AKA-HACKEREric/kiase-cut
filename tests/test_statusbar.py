"""The status bar's cells (ui/statusbar.py): the frame's time, which cells are shown (remembered), what they say,
and the temporary messages beside them."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QPoint, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import framecache, fx, gpu, proxies  # noqa: E402
from kiasecut.ui import statusbar  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiasecut.ui.player import FrameStat, Worker  # noqa: E402
from test_edit import S, animated, proj  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()                       # (never the user's own Library and root folder)
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")


def run_for(seconds):
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()


def wait(what, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        run_for(0.05)
    return False


class TimeTests(unittest.TestCase):
    def test_milliseconds_up_to_1000_then_seconds(self):
        self.assertEqual(statusbar.frame_time(0.0042), "4.2 ms")
        self.assertEqual(statusbar.frame_time(0.023), "23 ms")
        self.assertEqual(statusbar.frame_time(0.9994), "999 ms")
        self.assertEqual(statusbar.frame_time(1.0), "1000 ms")
        self.assertEqual(statusbar.frame_time(1.0006), "1.00 s")
        self.assertEqual(statusbar.frame_time(12.345), "12.35 s")

    def test_frame_cell(self):
        stat = lambda took, cached: FrameStat(took, cached, 960, 540, True)
        self.assertEqual(statusbar.frame_text(None), "單幀 —")
        self.assertEqual(statusbar.frame_text(stat(0.84, False)), "單幀 840 ms")
        self.assertEqual(statusbar.frame_text(stat(0.84, True)), "快取 · 840 ms")
        self.assertEqual(statusbar.frame_text(stat(None, True)), "快取")

    def test_fps_cell(self):
        self.assertEqual(statusbar.fps_text(False, 12.0, 30.0), ("30 fps", False))
        self.assertEqual(statusbar.fps_text(False, None, 24000 / 1001), ("23.98 fps", False))
        self.assertEqual(statusbar.fps_text(True, None, 30.0), ("— / 30 fps", False))
        self.assertEqual(statusbar.fps_text(True, 29.9, 30.0), ("29.9 / 30 fps", False))
        self.assertEqual(statusbar.fps_text(True, 18.2, 30.0), ("18.2 / 30 fps", True))


class WorkerTests(unittest.TestCase):
    def test_rate_counted_over_the_last_second(self):
        w = Worker()
        for i in range(60):
            w._count_fps(i / 30)
        self.assertAlmostEqual(w.real_fps, 30.0, places=3)
        for i in range(1, 20):                      # slower now: the old pictures are forgotten
            w._count_fps(59 / 30 + i / 10)
        self.assertAlmostEqual(w.real_fps, 10.0, places=3)
        w._restart_fps()
        self.assertIsNone(w.real_fps)
        w._count_fps(100.0)
        self.assertIsNone(w.real_fps)
        w._count_fps(103.0)                         # pictures three seconds apart
        self.assertAlmostEqual(w.real_fps, 1 / 3)

    def test_forget_takes_a_still_stretchs_picture(self):
        c = framecache.FrameCache(1 << 20)
        c.set_still([(10, 20)])
        img = QImage(4, 4, QImage.Format_RGBA8888)
        c.put(12, "g", img)
        c.put(30, "g", img.copy())
        self.assertTrue(c.has(17, "g"))
        c.forget(17)
        self.assertFalse(c.has(12, "g"))
        self.assertTrue(c.has(30, "g"))
        self.assertEqual(c.bytes, img.sizeInBytes())


class VisibilityTests(unittest.TestCase):
    def test_remembered(self):
        s = QSettings(os.path.join(tempfile.mkdtemp(), "s.ini"), QSettings.IniFormat)
        self.assertEqual(statusbar.load_hidden(s), set())
        statusbar.save_hidden(s, {"memory", "renderer"})
        s.sync()
        self.assertEqual(statusbar.load_hidden(QSettings(s.fileName(), QSettings.IniFormat)), {"memory", "renderer"})
        statusbar.save_hidden(s, set())
        self.assertEqual(statusbar.load_hidden(s), set())
        s.setValue(statusbar.HIDDEN_KEY, "gone_cell,fps")
        self.assertEqual(statusbar.load_hidden(s), {"fps"})

    def test_narrow_bar_drops_cells(self):
        strip = statusbar.StatusStrip()
        full = strip.wide
        strip.set_room(full - 1)
        self.assertEqual([k for k, _r in strip.shown], [k for k, _n, _w in statusbar.CELLS if k != "renderer"])
        strip.set_room(0)
        self.assertEqual(strip.shown, [])
        strip.set_room(full)
        self.assertEqual(strip.wide, full)

    def test_only_a_changed_cell_is_painted(self):
        strip = statusbar.StatusStrip()
        strip.show()
        run_for(0.05)
        strip.set("frame", "單幀 5 ms")
        run_for(0.05)
        before = strip.paints
        for _ in range(20):
            strip.set("frame", "單幀 5 ms")
        run_for(0.05)
        self.assertEqual(strip.paints, before)
        strip.close()


WIDE = 2000          # (room for every cell: the offscreen platform's font on Windows is wider, at 1700 two cells were left out)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.was = gpu.enabled
        cls.win = MainWindow()
        gpu.enabled = False
        cls.win.resize(WIDE, 900)
        cls.win.show()
        run_for(0.2)

    @classmethod
    def tearDownClass(cls):
        cls.win.dirty = False
        cls.win.close()
        gpu.enabled = cls.was

    def test_messages_still_show_beside_the_cells(self):
        win = self.win
        win.statusBar().showMessage("已匯入 3 個素材", 300)
        self.assertEqual(win.statusBar().currentMessage(), "已匯入 3 個素材")
        run_for(0.1)
        self.assertTrue(win.status.strip.isVisible())
        self.assertGreaterEqual(win.status.strip.x(), statusbar.MESSAGE_MIN - 20)
        run_for(0.5)
        self.assertEqual(win.statusBar().currentMessage(), "")        # (gone when its time is up, as before)
        win.statusBar().showMessage("點一下要用的素材")
        win.statusBar().clearMessage()
        self.assertEqual(win.statusBar().currentMessage(), "")

    def test_narrowing_the_window(self):
        win = self.win
        strip, bar = win.status.strip, win.statusBar()
        run_for(0.1)
        full = strip.wide
        self.assertEqual(strip.width(), full)
        self.assertLess(bar.minimumSizeHint().width(), 300)     # (the cells never keep the window wide)
        try:
            for w in (1300, 1100, 900):
                win.resize(w, 900)
                run_for(0.15)
                self.assertLessEqual(strip.width(), max(0, bar.width() - statusbar.MESSAGE_MIN))
                self.assertEqual(strip.width(), strip.wide)
                self.assertTrue(all(r.right() < strip.width() for _k, r in strip.shown))
        finally:
            win.resize(WIDE, 900)
            run_for(0.15)
        self.assertEqual(strip.width(), full)

    def test_hiding_a_cell_is_remembered(self):
        status = self.win.status
        act = next(a for a in status.visibility_menu().actions() if a.text() == "記憶體")
        self.assertTrue(act.isChecked())
        act.setChecked(False)
        try:
            self.assertIsNone(status.strip.rect_of("memory"))
            self.assertEqual(statusbar.load_hidden(self.win.settings()), {"memory"})
        finally:
            status.show_cell("memory", True)
        self.assertIsNotNone(status.strip.rect_of("memory"))
        self.assertEqual(statusbar.load_hidden(self.win.settings()), set())

    def test_the_cache_folder_cell(self):
        win, status = self.win, self.win.status
        root = tempfile.mkdtemp()
        old = win.project_cache_dirs
        win.project_cache_dirs = lambda: [root]
        had, win.proj = win.proj, win.proj or proj()
        try:
            with open(os.path.join(root, "a.npy"), "wb") as fh:
                fh.write(b"x" * 3 * 1024 * 1024)
            status.folder_changed()
            self.assertTrue(wait(lambda: status.strip.text("folder") == "快取資料夾 3.0 MB"))
            self.assertIn("清除專案緩存…", [a.text() for a in status.menu_for("folder").actions()])
            os.remove(os.path.join(root, "a.npy"))
            status.folder_changed()
            self.assertTrue(wait(lambda: status.strip.text("folder") == "快取資料夾 0 B"))
        finally:
            win.project_cache_dirs, win.proj = old, had

    def test_click_opens_that_cells_menu(self):
        strip = self.win.status.strip
        run_for(0.05)
        got = []
        strip.clicked.connect(lambda key, _at: got.append(key))
        QTest.mouseClick(strip, Qt.LeftButton, pos=strip.rect_of("quality").center())
        self.assertEqual(got, ["quality"])
        run_for(0.05)
        self.win.status.menu.close()

    def test_every_menu_is_built(self):
        for key, _name, _w in statusbar.CELLS:
            self.assertTrue(self.win.status.menu_for(key).actions(), key)

    def test_quality_menu_changes_the_preview(self):
        win = self.win
        was = win.quality_box.currentIndex()
        try:
            next(a for a in win.status.menu_for("quality").actions() if a.text() == "1/4×").trigger()
            self.assertEqual(win.player.worker.quality, 0.25)
            win.status.refresh()
            self.assertTrue(win.status.strip.text("quality").startswith("1/4×"))
        finally:
            win.quality_box.setCurrentIndex(was)

    def test_cache_menu(self):
        win = self.win
        menu = lambda: {a.text(): a for a in win.status.menu_for("cache").actions()}
        try:
            menu()["啟用 RAM 預覽快取"].trigger()
            self.assertFalse(win.ram_cache_settings()["ram_cache"])
            self.assertTrue(wait(lambda: not win.player.worker.cache_on))
            win.status.refresh()
            self.assertEqual(win.status.strip.text("cache"), "快取 關閉")
            self.assertFalse(menu()["10%"].isEnabled())
        finally:
            win.status.set_ram("ram_cache", True)
        menu()["10%"].trigger()
        self.assertEqual(win.ram_cache_settings()["ram_share"], 10)
        win.status.set_ram("ram_share", 25)

    def test_jobs_cell(self):
        status = self.win.status
        self.assertTrue(wait(lambda: not status.jobs()))
        status.task("a", "匯入中", 0.45)
        fx_name = "測試效果"
        for fn in fx.compile_listeners:
            fn(fx_name, False)
        was = proxies.pending
        proxies.pending = lambda: 2
        try:
            status.refresh()
            self.assertEqual(status.strip.text("jobs"), "匯入中 45% ＋2")
            self.assertEqual(status.strip.cells["jobs"][1], 0.45)
            self.assertEqual([a.text() for a in status.menu_for("jobs").actions()],
                             ["匯入中 45%", f"編譯 shader：{fx_name}", "製作代理檔（剩 2 個）"])
        finally:
            proxies.pending = was
            for fn in fx.compile_listeners:
                fn(fx_name, True)
            status.task_done("a")
        self.assertEqual(status.strip.text("jobs"), "")
        self.assertEqual([a.text() for a in status.menu_for("jobs").actions()], ["目前沒有背景工作"])

    def test_a_drawn_frame_is_told_then_kept(self):
        win, worker = self.win, self.win.player.worker
        p = proj()
        worker.set_cache(True, False, 0.25)
        worker.set_view(p, tempfile.mkdtemp())
        self.assertTrue(wait(lambda: worker.stat is not None and worker.view is p))
        worker.request_seek(5)
        self.assertTrue(wait(lambda: worker.pos == 5 and worker.stat is not None))
        run_for(0.4)
        first = worker.stat
        worker.request_seek(5)                          # the same frame again: out of the RAM preview
        self.assertTrue(wait(lambda: worker.stat.cached))
        self.assertIsNotNone(worker.stat.took)
        self.assertGreater(worker.stat.took, 0)
        drawn = worker.recent[0]
        worker.recompute_frame()
        self.assertTrue(wait(lambda: not worker.stat.cached and worker.recent[0] > drawn))
        self.assertFalse(first is worker.stat)
        worker.clear_cache()
        self.assertTrue(wait(lambda: worker.drop_request is None and not worker.cache.frames))
        win.status.refresh()
        self.assertIn("單幀", win.status.strip.text("frame"))
        self.assertEqual(win.status.strip.text("quality").split(" · ")[1], f"{worker.stat.w}×{worker.stat.h}")

    def test_drawing_ahead_tells_where_it_is(self):
        worker = self.win.player.worker
        seen = []
        was = worker._send_bar

        def look(force=False):
            if worker.filling is not None:
                seen.append(worker.filling)
            was(force)

        worker._send_bar = look
        try:
            moving = proj()
            animated(moving["tracks"][0]["clips"][0])    # (every frame of its first second is another picture)
            worker.set_cache(True, True, 0.25)
            worker.set_view(moving, tempfile.mkdtemp())
            self.assertTrue(wait(lambda: worker.view is moving))
            worker.clear_cache()
            self.assertTrue(wait(lambda: len(seen) > 3, 30), (worker.fill_pending, worker.pos, len(worker.cache.frames), worker.cache.still))
            frame, done, total = seen[-1]
            self.assertLess(done, total)
            self.assertTrue(wait(lambda: not worker.fill_pending, 60))
            self.assertIsNone(worker.filling)
        finally:
            worker._send_bar = was
            worker.set_cache(True, False, 0.25)


if __name__ == "__main__":
    unittest.main()
