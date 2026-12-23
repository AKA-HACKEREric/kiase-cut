"""The 時間 nodes (nodegraph/timenodes.py): timecodes, seconds, frames and dates turned into each other and reckoned with."""
import datetime
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import edit, fx, glrender, gpu, nodegraph as ng, nodemenu, project, render, stillspans, textvars, wikidata, wikidata_en  # noqa: E402
from kiasecut.nodegraph import kinds as K, timenodes as T, validate, valuenodes, values  # noqa: E402
from kiasecut.ui import habits, timeline  # noqa: E402

APP = QApplication.instance() or QApplication([])
N = "builtin:nodes/"
NOW = datetime.datetime(2026, 12, 27, 21, 5, 7, 500000).timestamp()
D = "2026-12-23 21:30:05"


class Nodes(unittest.TestCase):
    def setUp(self):
        self.g = ng.new_graph(path=True)
        self.e = {"id": "e1", "graph": self.g, "params": {}, "sources": {}}

    def node(self, name, **settings):
        nid = ng.add_node(self.g, {"type": ng.FILTER, "ref": N + name})
        self.e["params"].update({k: v for k, v in ng.default_params(self.g).items() if k not in self.e["params"]})
        d = fx.get(N + name)
        for k, v in settings.items():
            self.assertIn(k, [p.name for p in d.params])
            if isinstance(v, tuple):
                ng.connect(self.g, v[0], nid, "param:" + k, v[1])
            else:
                self.e["params"][ng.param_key(nid, k)] = v
        return nid

    def outs(self, nid, t=0, fps=30.0):
        """{output: value} of a node, each of the kind its socket says."""
        d = fx.get(self.g["nodes"][nid]["ref"])
        v = values.Values(None, self.e, ng.flatten(self.g), t, (1920, 1080), fps)
        self.assertEqual(validate.errors(self.g), [])
        names = [o for o, _l in d.outputs] or [""]
        got = {o: v.out(nid, o) for o in names}
        self.assertEqual({o: k for o, (k, _x) in got.items()}, {o: d.socket_types[("out", o)] for o in names})
        self.assertEqual(v.problems, [])
        return {o: x for o, (_k, x) in got.items()}

    def got(self, name, fps=30.0, **settings):
        return self.outs(self.node(name, **settings), fps=fps)


