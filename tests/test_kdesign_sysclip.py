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

from PySide6.QtCore import QByteArray, QMimeData, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import edit, project  # noqa: E402
from kiasedesign import document, shots, sysclip  # noqa: E402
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
        self.assertEqual(set(md.formats()), {sysclip.MIME, "image/png", "image/svg+xml"})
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


if __name__ == "__main__":
    unittest.main()
