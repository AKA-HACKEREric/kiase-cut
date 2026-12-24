"""展開 SVG (importers/svg.py): a clip showing an SVG file becomes a group of its shapes and looks as it did - its place, keyframes, mask and
effects still its own, what cannot be a shape a picture in its place."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from kiasecut import canvasgeo, edit, library, project, svgimage, svgout  # noqa: E402
from kiasecut.importers import svg  # noqa: E402
from test_svg_out import H, SEC, W, apart, drawn, ready, shape, words  # noqa: E402

APP = QApplication.instance() or QApplication([])
HEAD = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="120" viewBox="0 0 200 120">'
_im = QImage(8, 6, QImage.Format_RGB32)
_im.fill(QColor("#884422"))
PIC = svgout.png_uri(_im)


def tree(tracks):
    """What is in tracks, bottom first: a name, (a name, its content) of a group, "~name" of a picture."""
    return [(c["name"], tree(c["tracks"])) if project.is_group(c) else c["name"] if c.get("asset") else "~" + c["name"]
            for t in tracks for c in t["clips"]]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.p = project.new(W, H, 30)
        shape(self.p, w=W, h=H, color="#ddeedd")

    def put(self, body, head=HEAD, **tf):
        path = os.path.join(self.dir, "mark.svg")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(head + body + "</svg>")
        w, h = svgimage.size(path)
        c = library.place_item(self.p, {"kind": "image", "name": "mark.svg", "path": path, "width": w, "height": h}, None, 0)
        c["duration_us"] = SEC
        c["transform"].update(tf or {"scale": .8, "x": .1, "rotation": 8, "opacity": .9})
        project.link(self.p)
        return c


class ExpandSvg(Base):
    def same(self, body, mean=0.9, far=0.006, **kw):
        """Expand body's clip; it looks as it did. (the group, its tree, the kinds of what stays a picture, what was left)."""
        c = self.put(body, **kw)
        before = drawn(self.p)
        g, kept, left = svg.expand(self.p, self.p, c["id"], os.path.join(self.dir, "Media"))
        m, f = apart(before, drawn(self.p))
        self.assertLess(m, mean)
        self.assertLess(f, far)
        self.assertEqual((g["id"], g["type"], g["name"]), (c["id"], "group", "mark"))
        self.assertEqual(project.dumps(self.p), project.dumps(ready(self.p)))        # (it is stored and read as it is)
        ids = [k["id"] for k in project.walk_clips(self.p["tracks"])]
        self.assertEqual(len(ids), len(set(ids)))
        return g, tree(g["tracks"]), [why for _n, why in kept], left

    def test_a_group_in_it_turns_about_its_own_middle(self):
        """The groups of the file: about the middle of what is in each; the clip itself goes on turning about the picture's."""
        g, _tree, _kept, _left = self.same('<g id="a"><rect x="10" y="10" width="40" height="20"/><g id="b"><rect x="150" y="90" width="20" height="20"/><rect x="160" y="60" width="10" height="10"/>'
                                           '</g></g><rect x="90" y="5" width="10" height="10"/>')
        self.assertFalse(g["transform"].get("pivot_x") or g["transform"].get("pivot_y"))
        inside = [c for c in project.walk_clips(g["tracks"]) if project.is_group(c)]
        self.assertEqual(len(inside), 2)
        mids = {c["name"]: canvasgeo.layer_box(c, W, H, 0, 30.0) for c in inside}
        for b in mids.values():
            l, r, t, bot = b.extents()
            self.assertAlmostEqual(b.pivot_pt().x(), (l + r) / 2, delta=0.02)
            self.assertAlmostEqual(b.pivot_pt().y(), (t + bot) / 2, delta=0.02)
        self.assertGreater(abs(mids["a"].pivot_pt().x() - mids["b"].pivot_pt().x()), 20)

    def test_shapes_and_groups(self):
        g, got, kept, left = self.same(
            '<rect x="10" y="10" width="60" height="40" rx="8" fill="#e33"/><circle id="ring" cx="110" cy="30" r="20" fill="none" stroke="#06c" stroke-width="6"/>'
            '<g id="pair" transform="translate(20 60) rotate(10)" opacity=".5"><path d="M0 0h40v30H0z" fill="green"/>'
            '<path d="M20 10h40v30H20z" fill="gold" stroke="#000" stroke-width="3" stroke-linejoin="round"/></g>'
            '<g><g><polyline points="120,70 150,100 180,70" fill="none" stroke="purple" stroke-width="8"/></g></g>')
        self.assertEqual(got, ["路徑 1", "ring", ("pair", ["路徑 2", "路徑 3"]), "路徑 4"])
        self.assertEqual((kept, left), ([], []))
        inner = [k for k in project.walk_clips(g["tracks"])]
        pair = next(k for k in inner if k["name"] == "pair")
        self.assertEqual(pair["transform"]["opacity"], .5)
        both = next(k for k in inner if k["name"] == "路徑 3")["asset"]                # (a fill and an outline: one path)
        self.assertTrue(both["fill"] and both["stroke_on"])
        self.assertFalse(next(k for k in inner if k["name"] == "路徑 4")["asset"]["paths"][0]["closed"])

    def test_gradients_stay_gradients(self):
        g, *_ = self.same('<defs><linearGradient id="a" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="red"/><stop offset=".5" stop-color="#ff0" stop-opacity=".5"/>'
                          '<stop offset="1" stop-color="blue"/></linearGradient><radialGradient id="b" gradientUnits="userSpaceOnUse" cx="140" cy="40" r="35" '
                          'gradientTransform="translate(140 40) scale(1 .5) translate(-140 -40)"><stop offset="0" stop-color="#fff"/><stop offset="1" style="stop-color:#060"/></radialGradient>'
                          '<linearGradient id="c" xlink:href="#a" y2="0"/></defs><rect x="10" y="10" width="80" height="40" fill="url(#a)"/>'
                          '<rect x="100" y="10" width="80" height="60" fill="url(#b)"/><path d="M10 100C40 60 80 110 190 90" fill="none" stroke="url(#c)" stroke-width="10"/>')
        a = [t["clips"][0]["asset"] for t in g["tracks"]]
        self.assertEqual([(q["fill_type"], q["fill_gtype"]) for q in a[:2]] + [a[2]["stroke_type"]], [("gradient", "linear"), ("gradient", "radial"), "gradient"])
        self.assertEqual(len(a[0]["fill_stops"]), 3)

    def test_overlaps_ends_and_stretched_lines(self):
        self.same('<path d="M10 10h60v60h-60zM25 25h30v30h-30z" fill="teal"/><path fill-rule="evenodd" d="M80 10h60v60h-60zM95 25h30v30h-30z" fill="teal"/>'
                  '<line x1="20" y1="100" x2="90" y2="100" stroke="#000" stroke-width="12" stroke-linecap="round"/>'
                  '<g transform="scale(2 .7)"><circle cx="80" cy="120" r="20" fill="#fc0" stroke="#000" stroke-width="6"/></g>')

    def test_round_and_square_ends_stay_lines(self):
        g, *_ = self.same('<g fill="none" stroke="#d02060" stroke-width="12" stroke-linecap="round"><path d="M20 20L60 90L100 20"/>'
                          '<path d="M120 30H180" stroke-linecap="square"/><path d="M150 80h.01"/></g><path d="M5 5h0" stroke="red"/>')
        a = [k["asset"] for k in project.walk_clips(g["tracks"]) if k.get("asset")]
        self.assertEqual([(q["stroke_on"], q["fill"], q["stroke_line_cap"]) for q in a],
                         [(True, False, "round"), (True, False, "square"), (True, False, "round")])

    def test_a_curve_of_two_points_closes(self):
        self.same('<path d="M50 20C120 20 120 100 50 100C-10 100 -10 20 50 20Z" transform="translate(40 0)" fill="#fc0" stroke="#000" stroke-width="5"/>')

    def test_what_is_no_shape_is_a_picture_between_them(self):
        _g, got, kept, _ = self.same(f'<rect width="90" height="60" fill="#9cf"/><image id="photo" x="20" y="20" width="60" height="60" xlink:href="{PIC}"/>'
                                     f'<rect x="50" y="40" width="60" height="40" fill="#c33"/><g opacity=".5"><g transform="translate(120 10)"><image width="50" height="40" '
                                     f'xlink:href="{PIC}"/><rect y="30" width="30" height="40"/></g></g>')
        self.assertEqual(got, ["路徑 1", "~photo", "路徑 2", ("群組", ["~圖片", "路徑 3"])])
        self.assertEqual(kept, ["圖片", "圖片"])
        self.assertEqual(len([f for f in os.listdir(os.path.join(self.dir, "Media")) if f.endswith(".svg")]), 2)

    def test_style_sheets_use_and_numbers_run_together(self):
        self.same('<style>.a{fill:#0a0;stroke:#000;stroke-width:4} g .b{fill:orange} #z{opacity:.4}</style><rect class="a" x="10" y="10" width="50" height="50"/>'
                  '<g><circle class="b" cx="100" cy="40" r="25"/></g><rect id="z" x="130" y="20" width="50" height="60"/><defs><path id="u" d="M0 0h20v20z"/></defs>'
                  '<use xlink:href="#u" x="10" y="80" fill="red"/><g transform="translate(60-10)"><use xlink:href="#u" y="90"/></g>')

    def test_cut_shapes_get_a_mask(self):
        mask = '<defs><mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="200" height="120"><circle cx="50" cy="50" r="30" fill="#fff"/></mask></defs>'
        g, got, kept, _ = self.same(mask + '<g mask="url(#m)"><rect width="100" height="100" fill="#38f"/><rect y="50" width="100" height="50" fill="#f83"/></g><rect x="150" width="9" height="9"/>')
        self.assertEqual(g["tracks"][0]["clips"][0]["mask"]["kind"], "path")
        self.assertEqual(kept, [])

    def test_clip_paths(self):
        """(Qt does not draw them: read alone.) One round everything is no mask at all, another one is."""
        box = svgimage.QRectF(0, 0, 200, 120)
        frame = '<defs><clipPath id="c"><rect width="200" height="120"/></clipPath><clipPath id="d"><circle cx="50" cy="50" r="20"/></clipPath></defs>'
        got = svg.Reader(HEAD + frame + '<g clip-path="url(#c)"><rect width="50" height="50"/><rect x="60" width="50" height="50" clip-path="url(#d)"/></g></svg>', box).items()
        self.assertEqual([i.kind for i in got], ["shape", "group"])
        self.assertEqual(got[1].cut.boundingRect().toRect().getRect(), (30, 30, 40, 40))

    def test_what_is_past_the_frame_stays_cut_off(self):
        g, *_ = self.same('<circle cx="0" cy="60" r="50" fill="#f60"/><rect x="180" y="100" width="60" height="60" fill="#06f"/>')
        self.assertEqual(g["mask"]["kind"], "rectangle")

    def test_the_clip_keeps_its_own(self):
        c = self.put('<rect x="20" y="20" width="160" height="80" fill="#c33"/>')
        c["transform"]["x"] = {"keys": [[0, -.5, 0, 0, 0, 0], [SEC, .5, 0, 0, 0, 0]]}
        c["mask"] = dict(kind="circle", invert=False, cx=.2, cy=.1, w=.6, h=.9, rotation=0, feather=.2)
        c["start_us"] = 0
        before = drawn(self.p)
        g, _kept, left = svg.expand(self.p, self.p, c["id"], self.dir)
        self.assertLess(apart(before, drawn(self.p))[0], .5)
        self.assertEqual((left, len(g["transform"]["x"]["keys"]), g["duration_us"]), ([], 2, SEC))

    def test_our_own_export_comes_back(self):
        q = project.new(W, H, 30)
        shape(q, x=-.5, y=.4, radius=20, stroke_on=True, stroke=8)                       # (an outline inside its edge)
        shape(q, "shape.star", x=.5, y=.3, w=150, h=150, stroke_on=True, stroke=6, stroke_align="outside")
        words(q, "Hi", y=-.5, size=14)
        text = svgout.svg_text(ready(q))[0]
        g, got, kept, _ = self.same(text.partition(">")[2].rpartition("</svg>")[0], head=text.partition(">")[0] + ">", scale=1.0)
        self.assertEqual((got, kept), (["矩形", "星形", "Hi"], []))
        a = [t["clips"][0]["asset"] for t in g["tracks"]]
        self.assertEqual([(q_["stroke_align"], q_["stroke"]) for q_ in a[:2]], [("inside", 8.0), ("outside", 6.0)])

    def test_refused(self):
        c = self.put("<defs/>")
        for cid, why in ((c["id"], "沒有東西"), (self.p["tracks"][0]["clips"][0]["id"], "不是 SVG")):
            was = project.dumps(self.p)
            with self.assertRaisesRegex(edit.EditError, why):
                svg.expand(self.p, self.p, cid, self.dir)
            self.assertEqual(project.dumps(self.p), was)