class TimecodeTests(Nodes):
    def test_drop_frame_as_the_standard_has_it(self):
        for n, want in ((0, "00:00:00;00"), (1799, "00:00:59;29"), (1800, "00:01:00;02"), (17981, "00:09:59;29"), (17982, "00:10:00;00"), (107892, "01:00:00;00")):
            self.assertEqual(T.tc_text(n, 29.97, True), want)
        self.assertEqual((T.tc_text(3599, 59.94, True), T.tc_text(3600, 59.94, True)), ("00:00:59;59", "00:01:00;04"))
        self.assertEqual((T.tc_text(1800, 30, True), T.tc_text(1440, 23.976, True)), ("00:01:00:00", "00:01:00:00"))      # (no such timecode there)
        for fps in (23.976, 25, 29.97, 59.94, 120):
            for n in range(0, 300000, 997):
                self.assertEqual(T.frames_of(*T.tc_parts(n, fps, True), fps, True), n)
                back = T.read_time(T.tc_text(n, fps, True), fps)
                self.assertEqual(round(back * fps), n)

    def test_reading(self):
        for words, want in (("01:02:03:15", 3723.5), ("1:23.45", 83.45), ("12.5", 12.5), ("90f", 3.0), ("90 格", 3.0), (".5", 0.5), ("-00:00:01:15", -1.5), ("1：02：03", 3723.0)):
            got = self.got("tc_read", code=words)
            self.assertAlmostEqual(got["seconds"], want)
            self.assertEqual((got["frame"], got["good"]), (round(want * 30), True), words)
        for words in ("", "abc", "1:2:3:4.5", "1:2:3:4:5", "1.2.3"):
            self.assertEqual(self.got("tc_read", code=words), {"seconds": 0.0, "frame": 0, "good": False})

    @mock.patch.dict(habits.state, {"time_format": "hmsf"})
    def test_writing_is_what_the_timeline_shows(self):
        for fps in (23.976, 24.0, 29.97, 30.0, 59.94):
            for s in (0.0, 1.0, 59.96, 100.0, 3600.0):
                self.assertEqual(self.got("tc_write", fps, seconds=s)[""], timeline.timecode(int(s * 1e6), fps))
                self.assertEqual(valuenodes._time(s, valuenodes.TIME_STYLES[2], fps), self.got("tc_write", fps, seconds=s)[""])
        self.assertEqual(self.got("tc_write", seconds=3600.0, rate=29.97, drop=True), {"": "01:00:00;00", "frame": 107892})
        self.assertEqual(self.got("tc_write", seconds=1.0, rate=120.0)[""], "00:00:01:000")

    def test_apart_and_together(self):
        self.assertEqual(self.got("tc_split", code="-01:02:03:15"), {"h": 1, "m": 2, "s": 3, "f": 15, "ms": 500, "frame": -111705, "neg": True})
        self.assertEqual(self.got("tc_join", hours=1, minutes=2, secs=75, frames=31), {"": "01:03:16:01", "seconds": 3796 + 1 / 30, "frame": 113881})
        self.assertEqual(self.got("tc_join", minutes=1, frames=2, rate=29.97, drop=True)["frame"], 1800)
        self.assertEqual(self.got("tc_join", secs=60, frames=2, rate=29.97, drop=True)[""], "00:01:00;02")

    def test_reckoning(self):
        for op, want in (("相加", "00:00:03:10"), ("相減", "-00:00:00:20"), ("相差", "00:00:00:20"), ("較早的", "00:00:01:10"), ("較晚的", "00:00:02:00")):
            self.assertEqual(self.got("tc_math", op=op, a="00:00:01:10", b="2")[""], want)
        self.assertEqual(self.got("tc_rate", code="00:00:10:12", rate=24.0, rate2=30.0), {"": "00:00:10:15", "seconds": 10.5, "frame": 315})
        kept = self.got("tc_rate", code="00:00:10:12", rate=24.0, rate2=25.0, keep="格數不變")
        self.assertEqual((kept[""], kept["frame"]), ("00:00:10:02", 252))

    def test_units(self):
        for amount, a, b, want in ((1.5, "分", "秒", 90), (2, "秒", "影格", 60), (1, "天", "時", 24), (4, "拍", "秒", 2), (250, "毫秒", "秒", 0.25), (45, "影格", "秒", 1.5)):
            self.assertAlmostEqual(self.got("time_convert", amount=amount, unit=a, unit2=b)[""], want)

    def test_a_number_linked_in_is_seconds_with_all_its_decimals(self):
        x = self.node("value", value=1 / 3)
        self.assertEqual(self.outs(self.node("tc_read", code=(x, "")))["seconds"], 1 / 3)
        w = self.node("tc_write", seconds=61.5)
        self.assertEqual(self.outs(self.node("tc_math", a=(w, ""), b=(x, "")))[""], "00:01:01:25")

    def test_a_range(self):
        inside = lambda t, a, b: tuple(self.got("time_range", moment=t, start=a, stop=b).values())
        self.assertEqual([inside(t, "1", "00:00:03:00") for t in ("0.5", "1", "2", "3")], [(False, 0.0), (True, 0.0), (True, 0.5), (False, 1.0)])
        self.assertEqual([inside(t, "22:00:00", "06:00:00") for t in ("23:00:00", "02:00:00", "12:00:00", "06:00:00")],
                         [(True, 0.125), (True, 0.5), (False, 1.0), (False, 1.0)])
        self.assertEqual(inside("5", "5", "5"), (False, 1.0))


class DateTests(Nodes):
    def test_the_clock_and_its_zones(self):
        with textvars.clock_at(NOW):
            here = self.got("time_now")
            self.assertEqual((here[""], here["today"], here["unix"]), ("2026-12-27 21:05:07", 21 * 3600 + 5 * 60 + 7.5, NOW))
            utc = datetime.datetime.fromtimestamp(NOW, datetime.timezone.utc)
            for ahead in (-5.0, 0.0, 5.5, 9.0):
                want = (utc + datetime.timedelta(hours=ahead)).strftime("%Y-%m-%d %H:%M:%S")
                self.assertEqual(self.got("time_now", zone="自己設定", ahead=ahead)[""], want)
            apart = self.node("time_split", origin="停在「開始」", start=(self.node("time_now", add=60.0), ""))
            self.assertEqual([self.outs(apart, t=9_000_000)[k] for k in ("hour", "minute", "second", "weekday")], [21, 6, 7, 7])
        self.assertEqual([fx.shown(fx.get(N + "time_now"), "ahead", {"zone": z}) for z in T.ZONES], [False, True])

    def test_together_and_moved_on(self):
        self.assertEqual(self.got("date_join", years=2026, months=13, days=32, hours=25)[""], "2027-02-02 01:00:00")
        self.assertEqual(self.got("date_join", years=1, months=-5)[""], "")
        for more, want in (({"months": 1}, "2026-02-28 00:00:00"), ({"years": -1, "days": 1.5}, "2025-02-01 12:00:00"), ({"secs": -1.0}, "2026-01-30 23:59:59"), ({"years": 99999}, "")):
            self.assertEqual(self.got("date_add", date="2026-01-31", **more)[""], want)
        self.assertEqual(self.got("date_add", date="2024-02-29", years=1)[""], "2025-02-28 00:00:00")
        self.assertEqual(self.got("date_add", date="?")[""], "")

    def test_how_far_apart(self):
        self.assertEqual(self.got("date_diff", date=D, date2="2027-01-01"), {"total": 700195.0, "d": 8, "h": 2, "m": 29, "s": 55, "past": False})
        self.assertEqual(self.got("date_diff", date="2027-01-01", date2=D), {"total": -700195.0, "d": 8, "h": 2, "m": 29, "s": 55, "past": True})
        self.assertEqual(self.got("date_diff", date="?", date2=D)["total"], 0.0)

    def test_written_and_told_about(self):
        self.assertEqual(self.got("date_format", date=D, shape="M月d日 星期W tt h:mm")[""], "12月23日 星期三 下午 9:30")
        self.assertEqual(self.got("date_format", date="?")[""], "")
        self.assertEqual(self.got("date_format", date="1850-03-01", shape="yyyy ddd")[""], "1850 Fri")
        info = self.got("date_info", date="2024-12-31 00:01:00")
        self.assertEqual({k: info[k] for k in ("yday", "week", "days", "leap", "today")}, {"yday": 366, "week": 1, "days": 31, "leap": True, "today": 60.0})
        self.assertEqual(self.got("date_unix", seconds=info["unix"])[""], "2024-12-31 00:01:00")
        self.assertEqual((self.got("date_unix", seconds=1e10 * 0.999)[""][:1], self.got("date_info", date="?")["yday"]), ("2", 0))


