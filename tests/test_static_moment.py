"""靜態複合片段: made from the moment at the playhead it looks as that moment did, goes on doing so after the first edit inside, and
its kept picture (render.still / glrender.gl_still) is drawn again when something it only names changes: a mask's compound, a
global parameter, a file that is back."""
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, glrender, lfo, pathfollow, project, render, stillspans  # noqa: E402
from kiasecut.session import OPEN_PREFIX, Session  # noqa: E402
from test_edit import S, clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
W, H = 320, 180
try:
    glrender.GLRenderer().close()
    HAVE_GL = True
except Exception:
    HAVE_GL = False


def film(_path, us, _w, _h):
    """A video whose grey is its time: 25 a second."""
    im = QImage(64, 36, QImage.Format_ARGB32_Premultiplied)
    v = min(255, round(us / S * 25))
    im.fill(QColor(v, v, v))
    return im


def renderers():
    return [render.Renderer(film)] + ([glrender.GLRenderer(film)] if HAVE_GL else [])


def video(cid, start=0, dur=4 * S, **kw):
    return clip(cid, start, dur, type="video", media={"path": "v.mp4", "width": 64, "height": 36, "duration_us": 60 * S}, **kw)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.paths = {}
        for name in ("red", "green", "blue", "white"):
            im = QImage(160, 90, QImage.Format_ARGB32_Premultiplied)
            im.fill(QColor(name))
            cls.paths[name] = os.path.join(cls.dir, name + ".png").replace("\\", "/")
            im.save(cls.paths[name])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def pic(self, cid, name, start=0, dur=4 * S, **tf):
        c = clip(cid, start, dur, media={"path": self.paths[name], "width": 160, "height": 90})
        c["transform"].update(tf)
        return c

    def level(self, *tracks):
        p = project.new(1920, 1080, 30)
        p["tracks"][:] = [{"id": f"t{i}", "kind": "video", "name": f"v{i}", "clips": cs} for i, cs in enumerate(tracks)]
        project.link(p)
        project.refresh_duration(p)
        return p

    def shot(self, p, t_us, r=None, missing=()):
        q = project.link(json.loads(project.dumps(p)))
        project.refresh_duration(q)
        pathfollow.resolve(q)
        q["missing"] = list(missing)
        r = r or render.Renderer(film)
        img = r.render(q, round(t_us / S * 30), W, H).convertToFormat(QImage.Format_RGBA8888)
        self.assertEqual(r.errors, [])
        return np.frombuffer(img.constBits(), np.uint8).reshape(H, W, 4)[..., :3].astype(int).copy()

    def grey(self, p, t_us, r=None, **kw):
        return int(self.shot(p, t_us, r, **kw)[H // 2, W // 2, 0])

    def same(self, a, b, what):
        """Alike but for the edges of things (a kept picture is drawn a little larger and made smaller)."""
        off = np.abs(a - b).max(axis=2) > 8
        inner = np.lib.stride_tricks.sliding_window_view(off, (3, 3)).all(axis=(2, 3))
        self.assertFalse(inner.any(), f"{what}: {off.mean():.1%} of the picture")


class KeptPictureTests(Base):
    def test_a_masks_compound_changes(self):
        for r in renderers():
            p = self.level([self.pic("a", "white")])
            mk = edit.add_compound(p)
            m = p["compounds"][mk]
            m["tracks"][0]["clips"] = [self.pic("m", "red", 0, 5 * S, scale=.3)]
            edit.set_mask(p, "a", "compound")
            edit.set_mask_compound(p, "a", mk, m)
            project.link(p)
            edit.make_compound(p, p, ["a"], 0, static=True)
            self.assertLess((self.shot(p, 0, r) > 128).mean(), 0.2)
            m["tracks"][0]["clips"][0]["transform"]["scale"] = 1.0
            self.assertGreater((self.shot(p, 0, r) > 128).mean(), 0.9, type(r).__name__)

    def test_a_global_parameter_changes(self):
        for r in renderers():
            a = self.pic("a", "white")
            a["expr"] = {"transform.opacity": "amt"}
            p = self.level([a])
            made = edit.add_rack_param(p, "amt", 50.0)
            edit.add_rack_param(p, "other", 1.0)
            edit.make_compound(p, p, ["a"], 0, static=True)
            self.assertAlmostEqual(self.grey(p, 0, r), 127, delta=2)
            kept = r.gl_stills if hasattr(r, "gl_stills") else r.stills
            n = len(kept)
            edit.set_rack_value(p, "r2", 5.0)
            self.grey(p, 0, r)
            self.assertEqual(len(kept), n)                                  # (one it does not read)
            edit.set_rack_value(p, made["id"], 100.0)
            self.assertGreater(self.grey(p, 0, r), 250, type(r).__name__)
            edit.set_rack_value(p, made["id"], 50.0)
            edit.toggle_rack_key(p, made["id"], 0)
            edit.set_rack_value(p, made["id"], 100.0, 2 * S)
            got = [self.grey(p, t, r) for t in (0, S, 2 * S)]
            for x, want in zip(got, (127, 191, 255)):
                self.assertAlmostEqual(x, want, delta=2)
            self.assertEqual(stillspans.frame_spans(p, 60), [])

    def test_a_file_that_is_back(self):
        for r in renderers():
            p = self.level([self.pic("a", "white")])
            edit.make_compound(p, p, ["a"], 0, static=True)
            self.assertLess(self.grey(p, 0, r, missing=[self.paths["white"]]), 200)
            self.assertEqual(self.grey(p, 0, r), 255, type(r).__name__)


if __name__ == "__main__":
    unittest.main()