class WindowTests(Base):
    """The menus of the window, in a timeline and in a still clip."""

    def test_from_the_menu_and_back(self):
        from kiasecut.ui import timeline
        from kiasecut.ui.main_window import MainWindow
        c = self.put('<rect width="50" height="50"/><circle cx="100" cy="50" r="30" fill="red"/>', scale=1.0)
        cid = c["id"]
        win = MainWindow()
        win.relink = lambda pr: True
        self.addCleanup(lambda: (setattr(win, "dirty", False), win.close()))
        win.set_project(self.p)
        win.asset_media_dir = lambda: os.path.join(self.dir, "Media")
        seen = []

        class Asked(QMenu):
            def exec(self, *_a):
                seen.extend(a.text() for a in self.actions())
        tl = win.timeline
        row = next(i for i, t in enumerate(tl.rows) if any(k["id"] == cid for k in t["clips"]))
        with mock.patch.object(timeline, "Menu", Asked):
            tl._menu(QPoint(int(tl._x(0.5)), int(tl.tops[row] + 8)), QPoint(5, 5))
        self.assertIn("展開 SVG", seen)
        win.on_clip_action("expand_svg", cid)
        g = edit.find(win.container(), cid)[1]
        self.assertEqual((g["type"], len(g["tracks"]), win.timeline.selected_ids), ("group", 2, {cid}))
        win.do_undo()
        self.assertEqual(edit.find(win.container(), cid)[1]["type"], "image")
        win.timeline.select(edit.find(win.container(), cid)[1])                        # (in a still clip: the layers' own command)
        k = win.apply_root("k", lambda root: edit.make_compound(root, win.container(root), [cid], 0, True), select=lambda x: x["id"])
        win.enter_compound(k["id"])
        win.timeline.select(edit.find(win.container(), cid)[1])
        win.layer_action("expand_svg")
        self.assertEqual(edit.find(win.container(), cid)[1]["type"], "group")


if __name__ == "__main__":
    unittest.main()
