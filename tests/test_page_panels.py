"""The panels follow the page (剪輯 / 聲音 / 製圖), not the kind of compound that is open: page_rules.py, in a real window."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import project  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()
S = 1_000_000
FRAME = round(S / 30)
EDIT, SOUND, DRAW = 0, 1, 2


def setUpModule():
    MainWindow.app_root = lambda self: HOME
    MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
    MainWindow.show_project_manager = lambda self, *a, **k: None       # (a modal dialog would wait for a click)


def run_for(seconds=0.1):
    loop = QEventLoop()
    QTimer.singleShot(round(seconds * 1000), loop.quit)
    loop.exec()


def until(true, seconds=20):
    """Wait for what comes from another thread (the player's picture and playhead): as long as it takes, whatever else the machine does."""
    loop, left = QEventLoop(), seconds * 100
    while not true() and left > 0:
        QTimer.singleShot(10, loop.quit)
        loop.exec()
        left -= 1
    return true()


def text(cid, us=4 * S):
    return {"id": cid, "type": "text", "name": cid, "start_us": 0, "duration_us": us, "source_start_us": 0,
            "text": {"content": cid, "size": 40}, "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}


def use(cid, kid, at, us=4 * S):
    return {"id": cid, "type": "compound", "name": kid, "start_us": at, "duration_us": us, "source_start_us": 0, "compound_id": kid,
            "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}}


def compound(name, clips, us, **more):
    return dict({"name": name, "width": 640, "height": 360, "duration_us": us,
                 "tracks": [{"id": f"{name}{i}", "kind": "video", "name": f"V{i + 1}", "clips": [c]} for i, c in enumerate(clips)]}, **more)


def make():
    """A timeline with a clip of each kind of compound on it: plain, still, component, still component (and a still in the plain one)."""
    p = project.new(640, 360, 30.0)
    p["compounds"].update(
        plain=compound("plain", [text("a1"), text("a2"), use("a3", "still", 0)], 4 * S),
        still=compound("still", [text("b1", FRAME), text("b2", FRAME)], FRAME, static=True),
        comp=compound("comp", [text("d1")], 4 * S, component=True, params=[]),
        stillcomp=compound("stillcomp", [text("e1", FRAME)], FRAME, static=True, component=True, params=[]))
    sound = {"id": "s1", "type": "audio", "name": "s1", "start_us": 0, "duration_us": 20 * S, "source_start_us": 0,
             "media": {"path": "/nowhere.wav", "duration_us": 20 * S}}
    p["tracks"][:] = [{"id": "t0", "kind": "audio", "name": "A1", "clips": [sound]},
                      {"id": "t1", "kind": "video", "name": "V1",
                       "clips": [use("u1", "plain", 0), use("u2", "still", 5 * S), use("u3", "comp", 10 * S), use("u4", "stillcomp", 15 * S)]}]
    p["duration_us"] = 20 * S
    return project.link(p)


class WindowTest(unittest.TestCase):
    def window(self, proj=None):
        win = MainWindow()
        self.addCleanup(win.close)
        self.addCleanup(setattr, win, "dirty", False)
        win.relink = lambda pr: True
        win.resize(1600, 950)
        win.show()
        win.set_project(proj or make())
        run_for(0.3)
        return win


    def go_to(self, win, frame):
        self.assertTrue(until(lambda: win.length > frame))
        win.seek(frame)
        self.assertTrue(until(lambda: win.pos == frame))


class LeaveTests(WindowTest):
    def test_esc_goes_back_to_where_the_playhead_was(self):
        win = self.window()
        for kid in ("plain", "still"):
            self.go_to(win, 180)
            win.open_in_tab(kid)
            run_for()
            self.assertEqual(win.open_kid(), kid)
            win.leave_compound()
            run_for()
            self.assertEqual((win.path_ids, win.pos), ([], 180), kid)


if __name__ == "__main__":
    unittest.main()
