"""AI 去背: soft picture -> outlines -> bezier paths, following outlines through a video, the models' download and the way the
networks are fed (with stand-in sessions: the real ones are checked only when their files are there)."""
import copy
import hashlib
import os
import pathlib
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import curves, edit, masks, matting  # noqa: E402
from test_edit import S, proj  # noqa: E402

W, H = 480, 270


def soft(draw, blur=1.0):
    """A soft picture (float32, 0 - 1) of what draw(ImageDraw) paints white."""
    im = Image.new("L", (W, H), 0)
    draw(ImageDraw.Draw(im))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(blur)), np.float32) / 255.0


def two_shapes(d):
    d.ellipse((60, 40, 240, 230), fill=255)         # a blob with a hole in it, and a rectangle with real corners
    d.ellipse((110, 100, 170, 160), fill=0)
    d.rectangle((300, 70, 420, 200), fill=255)


def render(paths):
    """The mask of paths as the program draws it: bool H x W."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    im = masks.path_picture(paths, W, H, 0.0)
    return np.ndarray((H, W, 4), np.uint8, buffer=im.bits(), strides=(im.bytesPerLine(), 4, 1))[..., 3] > 127


def iou(a, b):
    return float(np.logical_and(a, b).sum()) / max(float(np.logical_or(a, b).sum()), 1.0)


class Outlines(unittest.TestCase):
    def test_marching_squares_orientation(self):
        loops = matting.contours(soft(two_shapes), 0.5)
        areas = sorted(matting.signed_area(p) for p in loops)
        self.assertEqual(len(loops), 3)
        self.assertLess(areas[0], 0)
        self.assertLess(areas[1], 0)                 # (the subject on the left: outlines of a thing negative, of a hole positive)
        self.assertGreater(areas[2], 0)
        self.assertAlmostEqual(-areas[0], np.pi * 90 * 95 - 0, delta=0.12 * np.pi * 90 * 95)

    def test_loops_reach_the_border(self):
        full = np.ones((20, 30), np.float32)
        (loop,) = matting.contours(full, 0.5)
        self.assertEqual((loop[:, 0].min(), loop[:, 0].max(), loop[:, 1].min(), loop[:, 1].max()), (0, 30, 0, 20))

    def test_saddle_is_one_way(self):
        a = np.zeros((6, 6), np.float32)
        a[2, 2] = a[3, 3] = 1.0                      # (two pixels touching at a corner: the saddle; where they join depends on the centre)
        self.assertEqual(len(matting.contours(a, 0.6)), 2)
        self.assertEqual(len(matting.contours(a, 0.4)), 1)
        self.assertTrue(all(len(p) >= 3 for p in matting.contours(a, 0.6)))

    def test_trace_matches_the_picture(self):
        prob = soft(two_shapes)
        paths = matting.trace(prob, matting.Options())
        self.assertEqual(len(paths), 3)
        self.assertTrue(all(sub["closed"] and len(sub["nodes"]) >= 4 for sub in paths))
        self.assertGreater(iou(render(paths), prob >= 0.5), 0.975)
        self.assertGreater(iou(render(matting.trace(prob, matting.Options(precision=100))), prob >= 0.5), 0.985)
        rect = next(sub for sub in paths if sub["nodes"][0][0] > 0.6)
        self.assertEqual(len(rect["nodes"]), 4)       # (corners stay corners: a rectangle is four nodes with no handles)
        self.assertTrue(all(abs(v) < 1e-9 for n in rect["nodes"] for v in n[2:]))

    def test_precision_is_nodes(self):
        prob = soft(two_shapes)
        count = lambda v: sum(len(s["nodes"]) for s in matting.trace(prob, matting.Options(precision=v)))
        self.assertLess(count(10), count(100))
        self.assertLessEqual(count(60), count(100))

    def test_grow_shrink_and_clean(self):
        prob = soft(two_shapes)
        area = lambda **kw: render(matting.trace(prob, matting.Options(**kw))).sum()
        self.assertGreater(area(grow=6), area())
        self.assertLess(area(grow=-6), area())
        speck = soft(lambda d: (two_shapes(d), d.ellipse((440, 10, 448, 18), fill=255)))
        self.assertEqual(len(matting.trace(speck, matting.Options(clean=0))), 4)
        self.assertEqual(len(matting.trace(speck, matting.Options(clean=50))), 3)

    def test_nothing_in_it(self):
        self.assertEqual(matting.trace(np.zeros((H, W), np.float32)), [])

    def test_a_big_picture_is_traced_small(self):
        prob = np.asarray(Image.fromarray((soft(two_shapes) * 255).astype(np.uint8)).resize((W * 8, H * 8)), np.float32) / 255
        loops, size = matting.loops_of(prob, matting.Options())
        self.assertEqual(max(size), matting.TRACE_SIDE)
        self.assertLessEqual(max(p[:, 0].max() for p in loops), size[0])

    def test_two_node_loops_get_more(self):
        circle = soft(lambda d: d.ellipse((200, 100, 240, 140), fill=255))
        (path,) = matting.trace(circle, matting.Options(precision=0))
        self.assertGreaterEqual(len(path["nodes"]), 4)


class Video(unittest.TestCase):
    def frames(self, n=6):
        out = []
        for i in range(n):
            out.append(soft(lambda d, i=i: (d.ellipse((60 + 20 * i, 60, 180 + 20 * i, 200), fill=255),
                                            d.rectangle((300, 100 + 6 * i, 360, 160 + 6 * i), fill=255) if i != 3 else None)))
        return out

    def test_tracks_keep_their_nodes(self):
        opts = matting.Options()
        frames = self.frames()
        tracker = matting.Tracker((W, H), opts)
        for p in frames:
            tracker.add(matting.loops_of(p, opts)[0])
        per = tracker.paths()
        self.assertEqual(len(per), 6)
        shape = lambda paths: [len(s["nodes"]) for s in paths]
        self.assertEqual(len(per[0]), 2)
        self.assertTrue(all(shape(f) == shape(per[0]) for f in per))                  # (frame 3 had no rectangle: it is a point there)
        for p, paths in zip(frames, per):
            if p is not frames[3]:
                self.assertGreater(iou(render(paths), p >= 0.5), 0.9)
        mid = curves.blend(per[0], per[1], 0.5)                                       # (so the keyframes blend)
        self.assertEqual(shape(mid), shape(per[0]))
        self.assertGreater(iou(render(mid), (frames[0] >= 0.5) | (frames[1] >= 0.5)), 0.8)

    def test_a_new_outline_starts_a_track(self):
        opts = matting.Options()
        tracker = matting.Tracker((W, H), opts)
        tracker.add(matting.loops_of(soft(lambda d: d.ellipse((50, 50, 150, 150), fill=255)), opts)[0])
        tracker.add(matting.loops_of(soft(lambda d: (d.ellipse((50, 50, 150, 150), fill=255), d.rectangle((300, 60, 400, 160), fill=255))), opts)[0])
        per = tracker.paths()
        self.assertEqual([len(f) for f in per], [2, 2])
        self.assertLess(render(per[0]).sum(), 0.6 * render(per[1]).sum())            # (before it came, the rectangle was a point)

    def test_a_speck_of_one_frame_is_noise(self):
        opts = matting.Options(clean=0)
        tracker = matting.Tracker((W, H), opts)
        for i in range(4):
            tracker.add(matting.loops_of(soft(lambda d, i=i: (d.ellipse((50 + 10 * i, 50, 150 + 10 * i, 150), fill=255),
                                                              d.ellipse((400, 200, 412, 212), fill=255) if i == 2 else None)), opts)[0])
        self.assertEqual({len(f) for f in tracker.paths()}, {1})

    def test_hide_path_shows_nothing(self):
        self.assertEqual(int(render(matting.hide_path()).sum()), 0)


class Editing(unittest.TestCase):
    def paths(self, shift=0.0):
        return [{"nodes": [[0.2 + shift, 0.2, 0, 0, 0, 0], [0.6 + shift, 0.2, 0, 0, 0, 0], [0.6 + shift, 0.7, 0, 0, 0, 0]], "closed": True}]

    def test_one_picture(self):
        p = proj()
        edit.set_mask_cut(p, "c1", self.paths(), None, 0.02)
        m = edit.find(p, "c1")[1]["mask"]
        self.assertEqual((m["kind"], m["paths"], m["feather"]), ("path", self.paths(), 0.02))
        edit.set_mask_cut(p, "c1", self.paths(0.1), 0)                                   # (not animated: replaced)
        self.assertEqual(edit.find(p, "c1")[1]["mask"]["paths"], self.paths(0.1))

    def test_a_video(self):
        p = proj()
        edit.set_mask_cut_keys(p, "c1", [(S, self.paths(0.1)), (0, self.paths()), (S // 2, self.paths(0.05))], 0.0)
        m = edit.find(p, "c1")[1]["mask"]
        self.assertEqual([k[0] for k in m["paths"]["keys"]], [0, S // 2, S])
        self.assertAlmostEqual(curves.value(m["paths"], S // 4)[0]["nodes"][0][0], 0.225)
        self.assertAlmostEqual(curves.value(m["paths"], S)[0]["nodes"][0][0], 0.3)
        edit.set_mask_cut(p, "c1", self.paths(0.3), S // 4)                              # (animated: a keyframe at the playhead)
        self.assertEqual([k[0] for k in edit.find(p, "c1")[1]["mask"]["paths"]["keys"]], [0, S // 4, S // 2, S])
        with self.assertRaises(edit.EditError):
            edit.set_mask_cut_keys(p, "c1", [])


class Hair(unittest.TestCase):
    def strands(self):
        """A dark head with fine hairs on a light wall, and a cut of it that is blurry (a small network's)."""
        rng = np.random.default_rng(3)
        W_, H_ = 512, 320
        t = Image.new("L", (W_, H_), 0)
        d = ImageDraw.Draw(t)
        d.ellipse((190, 100, 320, 260), fill=255)
        for _ in range(30):
            x, y = rng.uniform(210, 300), 150
            pts = [(x, y)]
            for _k in range(6):
                x += rng.normal(0, 5) + (x - 255) * 0.1
                y -= rng.uniform(6, 11)
                pts.append((x, y))
            d.line(pts, fill=255, width=1)
        truth = np.asarray(t, np.float32) / 255
        rgb = (truth[..., None] * np.array([40, 30, 25]) + (1 - truth[..., None]) * np.array([200, 190, 170])).astype(np.uint8)
        soft = np.clip(np.asarray(t.filter(ImageFilter.GaussianBlur(2.5)), np.float32) / 255, 0, 1)
        return rgb, soft

    def test_a_fringe_is_found_round_the_subject(self):
        rgb, soft = self.strands()
        hair = matting.hair_matte(rgb, soft)
        self.assertIsNotNone(hair)
        self.assertEqual(hair.shape, soft.shape)
        self.assertEqual(hair.dtype, np.uint8)
        self.assertEqual(int(hair[soft > 0.99].max()), 0)                       # (what the path covers needs none)
        self.assertEqual(int(hair[290:, :].max()), 0)                           # (far from the subject: none)
        self.assertGreater(int(hair[40:100, 200:310].max()), 100)               # (where the hairs go: there is)

    def test_hard_edges_have_no_fringe(self):
        rgb = np.full((100, 160, 3), 120, np.uint8)
        soft = np.zeros((100, 160), np.float32)
        soft[20:80, 40:120] = 1.0
        self.assertIsNone(matting.hair_matte(rgb, soft))

    def test_it_goes_into_the_mask_picture(self):
        rgb, soft = self.strands()
        hair = matting.hair_png(matting.hair_matte(rgb, soft))
        paths = [{"nodes": [[0.4, 0.4, 0, 0, 0, 0], [0.6, 0.4, 0, 0, 0, 0], [0.6, 0.6, 0, 0, 0, 0], [0.4, 0.6, 0, 0, 0, 0]], "closed": True}]

        def alpha(h):
            im = masks.path_picture(paths, 256, 160, 0.0, h)
            return np.ndarray((160, 256, 4), np.uint8, buffer=im.bits(), strides=(im.bytesPerLine(), 4, 1))[..., 3].copy()
        plain, withhair = alpha(None), alpha(hair)
        self.assertTrue((withhair >= plain).all())                              # (it only adds)
        self.assertGreater(int((withhair != plain).sum()), 50)

    def test_the_mask_shows_it_unless_it_is_off(self):
        from kiasecut import render
        rgb, soft = self.strands()
        hair = matting.hair_png(matting.hair_matte(rgb, soft))
        p = proj()
        paths = [{"nodes": [[0.4, 0.4, 0, 0, 0, 0], [0.6, 0.4, 0, 0, 0, 0], [0.6, 0.6, 0, 0, 0, 0], [0.4, 0.6, 0, 0, 0, 0]], "closed": True}]
        edit.set_mask_cut(p, "c1", paths, None, 0.0, hair)
        c = edit.find(p, "c1")[1]
        r = render.Renderer.__new__(render.Renderer)
        self.assertEqual(r.matte_compound(c["mask"], 0)["hair"]["png"], hair["png"])
        edit.set_mask_hair(p, "c1", False)
        self.assertIsNone(r.matte_compound(c["mask"], 0)["hair"])
        edit.set_mask_hair(p, "c1", True)
        self.assertIsNotNone(r.matte_compound(c["mask"], 0)["hair"])
        self.assertEqual(copy.deepcopy(c["mask"])["hair"]["png"], hair["png"])  # (it is plain data: copies, saves, undoes)


class Models(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = os.environ.get("KIASECUT_MATTING_MODELS")
        os.environ["KIASECUT_MATTING_MODELS"] = os.path.join(self.tmp.name, "models")
        self.saved = copy.deepcopy(matting.MODELS)
        self.addCleanup(lambda: (matting.MODELS.update(self.saved), os.environ.pop("KIASECUT_MATTING_MODELS", None),
                                 self.old and os.environ.__setitem__("KIASECUT_MATTING_MODELS", self.old)))

    def serve(self, data, digest=None):
        src = os.path.join(self.tmp.name, "src.onnx")
        with open(src, "wb") as f:
            f.write(data)
        matting.MODELS["birefnet"] = ("b.onnx", len(data), digest or hashlib.sha256(data).hexdigest(), pathlib.Path(src).as_uri())      # (file:///C:/... on Windows)

    def test_download_checks_and_names(self):
        data = os.urandom(3_000_000)
        self.serve(data)
        seen = []
        self.assertFalse(matting.has_model("birefnet"))
        matting.download_model("birefnet", lambda d, t: seen.append((d, t)))
        self.assertTrue(matting.has_model("birefnet"))
        self.assertEqual(seen[-1], (len(data), len(data)))
        self.assertFalse(any(f.endswith(".part") for f in os.listdir(matting.data_dir())))

    def test_the_old_model_goes_when_the_new_one_has_come(self):
        os.makedirs(matting.data_dir())
        old = os.path.join(matting.data_dir(), matting.OLD_FILES[0])
        with open(old, "wb") as f:
            f.write(b"old")
        self.serve(os.urandom(1000), digest="0" * 64)
        with self.assertRaises(matting.MattingError):
            matting.download_model("birefnet")
        self.assertTrue(os.path.exists(old))                 # (a failed download keeps the old one)
        self.serve(os.urandom(1000))
        matting.download_model("birefnet")
        self.assertFalse(os.path.exists(old))
        self.assertTrue(matting.has_model("birefnet"))

    def test_a_wrong_file_is_thrown_away(self):
        self.serve(os.urandom(1000), digest="0" * 64)
        with self.assertRaises(matting.MattingError):
            matting.download_model("birefnet")
        self.assertEqual(os.listdir(matting.data_dir()), [])
        self.assertFalse(matting.has_model("birefnet"))

    def test_cancel(self):
        self.serve(os.urandom(3_000_000))
        with self.assertRaises(matting.Cancelled):
            matting.download_model("birefnet", cancelled=lambda: True)
        self.assertEqual(os.listdir(matting.data_dir()), [])

    def test_the_registry(self):
        for key, (name, size, digest, url) in self.saved.items():
            self.assertEqual(len(digest), 64)
            self.assertRegex(url, r"/resolve/[0-9a-f]{40}/|/releases/download/models-\d+/")   # (pinned to a commit, or our own release)
            self.assertGreater(size, 1_000_000)
        self.assertEqual([k for k, _, _ in matting.downloads()], list(self.saved))


class FakeSession:
    def __init__(self, fn):
        self.fn = fn

    def run(self, _names, feeds):
        return self.fn(feeds)


class Networks(unittest.TestCase):
    def engine(self, **fns):
        e = matting.Engine()
        e.session = lambda key: FakeSession(fns[key])
        return e

    def test_segment_scales_back(self):
        seen = {}

        def birefnet(feeds):
            x = feeds["input_image"]
            seen["shape"] = x.shape
            out = np.full((1, 1, 512, 512), -10.0, np.float32)
            out[0, 0, 128:384, 256:512] = 10.0                                       # (the right half, the middle two quarters)
            return [out]
        rgb = np.zeros((90, 160, 3), np.uint8)
        p = self.engine(birefnet=birefnet).segment(rgb)
        self.assertEqual(seen["shape"], (1, 3, 512, 512))
        self.assertEqual(p.shape, (90, 160))
        self.assertGreater(p[45, 120], 0.99)
        self.assertLess(p[45, 20], 0.01)
        self.assertLess(p[5, 120], 0.01)

    def test_a_click_is_found_where_it_was_made(self):
        """A wide picture is put in a corner of a square (padding right and below): a click and the answer must still agree."""
        def encoder(feeds):
            x = feeds["pixel_values"]
            self.assertEqual(x.shape, (1, 3, 1024, 1024))
            self.assertTrue(np.all(x[0, :, 700:, :] == 0))                           # (a 2:1 picture is 512 high: the rest is padding)
            return [np.zeros((1, 256, 64, 64), np.float32), np.zeros((1, 256, 64, 64), np.float32)]

        def decoder(feeds):
            (x, y), = feeds["input_points"][0, 0]
            m = np.full((1, 1, 3, 256, 256), -10.0, np.float32)
            cx, cy = int(x / 4), int(y / 4)                                          # (the "thing" is a block around the click, in the network's picture)
            m[0, 0, :, max(cy - 8, 0):cy + 8, max(cx - 8, 0):cx + 8] = 10.0
            return [np.array([[[0.5, 0.9, 0.7]]], np.float32), m]
        e = self.engine(**{"sam-encoder": encoder, "sam-decoder": decoder})
        rgb = np.zeros((100, 200, 3), np.uint8)
        emb = e.embed(rgb)
        r = e.refine(emb, [(150, 40)], [1])
        self.assertEqual(r.shape, (100, 200))
        ys, xs = np.nonzero(r > 0.5)
        self.assertAlmostEqual(float(xs.mean()), 150, delta=3)
        self.assertAlmostEqual(float(ys.mean()), 40, delta=3)


class RealModels(unittest.TestCase):
    @unittest.skipUnless(matting.available() and matting.has_models(list(matting.MODELS)), "the AI 去背 models are not downloaded")
    def test_a_subject_is_cut_out(self):
        rng = np.random.default_rng(1)
        bg = Image.fromarray((rng.random((270, 480, 3)) * 60 + 120).astype(np.uint8)).filter(ImageFilter.GaussianBlur(5))
        d = ImageDraw.Draw(bg)
        d.ellipse((150, 40, 330, 250), fill=(200, 60, 50))
        rgb = np.asarray(bg, np.uint8)
        e = matting.Engine()
        try:
            prob = e.segment(rgb)
            self.assertGreater(float(prob[130:160, 220:260].mean()), 0.8)             # (in the middle of it)
            self.assertLess(float(prob[:20, :20].mean()), 0.2)                        # (in the corner)
            paths = matting.trace(prob)
            self.assertTrue(1 <= len(paths) <= 3)
            emb = e.embed(rgb)
            again = e.refine(emb, [(240, 145)], [1])
            self.assertGreater(float((again > 0.5)[130:160, 220:260].mean()), 0.8)
        finally:
            e.close()


if __name__ == "__main__":
    unittest.main()
