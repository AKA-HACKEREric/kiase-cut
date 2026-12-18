"""防手震 (stabilize.py, filters/stabilize.glsl): the camera's path found from a shaking video, the settings turned into the
effect's keys, the effect in the edit (its settings change the keys at once), and the shader moving the frame back."""
import math
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import curves, edit, fx, project, stabilize  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
W, H, FPS, FRAMES = 480, 270, 30, 45


def shake(i):
    """The camera's shake in frame i: (x px, y px, degrees) of the window it sees the scene through."""
    return 9 * math.sin(i * 0.9), 6 * math.cos(i * 1.3), 1.5 * math.sin(i * 0.7)


def make_video(folder):
    rng = np.random.default_rng(5)
    base = rng.random((H * 2 // 8, W * 2 // 8)) * 255
    scene = Image.fromarray(base.astype(np.uint8)).resize((W * 2, H * 2), Image.BICUBIC)
    out = os.path.join(folder, "shaky.mp4")
    proc = subprocess.Popen([find_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", str(FPS),
                             "-i", "-", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    for i in range(FRAMES):
        x, y, a = shake(i)
        turned = scene.rotate(a, resample=Image.BICUBIC, center=(W + x, H + y))
        left, top = int(round(W / 2 + x)), int(round(H / 2 + y))
        proc.stdin.write(np.asarray(turned.crop((left, top, left + W, top + H))).tobytes())
    proc.stdin.close()
    proc.wait()
    return out


def video_clip(path):
    return {"id": "v", "type": "video", "name": "x", "start_us": 0, "duration_us": int(FRAMES / FPS * S), "source_start_us": 0,
            "media": {"path": path, "duration_us": int(FRAMES / FPS * S), "width": W, "height": H}, "transform": {}}


class Maths(unittest.TestCase):
    def test_fit_a_similarity(self):
        rng = np.random.default_rng(1)
        a = rng.random((30, 2)) * 200 - 100
        ang, k, t = math.radians(3), 1.05, (4.0, -2.0)
        A, B = k * math.cos(ang), k * math.sin(ang)
        b = np.stack([A * a[:, 0] - B * a[:, 1] + t[0], B * a[:, 0] + A * a[:, 1] + t[1]], 1)
        b[:4] += 40                                         # (four that move on their own)
        got = stabilize.fit_similarity(a, b)
        self.assertTrue(np.allclose(got, [A, B, *t], atol=1e-6))

    def test_rolling_shutter_does_not_leak_into_the_turn(self):
        rng = np.random.default_rng(3)
        a = rng.random((40, 2)) * 300 - 150
        ang, t, g, h = math.radians(1.0), (6.0, -3.0), 0.03, -0.01            # (a quick sideways move: x shears down the frame)
        A, B = math.cos(ang), math.sin(ang)
        b = np.stack([A * a[:, 0] - B * a[:, 1] + t[0] + g * a[:, 1], B * a[:, 0] + A * a[:, 1] + t[1] + h * a[:, 1]], 1)
        plain = stabilize.fit_similarity(a, b)
        self.assertGreater(abs(math.degrees(math.atan2(plain[1], plain[0])) - 1.0), 0.3)       # (the plain fit takes the shear for a turn)
        got = stabilize.fit_similarity(a, b, rolling=True)
        self.assertEqual(len(got), 4)
        self.assertAlmostEqual(math.degrees(math.atan2(got[1], got[0])), 1.0, places=3)
        self.assertTrue(np.allclose(got[2:], t, atol=1e-6))

    def test_moving_zoom_follows_the_shake(self):
        calm = [(0.0, 0.0, 0.0, 1.0)] * 60
        big = [(0.06, -0.03, 2.5, 1.0)] * 10
        corr = {i * 33333: m for i, m in enumerate(calm + big + calm)}
        still = stabilize.needed_zoom(corr, 9 / 16)
        zoom = stabilize.moving_zoom(corr, 9 / 16, 30, 0.5)
        for t, m in corr.items():
            self.assertGreaterEqual(zoom[t] + 1e-9, stabilize._zoom_for(m, 9 / 16))        # (never less than the frame needs)
        self.assertAlmostEqual(max(zoom.values()), still, places=6)
        self.assertEqual(zoom[0], 1.0)                                                      # (calm at the start: not zoomed at all)
        path = [[t, -m[0], -m[1], -m[2], 1.0] for t, m in corr.items()]               # (the path that locking turns into corr)
        got = stabilize.keys(path, {"mode": "鎖定", "edge": stabilize.EDGE_MOVING}, 30, 9 / 16)
        self.assertTrue(curves.is_animated(got["zm"]))
        got = stabilize.keys(path, {"mode": "鎖定", "edge": stabilize.EDGE_STILL}, 30, 9 / 16)
        self.assertEqual(got["vx"], 0.0)                                                    # (rolling is 0: nothing keyed for it)

    def test_rolling_keys_follow_the_speed(self):
        path = [[i * 33333, 0.002 * i * i, 0.0, 0.0, 1.0] for i in range(20)]               # (speeding up sideways)
        got = stabilize.keys(path, {"rolling": 0.5, "edge": stabilize.EDGE_NONE}, 30, 9 / 16)
        vx = [k[1] for k in got["vx"]["keys"]]
        self.assertAlmostEqual(vx[10], 0.5 * 0.002 * 2 * 10, places=4)
        self.assertEqual(got["zm"], 1.0)

    def test_lock_and_smooth(self):
        path = [[i * 33333, 0.01 * math.sin(i), 0.0, 2.0 * math.sin(i * 0.5), 1.0] for i in range(60)]
        locked = stabilize.corrections(path, {"mode": "鎖定"}, 30)
        for p in path:
            dx, _dy, da, _k = locked[p[0]]
            self.assertAlmostEqual(p[1] + dx, 0.0, places=9)                  # (every frame back where the first was)
            self.assertAlmostEqual(p[3] + da, 0.0, places=9)
        smooth = stabilize.corrections(path, {"mode": "平滑", "smoothing": 2.0}, 30)
        after = [p[1] + smooth[p[0]][0] for p in path]
        self.assertLess(np.std(np.diff(after)), np.std(np.diff([p[1] for p in path])) / 5)
        off = stabilize.corrections(path, {"mode": "鎖定", "fix_rot": False}, 30)
        self.assertTrue(all(v[2] == 0.0 for v in off.values()))

    def test_edge_zoom_covers_every_frame(self):
        corr = {0: (0.0, 0.0, 0.0, 1.0), 1: (0.05, -0.02, 2.0, 1.0)}
        z = stabilize.needed_zoom(corr, 9 / 16)
        self.assertGreater(z, 1.05)
        for dx, dy, da, k in corr.values():
            c, s = math.cos(math.radians(-da)), math.sin(math.radians(-da))
            for px, py in stabilize._sampled([(-0.5, -9 / 32), (0.5, 9 / 32)], dx, dy, c, s, k, z):
                self.assertLessEqual(abs(px), 0.5 + 1e-6)
                self.assertLessEqual(abs(py), 9 / 32 + 1e-6)
        self.assertEqual(stabilize.needed_zoom({0: (0.0, 0.0, 0.0, 1.0)}, 9 / 16), 1.0)


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class Analysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = make_video(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_shake_is_found(self):
        path = stabilize.analyse(video_clip(self.path), FPS)
        self.assertEqual(len(path), FRAMES)
        x0, y0, a0 = shake(0)
        for i, (t, x, y, a, k) in enumerate(path):
            sx, sy, sa = shake(i)
            # (the camera moved by (sx, sy) and turned by sa: what it sees moved the other way)
            self.assertAlmostEqual(x * W, -(sx - x0), delta=1.5, msg=f"frame {i} x")
            self.assertAlmostEqual(y * W, -(sy - y0), delta=1.5, msg=f"frame {i} y")
            self.assertAlmostEqual(a, -(sa - a0), delta=0.35, msg=f"frame {i} angle")      # (PIL turns it anticlockwise: the y-down angle is minus)
            self.assertAlmostEqual(k, 1.0, delta=0.01)

    def test_the_effect_in_the_edit(self):
        p = project.new(W, H, FPS)
        c = video_clip(self.path)
        p["tracks"] = [{"id": "t1", "kind": "video", "name": "v", "clips": [c]}]
        project.link(p)
        path = stabilize.analyse(c, FPS)
        e = stabilize.put_effect(p, "v", path, FPS)
        self.assertEqual(e["filter"], stabilize.REF)
        self.assertGreater(e["params"]["zm"], 1.0)
        self.assertTrue(curves.is_animated(e["params"]["sx"]))
        edit.set_param(p, "v", "fx:" + e["id"], "edge", "不放大（留空白）")
        self.assertEqual(e["params"]["zm"], 1.0)                                   # (the keys made again at once)
        edit.set_param(p, "v", "fx:" + e["id"], "mode", "鎖定")
        x = [k[1] for k in e["params"]["sx"]["keys"]]
        self.assertAlmostEqual(x[5] + path[5][1], path[0][1], places=5)
        again = stabilize.put_effect(p, "v", path, FPS)
        self.assertIs(again, e)                                                     # (a new analysis goes into the effect there is)
        self.assertEqual(len(c["effects"]), 1)

    def test_locked_frames_stand_still(self):
        try:
            eng = fx.Engine()
        except fx.FilterError:
            self.skipTest("no OpenGL for filters")
        from kiasecut import tracking
        c = video_clip(self.path)
        path = stabilize.analyse(c, FPS)
        e = {"filter": stabilize.REF, "params": {"mode": "鎖定"}, "analysis": {"frames": path}}
        stabilize.regenerate(c, e, FPS)
        d = fx.get(stabilize.REF)
        fr = tracking.Frames(self.path, (W, H), FPS, 0)
        outs = []
        try:
            for i in (0, 5, 11, 20, 33):
                t = path[i][0]
                g = fr.get(t)
                rgba = np.repeat(g[..., None], 4, axis=2).astype(np.uint8)
                rgba[..., 3] = 255
                vals = {q.name: fx.uniform_value(q, e["params"].get(q.name), t) for q in d.params}
                outs.append(eng.run(d, vals, rgba)[..., 0].astype(np.float32))
        finally:
            fr.close()
        for i, o in enumerate(outs[1:], 1):
            A, B, tx, ty = stabilize.frame_motion(outs[0], o)
            self.assertLess(math.hypot(tx, ty), 1.2, f"frame {i}: still moves {tx:.2f}, {ty:.2f} px")
            self.assertLess(abs(math.degrees(math.atan2(B, A))), 0.3, f"frame {i}: still turns")


class Shader(unittest.TestCase):
    def test_moves_the_frame_back(self):
        try:
            eng = fx.Engine()
        except fx.FilterError:
            self.skipTest("no OpenGL for filters")
        d = fx.get(stabilize.REF)
        self.assertIsNone(d.error)
        pic = np.zeros((90, 160, 4), np.uint8)
        pic[40:50, 70:90] = 255                                 # (a white box in the middle)
        vals = {q.name: fx.uniform_value(q, None, 0) for q in d.params}
        self.assertEqual(np.abs(eng.run(d, vals, pic).astype(int) - pic).max(), 0)       # (no keys: as it came)
        vals.update(sx=10 / 160, sy=0.0)
        out = eng.run(d, vals, pic)
        cols = np.nonzero(out[45, :, 0] > 128)[0]
        self.assertEqual((cols.min(), cols.max()), (80, 99))                            # (moved 10 px right)
        vals.update(sx=0.0, zm=2.0)
        out = eng.run(d, vals, pic)
        cols = np.nonzero(out[45, :, 0] > 128)[0]
        self.assertEqual((cols.min(), cols.max()), (60, 99))                            # (zoomed in about the middle)
        vals.update(zm=1.0, vx=0.0625)                          # (a row lower down was taken later: put back by its row's share of the speed)
        pic = np.zeros((80, 160, 4), np.uint8)
        pic[:, 100:110] = 255                                   # (a white bar)
        out = eng.run(d, vals, pic)
        top = np.nonzero(out[10, :, 0] > 128)[0]
        bottom = np.nonzero(out[70, :, 0] > 128)[0]
        self.assertAlmostEqual(top.min() - bottom.min(), 7.5, delta=1.0)                # (a row lower down is read from further right: 10 px a frame's height)



if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(find_ffmpeg(), "no ffmpeg")
class InTheWindow(unittest.TestCase):
    def test_right_click_stabilize(self):
        import shutil
        import time
        from kiasecut import library, workspace
        from kiasecut.ui.main_window import MainWindow
        tmp = library.norm(tempfile.mkdtemp(prefix="stab-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(tmp + "/one/media")
        video = make_video(tmp + "/one/media")
        f = tmp + "/one/one.kiasecut.json"
        p = project.new(W, H, FPS)
        workspace.ensure_info(p, f)
        (it,) = library.add_files(p, [video])
        cid = library.place_item(p, it, None, 0)["id"]
        workspace.save(p, f, backup=False)
        w = MainWindow()
        w.resize(1200, 800)
        w.show()
        self.assertTrue(w.open_path(f))
        steps = len(w.history.undo_stack)
        w.on_clip_action("stabilize", cid)
        end = time.monotonic() + 60
        c = edit.find(w.container(), cid)[1]
        while time.monotonic() < end and not c.get("effects"):
            APP.processEvents()
            time.sleep(0.02)
            c = edit.find(w.container(), cid)[1]
        (e,) = c["effects"]
        self.assertEqual(e["filter"], stabilize.REF)
        self.assertEqual(len(e["analysis"]["frames"]), FRAMES)
        self.assertEqual(len(w.history.undo_stack), steps + 1)
        w.dirty = False
        w.close_project()
        w.close()
