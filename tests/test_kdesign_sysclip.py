"""KiaseDesign 複製 / 貼上 (design/kdesign-copy-paste-plan.md, 第二段): what Ctrl+C puts on the system clipboard (its own
format, a PNG @1x, an SVG), the last copy winning, what Ctrl+V makes of another program's picture, SVG, words and files,
and 複製為 CSS / SVG."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tests  # noqa: E402,F401  (its home comes first: the folders set below are this file's own)
CACHE = tempfile.mkdtemp(prefix="kdesign-sysclip-cache-", dir=os.environ.get("TMPDIR") or None)
os.environ["XDG_CACHE_HOME"] = CACHE               # (KiaseDesign's cache - where pasted pictures are kept: never the user's)

from PySide6.QtCore import QByteArray, QMimeData, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, project  # noqa: E402
from kiasedesign import clipboard, document, kdesign, pastein, shots, sysclip  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60" viewBox="0 0 100 60"><title>Logo</title>'
       '<rect x="10" y="10" width="30" height="20" fill="#ff0000"/>'
       '<g transform="translate(5 0)"><circle cx="65" cy="30" r="15" fill="none" stroke="#0000ff" stroke-width="4"/></g>'
       '<path d="M 10 40 L 40 40 L 25 55 Z" fill="#00aa00"/></svg>')
HARD = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60" viewBox="0 0 100 60">'
        '<defs><linearGradient id="g"><stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/></linearGradient></defs>'
        '<rect x="0" y="0" width="50" height="60" fill="url(#g)"/><rect x="60" y="10" width="30" height="20" fill="#00aa00"/>'
        '<text x="60" y="50" font-size="10">Hi</text></svg>')


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if c.get("name") == name)


def box(level, cid):
    return tuple(round(v, 2) for v in document.extents(document.boxes(level, 0, only={cid})))


def drawn(svg_text, w, h):
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    r = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
    assert r.isValid()
    r.render(p, QRectF(0, 0, w, h))
    p.end()
    return img


def differ(a, b, step=3):
    """The mean difference (0 - 255) of two pictures of one size, over every step-th pixel, alpha counted."""
    assert a.size() == b.size(), (a.size(), b.size())
    a, b = a.convertToFormat(QImage.Format_ARGB32_Premultiplied), b.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    total = n = 0
    for y in range(0, a.height(), step):
        for x in range(0, a.width(), step):
            p, q = a.pixelColor(x, y), b.pixelColor(x, y)
            total += abs(p.red() - q.red()) + abs(p.green() - q.green()) + abs(p.blue() - q.blue()) + abs(p.alpha() - q.alpha())
            n += 4
    return total / max(1, n)


def tearDownModule():
    shutil.rmtree(CACHE, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="kdesign-sysclip-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.addCleanup(QGuiApplication.clipboard().clear)          # (PySide crashes at exit while it holds a QMimeData made here)

    def demo(self):
        w = DesignWindow(*document.demo())
        w.warn = lambda text, detail="": None
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater(), shots.settle()))
        return w, w.session

    def pick(self, s, *names):
        ids = [named(s.level(), n)["id"] for n in names]
        s.select(set(ids), ids[0])
        return ids

    def offer(self, **kinds):
        """Another program copied this: text / svg / image / urls / data (mime, bytes)."""
        md = QMimeData()
        if "text" in kinds:
            md.setText(kinds["text"])
        if "svg" in kinds:
            md.setData("image/svg+xml", QByteArray(kinds["svg"].encode("utf-8")))
        if "image" in kinds:
            md.setImageData(kinds["image"])
        if "urls" in kinds:
            md.setUrls([QUrl.fromLocalFile(p) for p in kinds["urls"]])
        if "data" in kinds:
            md.setData(kinds["data"][0], QByteArray(kinds["data"][1]))
        QGuiApplication.clipboard().setMimeData(md)


class CopyTests(Base):
    def test_layers_as_its_own_format_a_png_and_an_svg(self):
        w, s = self.demo()
        ids = self.pick(s, "Rectangle", "Ellipse")
        ext = document.extents(document.boxes(s.level(), 0, only=set(ids)))
        w.copy_layers()
        md = QGuiApplication.clipboard().mimeData()
        self.assertEqual(set(md.formats()), {sysclip.MIME, "image/png", "image/svg+xml", sysclip.QT_IMAGE})
        self.assertEqual(md._made, {})                                 # (nothing drawn by the copy itself)
        got = sysclip.from_json(md.data(sysclip.MIME))
        self.assertEqual((got["kind"], got["source"], len(got["clips"]["items"])), ("layers", "KiaseDesign", 2))
        png = QImage.fromData(md.data("image/png"), "PNG")
        self.assertEqual((png.width(), png.height()), (round(ext[2] - ext[0]), round(ext[3] - ext[1])))      # (@1x)
        self.assertEqual(png.pixelColor(20, 20).name(), "#3d7bd9")     # (the rectangle)
        self.assertEqual(png.pixelColor(png.width() - 2, png.height() - 2).alpha(), 0)       # (nothing behind them)
        text = bytes(md.data("image/svg+xml")).decode("utf-8")
        self.assertLess(differ(drawn(text, png.width(), png.height()), png), 2.0)             # (the SVG looks as the picture)
        self.assertNotIn("<image", text)                               # (shapes stay vectors)

    def test_an_artboard_whole_on_its_fill(self):
        w, s = self.demo()
        s.root["compounds"][s.kid]["design_fill"] = "#102030"
        named(s.level(), "Background")["transform"]["opacity"] = 0.0
        s.select_artboard()
        w.copy_layers()
        md = QGuiApplication.clipboard().mimeData()
        self.assertEqual(sysclip.get()["kind"], "artboards")
        png = QImage.fromData(md.data("image/png"), "PNG")
        self.assertEqual((png.width(), png.height()), (1280, 840))
        self.assertEqual(png.pixelColor(3, 3).name(), "#102030")
        self.assertEqual(png.pixelColor(3, 3).alpha(), 255)
        text = bytes(md.data("image/svg+xml")).decode("utf-8")
        self.assertLess(differ(drawn(text, 1280, 840), png, 7), 3.0)

    def test_what_another_program_of_ours_copied_is_pasted_from_its_bytes(self):
        w, s = self.demo()
        self.pick(s, "Rectangle")
        kid = w.create_component()
        (inst,) = s.selected_ids
        gid = named(s.level(), "Group")["id"]
        s.select({inst, gid}, inst)
        look = [box(s.level(), i) for i in (inst, gid)]
        w.copy_layers()
        data = bytes(QGuiApplication.clipboard().mimeData().data(sysclip.MIME))
        self.offer(data=(sysclip.MIME, data))                          # (as it comes from another process: the bytes alone)
        self.assertNotIsInstance(QGuiApplication.clipboard().mimeData(), sysclip.Data)
        doc = w.new_document()
        s2 = doc.session
        made = w.paste_layers()
        self.assertEqual(sorted(box(s2.level(), c["id"]) for c in made), sorted(look))
        self.assertEqual(len(document.components(s2.root)), 1)
        self.assertEqual(sorted(c["name"] for c in edit.layers(named(s2.level(), "Group"))), ["Badge", "Star"])
        self.assertTrue(kid)

    def test_the_last_copy_wins(self):
        w, s = self.demo()
        self.pick(s, "Rectangle")
        w.copy_layers()
        self.assertEqual(w.clipboard["kind"], "layers")
        self.offer(text="hello\nworld")                                # (then words copied somewhere else)
        self.assertIsNone(w.clipboard)
        (c,) = w.paste_layers()
        self.assertEqual(c["text"]["content"], "hello\nworld")
        self.offer()
        self.assertIsNone(w.paste_layers())                            # (nothing: nothing pasted)

    def test_a_style_goes_through_it_too(self):
        w, s = self.demo()
        (rid,) = self.pick(s, "Rectangle")
        w.copy_style()
        self.assertEqual(QGuiApplication.clipboard().mimeData().formats(), [sysclip.MIME])
        data = bytes(QGuiApplication.clipboard().mimeData().data(sysclip.MIME))
        w.style_clipboard = None
        self.offer(data=(sysclip.MIME, data))
        self.assertIsNone(w.paste_layers())                            # (a style is no layer)
        self.pick(s, "Ellipse")
        w.paste_style()
        self.assertEqual(named(s.level(), "Ellipse")["asset"]["color"], named(s.level(), "Rectangle")["asset"]["color"])


class KeptTests(Base):
    def test_programs_reading_only_the_system_s_picture_get_it(self):
        w, s = self.demo()
        self.pick(s, "Rectangle")
        w.copy_layers()
        md = QGuiApplication.clipboard().mimeData()
        self.assertTrue(md.hasImage())                                 # (Windows: the system's bitmap is made of it)
        img = md.imageData()
        png = QImage.fromData(md.data("image/png"), "PNG")
        self.assertEqual((img.width(), img.height()), (png.width(), png.height()))

    def test_the_picture_is_never_huge(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        w.copy_layers()
        old, sysclip.PICTURE_MAX = sysclip.PICTURE_MAX, 64
        try:
            png = QImage.fromData(QGuiApplication.clipboard().mimeData().data("image/png"), "PNG")
        finally:
            sysclip.PICTURE_MAX = old
        self.assertEqual(max(png.width(), png.height()), 64)

    def test_what_was_copied_stays_when_the_window_goes(self):
        w, s = self.demo()
        self.pick(s, "Rectangle")
        w.copy_layers()
        md = QGuiApplication.clipboard().mimeData()
        md.data("image/png")                                           # (a clipboard manager asked for the picture)
        w.shutdown()
        md = QGuiApplication.clipboard().mimeData()
        self.assertIsNotNone(sysclip.get(md))                          # (still there: KiaseCut, another KiaseDesign paste it)
        self.assertEqual(set(md.formats()), {sysclip.MIME, "image/png", sysclip.QT_IMAGE})    # (only what was drawn)
        self.assertTrue(len(md.data("image/png")))
        self.assertEqual(len(md.data("image/svg+xml")), 0)            # (nothing drawn any more)

    def test_kiasecut_s_clips_come_in_layer_order(self):
        clip = lambda n, t: {"id": n, "type": "text", "name": n, "start_us": t, "duration_us": 1, "text": {"content": n}}  # noqa: E731
        p = {"anchor_us": 0, "items": [{"track": "low", "kind": "video", "clip": clip("下", 0)},
                                        {"track": "high", "kind": "video", "clip": clip("上", 2_000_000)}],
             "compounds": {}, "live": {}}
        got = sysclip.from_json(sysclip.from_kiasecut(p, (640, 360), tracks=["low", "high"]))
        self.assertEqual([it["clip"]["name"] for it in got["clips"]["items"]], ["上", "下"])     # (the top track's first)
        self.assertEqual([it["clip"]["name"] for it in p["items"]], ["下", "上"])               # (KiaseCut's own: as it was)

    def test_only_what_was_copied_goes_out(self):
        clip = lambda n, t: {"id": n, "type": "text", "name": n, "start_us": t, "duration_us": 1, "text": {"content": n}}  # noqa: E731
        p = project.new(640, 360, 30.0)
        p["tracks"] = [{"id": "t0", "kind": "video", "name": "v", "clips": [clip("copied", 0), clip("left", 5)]}]
        project.link(p)
        held = edit.copy_clips(p, ["copied"])
        self.assertIs(held["from"][0], p)                                       # (KiaseCut's own paste asks which project it was)
        data = sysclip.from_kiasecut(held, (640, 360))
        self.assertIn(b"copied", data)
        self.assertNotIn(b"left", data)
        self.assertEqual(sorted(sysclip.from_json(data)["clips"]), ["anchor_us", "compounds", "items", "live"])

    def test_sounds_and_videos_inside_kiasecut_s_groups_are_left_out(self):
        clip = lambda n, kind: {"id": n, "type": kind, "name": n, "start_us": 0, "duration_us": 1}  # noqa: E731
        p = {"kind": "layers", "source": sysclip.KIASECUT, "clips": {
            "items": [{"track": "t", "kind": "video", "clip": dict(clip("g", "group"), compound_id="k1")}],
            "compounds": {"k1": {"tracks": [{"id": "a", "kind": "video", "clips": [clip("v", "video"), clip("x", "text")]},
                                            {"id": "b", "kind": "audio", "clips": [clip("s", "audio")]}]}}}}
        got, left = sysclip.for_design(p)
        self.assertEqual(left, 2)
        self.assertEqual([c["id"] for t in got["clips"]["compounds"]["k1"]["tracks"] for c in t["clips"]], ["x"])
        self.assertEqual(len(p["clips"]["compounds"]["k1"]["tracks"][0]["clips"]), 2)        # (what was given: untouched)


class PasteInTests(Base):
    def test_an_svg_painted_by_css_or_dashed_stays_as_it_looks(self):
        w, s = self.demo()
        css = ('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><style>.a{fill:#ff0000}</style>'
               '<rect class="a" width="20" height="20"/><rect x="20" width="20" height="20" fill="#00ff00"/></svg>')
        self.offer(svg=css)
        (c,) = w.paste_layers()
        self.assertEqual(c["type"], "image")                           # (one picture: CSS may paint any part of it)
        dashed = ('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="20" height="20" fill="#00f"/>'
                  '<line x1="20" y1="10" x2="40" y2="10" stroke="#000" stroke-dasharray="2 2"/></svg>')
        shapes, rest, _t = pastein.split_svg(dashed)
        self.assertEqual([el.tag.rpartition("}")[2] for el in rest.iter()][1:], ["line"])    # (the dashed line: a picture)

    def test_a_file_that_cannot_be_pasted_leaves_the_others(self):
        w, s = self.demo()
        good = os.path.join(self.dir, "good.png")
        img = QImage(20, 10, QImage.Format_ARGB32)
        img.fill(QColor("#ff0000"))
        img.save(good)
        bad = os.path.join(self.dir, "bad.png")
        with open(bad, "wb") as fh:
            fh.write(b"not a picture")
        said = []
        w.toast = said.append
        self.offer(urls=[bad, good])
        made = w.paste_layers()
        self.assertEqual([c["type"] for c in made], ["image"])
        self.assertEqual(said, ["略過 1 個不能貼上的檔案"])


    def test_a_picture(self):
        w, s = self.demo()
        img = QImage(40, 30, QImage.Format_ARGB32)
        img.fill(QColor("#ff0000"))
        self.offer(image=img)
        n = len(s.history.undo_stack)
        (c,) = w.paste_layers()
        self.assertEqual(len(s.history.undo_stack), n + 1)
        self.assertEqual(c["type"], "image")
        l, t, r, b = box(s.level(), c["id"])
        self.assertEqual((r - l, b - t), (40, 30))                     # (its own size)
        path = c["media"]["path"] if c.get("media") else c["path"]
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(os.path.abspath(path).startswith(os.path.abspath(kdesign.assets_dir())))
        self.assertEqual(edit.layers(s.level())[0]["id"], c["id"])
        out = os.path.join(self.dir, "a.kdesign")
        kdesign.write(out, s.root)                                     # (a save takes the picture into the file)
        root2, _kept = kdesign.read(out)[:2]
        self.assertTrue(any(k.get("type") == "image" and not k.get("asset") for comp in root2["compounds"].values()
                            for k in project.walk_clips(comp["tracks"])))

    def test_an_svg_as_shapes(self):
        w, s = self.demo()
        self.offer(svg=SVG, text=SVG)
        (g,) = w.paste_layers()
        self.assertTrue(project.is_group(g))
        self.assertEqual(g["name"], "Logo")
        kids = edit.layers(g)
        self.assertEqual(len(kids), 3)
        self.assertTrue(all((k.get("asset") or {}).get("family") == "path" for k in kids))      # (paths: they can be edited)
        ring = next(k for k in kids if not k["asset"]["fill"])
        self.assertTrue(ring["asset"]["stroke_on"])
        self.assertEqual(ring["asset"]["stroke"], 4)
        got = clipboard.copy_layers(s.root, s.kid, [g["id"]])          # (drawn alone, it looks as the SVG does)
        pic = sysclip.picture(got)
        self.assertLessEqual(abs(pic.width() - 100) + abs(pic.height() - 60), 60)
        whole = sysclip.scene(got)
        crop = whole[2]
        want = drawn(SVG, 100, 60).copy(10, 10, crop.width(), crop.height())
        self.assertLess(differ(pic, want, 1), 6.0)

    def test_an_svg_of_words_alone_and_from_a_file(self):
        w, s = self.demo()
        self.offer(text=SVG)                                           # (words that are an SVG document)
        (g,) = w.paste_layers()
        self.assertEqual(len(edit.layers(g)), 3)
        path = os.path.join(self.dir, "mark.svg")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(SVG.replace("<title>Logo</title>", ""))
        png = os.path.join(self.dir, "dot.png")
        img = QImage(16, 12, QImage.Format_ARGB32)
        img.fill(QColor("#00ff00"))
        img.save(png)
        self.offer(urls=[path, png, os.path.join(self.dir, "x.kdesign")])
        s.select(())
        n = len(s.history.undo_stack)
        made = w.paste_layers()
        self.assertEqual(len(s.history.undo_stack), n + 1)             # (both files, one step)
        self.assertEqual(len(made), 2)
        self.assertEqual(made[0]["name"], "mark")
        self.assertEqual(len(edit.layers(made[0])), 3)
        self.assertEqual(made[1]["type"], "image")
        l, t, r, b = box(s.level(), made[1]["id"])
        self.assertEqual((r - l, b - t), (16, 12))

    def test_what_cannot_be_a_shape_stays_a_picture(self):
        w, s = self.demo()
        self.offer(svg=HARD)
        (g,) = w.paste_layers()
        kids = edit.layers(g)
        shapes = [k for k in kids if (k.get("asset") or {}).get("family") == "path"]
        rest = [k for k in kids if not k.get("asset")]
        self.assertEqual((len(shapes), len(rest)), (1, 1))             # (the plain rectangle; the gradient and the text)
        self.assertIs(kids[-1], rest[0])                               # (the picture under the shapes)
        path = (rest[0].get("media") or rest[0]).get("path")
        with open(path, encoding="utf-8") as fh:
            kept = fh.read()
        self.assertIn("url(#g)", kept)
        self.assertIn("Hi", kept)
        self.assertNotIn("#00aa00", kept)

    def test_where_it_goes(self):
        w, s = self.demo()
        img = QImage(40, 30, QImage.Format_ARGB32)
        img.fill(QColor("#ff0000"))
        self.offer(image=img)
        w.fit_all()
        shots.settle(3)
        (c,) = w.paste_layers()                                        # (the middle of what is seen: on the artboard)
        mid = w.canvas.to_page(w.visible_rect().center())
        l, t, r, b = box(s.level(), c["id"])
        self.assertAlmostEqual((l + r) / 2, mid[0], delta=1.5)
        self.assertAlmostEqual((t + b) / 2, mid[1], delta=1.5)
        (c,) = w.paste_layers(at=(100, 700))                           # (貼在滑鼠位置)
        l, t, r, b = box(s.level(), c["id"])
        self.assertEqual(((l + r) / 2, (t + b) / 2), (100, 700))
        (gid,) = self.pick(s, "Group")                                 # (into the group picked)
        (c,) = w.paste_layers()
        self.assertEqual(edit.layer_parent(s.level(), c["id"]), gid)


class CodeTests(Base):
    def test_css_as_the_card_says(self):
        w, s = self.demo()
        self.pick(s, "Rectangle")
        w.design.tabs.setCurrentIndex(1)
        shots.settle(2)
        card = w.design.fields["css"].toPlainText()
        self.assertIn("width: 300px;", card)
        self.assertEqual(w.copy_as("css"), card)
        self.assertEqual(QGuiApplication.clipboard().text(), card)
        self.pick(s, "Rectangle", "Ellipse")
        text = w.copy_as("css")
        self.assertEqual(text.count("/* "), 2)
        self.assertIn("/* Rectangle */\n" + card, text)
        self.assertIn("/* Ellipse */\nwidth: 220px;", text)

    def test_svg_source(self):
        w, s = self.demo()
        self.pick(s, "Rectangle", "Ellipse")
        text = w.copy_as("svg")
        self.assertEqual(QGuiApplication.clipboard().text(), text)
        self.assertTrue(text.lstrip().startswith("<svg"))
        self.assertTrue(QSvgRenderer(QByteArray(text.encode("utf-8"))).isValid())
        w.copy_layers()
        self.assertEqual(bytes(QGuiApplication.clipboard().mimeData().data("image/svg+xml")).decode("utf-8"), text)
        self.assertIn("複製為 CSS", [c[1] for c in __import__("kiasedesign.prefs", fromlist=["x"]).COMMANDS])


if __name__ == "__main__":
    unittest.main()