class InTheAppTests(unittest.TestCase):
    def test_menus_help_and_library(self):
        self.assertEqual(len(T.REFS), 16)
        for ref in T.REFS:
            self.assertIn(ref, nodemenu.placed(nodemenu.ROOT + nodemenu.AFTER), ref)
            self.assertIn(ref, nodemenu.placed(nodemenu.PATH_ROOT), ref)
            self.assertNotIn(ref, fx.builtin_refs())
            self.assertIsNone(fx.check(ref))
            self.assertIn(ref[len(fx.BUILTIN):], nodemenu.ALIASES)
        for text in (wikidata, wikidata_en):
            with open(text.__file__, encoding="utf-8") as f:
                said = f.read()
            self.assertEqual([r for r in T.REFS if f'"{r[len(fx.BUILTIN):]}": (' not in said], [])

    def chain(self, first, out, *rest, **settings):
        """A project whose clip shows the last of a chain of nodes as words."""
        p = project.new(320, 180, 10)
        c = edit.add_time(p, 0, "elapsed")
        c["text"].update(content="x", vars=[])
        c["duration_us"] = 3_000_000
        e = edit.add_effect(p, c["id"], fx.GRAPH)
        add = lambda n: edit.add_graph_node(p, c["id"], e["id"], n)
        at = add({"type": "filter", "ref": N + first})
        for k, v in settings.items():
            e["params"][ng.param_key(at, k)] = v
        for name, sock, gives in rest:
            nid = add({"type": "filter", "ref": N + name})
            edit.connect_graph(p, c["id"], e["id"], at, nid, sock, out)
            at, out = nid, gives
        text = add({"type": "source", "kind": "text"})
        edit.connect_graph(p, c["id"], e["id"], at, text, "content", out)
        edit.connect_graph(p, c["id"], e["id"], text, "output", "src")
        return p

    def test_what_moves_and_what_shows_the_clock(self):
        p = self.chain("time_now", "", ("date_format", "param:date", ""))
        self.assertEqual((stillspans.shows_clock(p), stillspans.frame_spans(p, 30)), (True, []))
        p = self.chain("date_join", "", ("date_format", "param:date", ""))
        self.assertEqual((stillspans.shows_clock(p), stillspans.frame_spans(p, 30)), (False, [(0, 30)]))

    def test_drawn_by_both_renderers(self):
        p = self.chain("time_now", "today", ("tc_write", "param:seconds", ""))
        for r in [render.Renderer()] + ([glrender.make()] if gpu.enabled else []):
            def draw(at):
                with textvars.clock_at(at):
                    img = r.render(p, 3, 320, 180, alpha=True)
                img = img.convertToFormat(img.Format.Format_RGBA8888)
                return np.frombuffer(img.constBits(), np.uint8).copy()
            first = draw(NOW)
            self.assertEqual(list(r.errors), [])
            self.assertTrue(first.any())
            self.assertFalse(np.array_equal(first, draw(NOW + 0.1)), type(r).__name__)      # (another frame of the timecode)
            self.assertTrue(np.array_equal(first, draw(NOW)), type(r).__name__)
            r.close()


if __name__ == "__main__":
    unittest.main()
