"""分離時間 (nodegraph/valuenodes.py): a time as the numbers it is made of; the computer's clock in the preview and in an export."""
import datetime
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, glrender, gpu, nodegraph as ng, project, render, renderexport, stillspans, textvars  # noqa: E402
from kiasecut.nodegraph import kinds as K, validate, values  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000
CLOCK, ELAPSED, START = "系統時間", "持續時間", "從「開始」起算"
NOW = datetime.datetime(2026, 12, 27, 21, 5, 7, 500000).timestamp()          # (a Sunday)


def made(out="second", **settings):
    """A project whose one clip shows an output of 分離時間 as words."""
    p = project.new(320, 180, 10)
    c = edit.add_time(p, 0, "elapsed")
    c["text"].update(content="x", vars=[])
    c["duration_us"] = 3 * S
    e = edit.add_effect(p, c["id"], fx.GRAPH)
    n = edit.add_graph_node(p, c["id"], e["id"], {"type": "filter", "ref": "builtin:nodes/time_split"})
    text = edit.add_graph_node(p, c["id"], e["id"], {"type": "source", "kind": "text"})
    edit.connect_graph(p, c["id"], e["id"], n, text, "content", out)
    end = next(i for i, node in e["graph"]["nodes"].items() if node["type"] == ng.OUTPUT)
    edit.connect_graph(p, c["id"], e["id"], text, end, ng.sockets(e["graph"]["nodes"][end])[0][0])
    for k, v in settings.items():
        e["params"][ng.param_key(n, k)] = v
    return p, e, n


def pixels(img):
    img = img.convertToFormat(img.Format.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 4].copy()


class SplitTests(unittest.TestCase):
    def parts(self, t_us=0, **settings):
        _p, e, n = made(**settings)
        v = values.Values(None, e, ng.flatten(e["graph"]), t_us, (320, 180), 30.0)
        self.assertEqual(validate.errors(e["graph"]), [])
        return [v.out(n, o)[1] for o in ("year", "month", "day", "weekday", "hour", "hour12", "minute", "second", "exact", "half", "part")]

    def test_the_computers_clock(self):
        with textvars.clock_at(NOW):
            self.assertEqual(self.parts()[:10], [2026, 12, 27, 7, 21, 9, 5, 7, 7.5, "PM"])
            self.assertAlmostEqual(self.parts()[10], (21 * 3600 + 5 * 60 + 7.5) / 86400)
            self.assertEqual(self.parts(add=3 * 3600.0)[:10], [2026, 12, 28, 1, 0, 12, 5, 7, 7.5, "AM"])

    def test_how_long_the_clip_has_shown(self):
        self.assertEqual(self.parts(90061_250_000, origin=ELAPSED)[:9], [0, 0, 1, 0, 1, 1, 1, 1, 1.25])
        self.assertEqual(self.parts(999_999.67, origin=ELAPSED)[7], 1)
        self.assertEqual(self.parts(0, origin=ELAPSED, add=-5.0)[2:9], [0, 0, 0, 12, 0, 0, 0.0])

    def test_from_a_start(self):
        self.assertEqual(self.parts(5 * S, origin=START, start="2026-12-31 23:59:58")[:8], [2027, 1, 1, 5, 0, 12, 0, 3])
        self.assertEqual(self.parts(0, origin=START, start="9999-12-31", add=1e10)[:4], [0, 0, 0, 0])
        self.assertEqual(self.parts(0, origin=START, start="?")[:3], [2026, 1, 1])

    def test_the_kinds(self):
        _p, e, n = made()
        v = values.Values(None, e, ng.flatten(e["graph"]), 0, (320, 180), 30.0)
        self.assertEqual([v.out(n, o)[0] for o in ("year", "exact", "half")], [K.INT, K.FLOAT, K.STRING])

    def test_the_start_shows_only_where_it_is_used(self):
        d = fx.get("builtin:nodes/time_split")
        self.assertEqual([fx.shown(d, "start", {"origin": o}) for o in (CLOCK, ELAPSED, START)], [False, False, True])


class ClockTests(unittest.TestCase):
    def test_what_shows_the_clock(self):
        for origin, want in ((CLOCK, True), (ELAPSED, False), (START, False)):
            p, _e, _n = made(origin=origin)
            self.assertEqual((stillspans.shows_clock(p), renderexport.needs_renderer(p)), (want, True))
            self.assertEqual(stillspans.frame_spans(p, 30), [])
        for source in ("clock", "elapsed"):
            p = project.new(320, 180, 10)
            c = edit.add_time(p, 0, source)
            self.assertEqual((stillspans.shows_clock(p), renderexport.needs_renderer(p)), (source == "clock",) * 2)
            inside = {"tracks": [{"clips": [{"id": "x", "type": "compound", "compound_id": "k"}]}], "compounds": {"k": {"tracks": [{"clips": [c]}]}}}
            self.assertEqual(stillspans.shows_clock(inside), source == "clock")

    def renderers(self):
        yield render.Renderer()
        if gpu.enabled:
            r = glrender.make()
            if isinstance(r, glrender.GLRenderer):
                yield r

    def test_the_same_frame_at_another_time_is_another_picture(self):
        p, _e, _n = made()
        for r in self.renderers():
            def draw(at):
                with textvars.clock_at(at):
                    return pixels(r.render(p, 3, 320, 180, alpha=True))
            first = draw(NOW)
            self.assertEqual(list(r.errors), [])
            self.assertTrue(first.any())
            self.assertTrue(np.array_equal(first, draw(NOW + 0.3)), type(r).__name__)
            self.assertFalse(np.array_equal(first, draw(NOW + 1)), type(r).__name__)
            r.close()

    def test_the_preview_keeps_no_picture_of_it(self):
        from kiasecut.ui import player
        for origin, kept in ((CLOCK, False), (ELAPSED, True)):
            w = mock.Mock(spec=[], cache_on=True, exporting=False, rough=False, playing=False, view=made(origin=origin)[0], clock_of=(None, False),
                          cache_gen=fx.generation, renderer=None)
            w._clock = lambda w=w: player.Worker._clock(w)
            self.assertEqual(player.Worker._cache_key(w, 320, 180, 0, None) is not None, kept)

    def test_an_exports_clock_goes_on_evenly(self):
        p, _e, _n = made()
        asked, got, real = [], [], textvars.clock_at
        with tempfile.TemporaryDirectory() as d, mock.patch.object(textvars, "clock_at", lambda s: (asked.append(s), real(s))[1]):
            done = renderexport.export(p, os.path.join(d, "a.mp4"), (320, 180), 10, 0, 24, {"crf": 20, "preset": "ultrafast"},
                                       spec={"format": "mp4_h264", "audio": False}, on_picture=lambda _i, img: got.append(pixels(img)))
            self.assertGreater(os.path.getsize(done["done"]), 0)
        self.assertEqual((done["errors"], len(got)), ([], 25))
        self.assertTrue(np.allclose(np.diff(asked), 0.1))
        turns = [i for i in range(1, 25) if not np.array_equal(got[i], got[i - 1])]
        self.assertEqual(turns, [i for i in range(1, 25) if int(asked[i]) != int(asked[i - 1])])
        self.assertIn(len(turns), (2, 3))


if __name__ == "__main__":
    unittest.main()
