"""降噪 (one frame: bilateral / non-local means) and 時間降噪 (the clip drawn at the frames round this one, merged a pixel at a
time by how alike they are): noise goes, edges and moving things stay."""
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, project, render, videoreader  # noqa: E402
from kiasecut.build import find_ffmpeg  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
W, H, FPS, FRAMES = 320, 180, 30, 12


def gl_renderer(get):
    try:
        from kiasecut import glrender
        return glrender.GLRenderer(get)
    except Exception:
        return None


def noisy_video(folder):
    """Grey, left half dark and right half light, with new noise every frame; a white square crossing it fast."""
    rng = np.random.default_rng(3)
    out = os.path.join(folder, "noisy.mp4")
    proc = subprocess.Popen([find_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                             "-i", "-", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", out], stdin=subprocess.PIPE)
    for i in range(FRAMES):
        f = np.full((H, W, 3), 70.0)
        f[:, W // 2:] = 190.0
        f += rng.normal(0, 14, (H, W, 1))
        x = 20 + i * 25
        f[20:50, x:x + 30] = 255.0
        proc.stdin.write(f.round().clip(0, 255).astype(np.uint8).tobytes())
    proc.stdin.close()
    proc.wait()
    return out


class Spatial(unittest.TestCase):
    def test_noise_goes_edge_stays(self):
        eng, d = fx.Engine(), fx.get("builtin:denoise")
        rng = np.random.default_rng(0)
        clean = np.zeros((90, 160, 3))
        clean[:, :80], clean[:, 80:] = 0.3, 0.8
        noisy = np.clip(clean + rng.normal(0, 0.05, clean.shape), 0, 1)
        pic = np.concatenate([(noisy * 255).round().astype(np.uint8), np.full((90, 160, 1), 255, np.uint8)], 2)
        for method in ("雙邊", "非局部均值"):
            vals = {q.name: fx.uniform_value(q, method if q.name == "method" else None, 0) for q in d.params}
            out = eng.run(d, vals, pic)[..., :3] / 255.0
            self.assertLess(out[10:80, 10:70].std(), noisy[10:80, 10:70].std() * 0.6, method)
            self.assertLess(out[45, 77, 0], 0.4, method)                # (the edge is not smeared)
            self.assertGreater(out[45, 82, 0], 0.7, method)


class Temporal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.video = noisy_video(tempfile.mkdtemp())

    def project(self, on):
        p = project.new(W, H, FPS)
        c = {"id": "v", "type": "video", "name": "x", "start_us": 0, "duration_us": int(FRAMES / FPS * S), "source_start_us": 0,
             "media": {"path": self.video, "duration_us": int(FRAMES / FPS * S), "width": W, "height": H}, "transform": {}}
        if on:
            c["effects"] = [{"id": "e", "filter": project.TEMPORAL_DENOISE_FILTER, "enabled": True, "params": {"frames": 2, "strength": 0.08}}]
        p["tracks"] = [{"id": "t", "kind": "video", "name": "v", "clips": [c]}]
        project.link(p)
        project.refresh_duration(p)
        return p

    def check(self, make):
        frame = 6
        got = []
        for on in (False, True):
            readers = videoreader.Readers()
            renderer = make(lambda path, us, w, h, **_: readers.get(path, us, w, h))
            if renderer is None:
                self.skipTest("no GL")
            p = self.project(on)
            for f in range(frame):                                   # (played from the start: the reader goes forward)
                renderer.render(p, f, W, H)
            got.append(render.image_to_array(renderer.render(p, frame, W, H))[..., :3].astype(float))
            self.assertEqual(renderer.errors, [])
            readers.close()
        plain, quiet = got
        flat = (slice(80, 170), slice(20, 140))
        self.assertLess(quiet[flat].std(), plain[flat].std() * 0.7)
        x = 20 + frame * 25                                         # (the square, moving 25 px a frame: no ghost of it)
        self.assertGreater(quiet[35, x + 15].mean(), 235)
        self.assertLess(abs(quiet[35, x - 30 + 15].mean() - plain[35, x - 30 + 15].mean()), 25)
        self.assertLess(abs(quiet[35, x + 25 + 15].mean() - plain[35, x + 25 + 15].mean()), 25)

    def test_cpu(self):
        self.check(render.Renderer)

    def test_gpu(self):
        self.check(gl_renderer)

    def test_times_inside_the_clip(self):
        p = self.project(True)
        c = p["tracks"][0]["clips"][0]
        times, _ = project.denoise_times(c, 0, FPS)
        self.assertEqual(times[0], 0)
        self.assertTrue(all(0 <= u < c["duration_us"] for u in times))
        self.assertEqual(len(times), 3)                             # (no frames before the first)


if __name__ == "__main__":
    unittest.main()


class AI(unittest.TestCase):
    def setUp(self):
        from kiasecut import aidenoise
        if not aidenoise.available():
            self.skipTest("no Open Image Denoise")
        self.A = aidenoise

    def test_noise_goes(self):
        rng = np.random.default_rng(0)
        clean = np.zeros((90, 160, 3), np.float32)
        clean[:, :80], clean[:, 80:] = 0.3, 0.8
        noisy = np.clip(clean + rng.normal(0, 0.05, clean.shape), 0, 1).astype(np.float32)
        out = self.A.denoise(noisy, "快")
        self.assertLess(out[10:80, 10:70].std(), noisy[10:80, 10:70].std() * 0.3)
        self.assertLess(out[45, 76, 0], 0.4)
        self.assertGreater(out[45, 84, 0], 0.7)
        self.assertIs(self.A.denoise(noisy, "快"), out)                 # (kept)

    def test_as_effect_and_node(self):
        rng = np.random.default_rng(1)
        pic = np.full((90, 160, 4), 255, np.uint8)
        pic[..., :3] = np.clip(120 + rng.normal(0, 14, (90, 160, 1)), 0, 255).astype(np.uint8)
        e = {"id": "e", "filter": project.AI_DENOISE_FILTER, "params": {"quality": "快"}}
        r = render.Renderer(None)
        out = r.ai_denoised(e, pic, 0)
        self.assertLess(out[..., 0].astype(float).std(), pic[..., 0].astype(float).std() * 0.3)
        r.editing = True
        self.assertIsNone(r.ai_denoised(dict(e, params={"preview": False}), pic, 0))
        from kiasecut import nodegraph as ng
        from test_nodegraph import engine
        g = ng.new_graph()
        n = ng.add_node(g, {"type": ng.FILTER, "ref": "builtin:ai_denoise"})
        ng.connect(g, "input", n, "src")
        ng.connect(g, n, "output", "src")
        eng = engine()
        pool = ng.Pool(eng)
        with eng.ctx:
            src = eng.ctx.texture((160, 90), 4, pic.tobytes())
            errors = []
            tex, owner = ng.evaluate(eng, g, ng.default_params(g), src, 160, 90, pool.alloc, pool.free, errors=errors)
            got = ng.read_rgba8(tex).copy()
        self.assertEqual(errors, [])
        self.assertLess(got[..., 0].astype(float).std(), pic[..., 0].astype(float).std() * 0.3)

    def test_in_both_renderers(self):
        from PIL import Image
        rng = np.random.default_rng(2)
        path = os.path.join(tempfile.mkdtemp(), "n.png")
        Image.fromarray(np.clip(120 + rng.normal(0, 14, (H, W, 1)), 0, 255).astype(np.uint8)[..., 0]).convert("RGB").save(path)
        for make in (render.Renderer, gl_renderer):
            stds = []
            for on in (False, True):
                p = project.new(W, H, FPS)
                c = {"id": "a", "type": "image", "name": "x", "start_us": 0, "duration_us": S, "source_start_us": 0,
                     "media": {"path": path, "width": W, "height": H}, "transform": {}}
                if on:
                    c["effects"] = [{"id": "e", "filter": project.AI_DENOISE_FILTER, "enabled": True, "params": {"quality": "快"}}]
                p["tracks"] = [{"id": "t", "kind": "video", "name": "v", "clips": [c]}]
                project.link(p)
                project.refresh_duration(p)
                r = make(None)
                if r is None:
                    break
                stds.append(render.image_to_array(r.render(p, 0, W, H))[20:160, 20:300, 0].astype(float).std())
                self.assertEqual(r.errors, [])
            if len(stds) == 2:
                self.assertLess(stds[1], stds[0] * 0.3, make)
