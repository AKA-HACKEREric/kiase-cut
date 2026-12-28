"""What can only be looked at (the 製圖 page with something that has time open) leaves no file behind: whatever asks for an edit is refused
before it writes into the project's folder or the Library. Not a list of what was thought of: every item of the menus as the window builds
them, every signal of the timeline, the preview, the layers and the compound list, and every way something is dropped or pasted."""
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtCore import QMetaMethod, QMimeData, QPoint, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QAction, QColor, QDesktopServices, QGuiApplication, QImage, QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox, QWidget  # noqa: E402

from kiasecut import assets, project  # noqa: E402
from kiasecut.ui import closedwindows, compounds, inplace, layers, library, main_window, menukeys, timeline  # noqa: E402
from test_page_panels import DRAW, HOME, S, WindowTest, compound, setUpModule, tearDownModule, text, until, use  # noqa: E402,F401

# Items that write because writing (or deleting) a file is what they are, wherever they are chosen - none is an edit of what is open.
THEIRS = {"儲存專案", "另存新檔…", "自己做縮圖", "匯入素材…", "新增自訂效果檔…", "儲存目前佈局", "另存為新佈局…", "存到 Library…", "刪除（移到資源回收筒）"}
# Items that leave the project or the program, or open another program.
NOT_HERE = {"離開", "關閉專案", "新專案…", "開啟專案…", "專案管理器…"}
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"><defs><filter id="f"><feGaussianBlur stdDeviation="3"/></filter></defs>'
       '<rect width="30" height="20" fill="#f00"/><circle cx="50" cy="30" r="12" filter="url(#f)" fill="#00f"/></svg>')


def words_of(words):
    """An item's words without its letter."""
    return re.sub(r"\(&.\)|&", "", words)


class WriteTests(WindowTest):
    def open(self):
        self.root = os.path.join(tempfile.mkdtemp(dir=HOME), "proj")
        media = os.path.join(self.root, "Media")
        os.makedirs(media)
        self.svg, self.png = os.path.join(media, "v.svg"), os.path.join(media, "p.png")
        with open(self.svg, "w") as fh:
            fh.write(SVG)
        im = QImage(20, 10, QImage.Format_ARGB32)
        im.fill(QColor("red"))
        im.save(self.png)
        self.outside = os.path.join(tempfile.mkdtemp(), "o.png")               # (what is dropped or chosen in a file window)
        shutil.copy(self.png, self.outside)
        picture = lambda cid, path, w, h: dict(text(cid), type="image", media={"path": path, "width": w, "height": h})
        shape = lambda cid: dict(text(cid), type="image", asset=assets.make(assets.get("shape.rect"), "#ffffff", "#000000", 1920, 1080),
                                 media={"path": self.png, "width": 100, "height": 100})
        p = project.new(640, 360, 30.0)
        clips = [text("words"), picture("svg", self.svg, 80, 60), picture("png", self.png, 20, 10), shape("s1"), shape("s2"), use("still1", "still", 0)]
        p["compounds"].update(plain=compound("plain", clips, 4 * S), still=compound("still", [text("b1", 33333)], 33333, static=True))
        p["tracks"][:] = [{"id": "t1", "kind": "video", "name": "V1", "clips": [use("u1", "plain", 0)]}]
        p["duration_us"] = 4 * S
        win = self.window(project.link(p))
        win.path, win.root = os.path.join(self.root, "p.kcut"), self.root
        self.addCleanup(lambda: setattr(win, "root", None) or setattr(win, "path", None))
        self.assertTrue(win.save_project())
        self.there(win)
        return win

    def there(self, win):
        if win.level_key() != "plain" or win.blank_tab:
            win.open_in_tab("plain")
        win.set_page(DRAW)
        self.assertTrue(win.page_rules.protects())

    def files(self):
        out = {}
        for top in (HOME,):
            for d, _s, names in os.walk(top):
                for f in names:
                    st = os.stat(os.path.join(d, f))
                    out[os.path.relpath(os.path.join(d, f), top)] = st.st_size, st.st_mtime_ns
        return out

    @contextlib.contextmanager
    def menus_told(self, fn):
        """Right-click menus are given to fn instead of waiting for a click."""
        def made(parent=None):
            menu = menukeys.Menu(parent)
            menu.exec = lambda *_a: fn(menu)
            return menu
        with contextlib.ExitStack() as stack:
            for m in (compounds, layers, library, main_window, timeline):
                stack.enter_context(mock.patch.object(m, "Menu", made))
            yield

    def menus(self, win):
        """[(where, the item's words, what it does)] of the window's own menu and of every right-click menu."""
        out, open_ = [], []

        def take(where, menu):
            for a in menu.actions():
                if a.menu() is not None:
                    a.menu().aboutToShow.emit()
                    take(where + " > " + a.text(), a.menu())
                elif not a.isSeparator():
                    if a.isEnabled():
                        out.append((where, words_of(a.text()), set(win.timeline.selected_ids), a.trigger))
        win.timeline.set_selection({c["id"] for c in project.walk_clips(win.container()["tracks"])}, "svg")
        for a in win.menuBar().actions():
            a.menu().aboutToShow.emit()
            take("menu bar > " + a.text(), a.menu())
        seen = {a for m in win.menuBar().actions() for a in m.menu().actions()}
        out += [("window", words_of(a.text()), set(win.timeline.selected_ids), a.trigger) for a in win.findChildren(QAction, options=Qt.FindDirectChildrenOnly) if a not in seen and a.isEnabled()]

        self.kept = open_                                                      # (their items die with them)
        with self.menus_told(lambda menu: (open_.append(menu), take(self.where, menu))):
            tl = win.timeline
            for c in list(project.walk_clips(win.container()["tracks"])):
                tl.set_selection({c["id"]}, c["id"])
                self.where = "timeline: " + c["id"]
                r = tl.clip_rect(c["id"])
                if r is not None:
                    tl._menu(QRectF(r).center().toPoint(), QPoint())
                self.where = "preview: " + c["id"]
                win.preview_menu(QPoint(), c["id"])
                self.where = "layers: " + c["id"]
                win.layers._menu(QPoint())
            tl.set_selection({"s1", "s2"}, "s1")
            self.where = "preview: two shapes"
            win.preview_menu(QPoint(), "s1")
            for i, tr in enumerate(win.container()["tracks"]):
                self.where = "track: " + tr["id"]
                r = tl.track_name_rect(tr["id"])
                if r is not None:
                    tl._menu(QRectF(r).center().toPoint(), QPoint())
            self.where = "timeline: empty"
            tl._menu(QPoint(tl.width() - 5, tl.height() - 5), QPoint())
            tl._menu(QPoint(tl.width() - 5, 5), QPoint())
            for name, panel in (("compounds", win.compounds), ("library", win.library)):
                it = panel.tree.invisibleRootItem()
                for i in range(it.childCount()):
                    self.where = f"{name}: {i}"
                    panel._menu_for(it.child(i), QPoint())
                self.where = name + ": empty"
                panel._menu_for(None, QPoint())
        return out

    @contextlib.contextmanager
    def answered(self):
        """Whatever asks something is answered at once: yes, a name, a picture. (A window of its own is closed again.)"""
        with contextlib.ExitStack() as stack:
            for target, attr, new in (
                    (QDialog, "exec", lambda *_a: 0), (QMessageBox, "exec", lambda *_a: QMessageBox.Yes),
                    (QMessageBox, "question", lambda *_a, **_k: QMessageBox.Yes), (QMessageBox, "warning", lambda *_a, **_k: QMessageBox.Ok),
                    (QMessageBox, "information", lambda *_a, **_k: QMessageBox.Ok), (QMessageBox, "critical", lambda *_a, **_k: QMessageBox.Ok),
                    (QInputDialog, "getText", lambda *_a, **_k: ("a name", True)), (QInputDialog, "getItem", lambda *_a, **_k: ("", False)),
                    (QInputDialog, "getInt", lambda *_a, **_k: (3, True)), (QInputDialog, "getDouble", lambda *_a, **_k: (3.0, True)),
                    (QFileDialog, "getOpenFileName", lambda *_a, **_k: (self.outside, "")),
                    (QFileDialog, "getOpenFileNames", lambda *_a, **_k: ([self.outside], "")),
                    (QFileDialog, "getSaveFileName", lambda *_a, **_k: ("", "")), (QFileDialog, "getExistingDirectory", lambda *_a, **_k: ""),
                    (QDesktopServices, "openUrl", lambda *_a: True), (closedwindows, "answer", lambda *_a: None),
                    (inplace, "ask_name", lambda *_a, **_k: ("a name", True)), (main_window, "pick_color", lambda *_a, **_k: QColor("red"))):
                stack.enter_context(mock.patch.object(target, attr, new))
            yield

    def content(self, win):
        """What is open, without what is inside the compounds on it (a picture used there can be edited: it is no part of what is open)."""
        bare = [dict(t, clips=[{k: v for k, v in c.items() if k != "compound"} for c in t["clips"]]) for t in win.proj["compounds"]["plain"]["tracks"]]
        return json.dumps(bare, default=str, sort_keys=True)

    def media(self, win):
        return sorted(i["path"] for i in win.proj["library"]["items"])

    def tried(self, win, what):
        """-> [(where, words, what was written)] of each (where, words, the clips selected, fn)."""
        bad, proj = [], win.proj
        for where, words, ids, fn in what:
            self.there(win)
            win.timeline.set_selection(ids, next(iter(sorted(ids)), None))
            files, content, media = self.files(), self.content(win), self.media(win)
            with self.answered():
                fn()
                self.assertTrue(until(lambda: not win.tasks), (where, words))
            for w in QApplication.topLevelWidgets():
                if w is not win and w.isVisible():
                    w.close()
            self.assertIs(win.proj, proj, (where, words))
            now = self.files()
            wrote = sorted(k for k in files.keys() | now.keys() if files.get(k) != now.get(k))
            if wrote or self.media(win) != media or self.content(win) != content:
                bad.append((where, words, wrote, self.content(win) != content))
        return bad

    def test_no_item_of_a_menu_writes(self):
        win = self.open()
        items = [i for i in self.menus(win) if i[1].rstrip("…") not in {n.rstrip("…") for n in NOT_HERE} and "最近的專案" not in i[0]]
        self.assertGreater(len(items), 300)                                    # (the menus were gone through)
        self.assertIn(("preview: svg", "展開 SVG"), {(i[0], i[1]) for i in items})
        self.assertEqual([b for b in self.tried(win, items) if b[1] not in THEIRS], [])

    def signals(self, obj):
        """[(name, emit with something of each kind it takes)] of every signal of obj that is not every widget's."""
        some = {"QString": "svg", "int": 0, "bool": False, "double": 0.5, "QVariantList": ["svg"], "PyObject": None, "QPoint": QPoint(), "QRectF": QRectF(0, 0, 9, 9)}
        meta, out = obj.metaObject(), []
        for i in range(QWidget.staticMetaObject.methodCount(), meta.methodCount()):
            m = meta.method(i)
            kinds = [bytes(k.data()).decode() for k in m.parameterTypes()]
            if m.methodType() == QMetaMethod.MethodType.Signal and all(k in some for k in kinds):
                word = bytes(m.name().data()).decode()
                out.append((word, lambda word=word, kinds=kinds: getattr(obj, word).emit(*[some[k] for k in kinds])))
        return out

    def test_nothing_dropped_pasted_or_drawn_writes(self):
        win = self.open()
        tl, files, one = win.timeline, [self.outside], {"svg"}
        item = next(i["id"] for i in win.proj["library"]["items"] if i["path"].endswith("p.png"))
        shape = assets.ident("shape.rect", "#ffffff", "#000000")
        what = [("timeline signal", word, one, fn) for word, fn in self.signals(tl)]
        what += [("preview signal", word, one, fn) for word, fn in self.signals(win.preview)]
        what += [("layers signal", word, one, fn) for word, fn in self.signals(win.layers)]
        self.assertTrue({"filesDropped", "replaceDropped", "clipAction"} <= {w[1] for w in what}, [w[1] for w in what])
        what += [("shortcut", k.key().toString(), one, k.activated.emit) for k in win.findChildren(QShortcut)]
        for media in (item, shape, "cmp:still"):
            what += [("dropped on the timeline", media, one, lambda m=media: tl.mediaDropped.emit(m, "", 0)),
                     ("dropped on the timeline as an asset", media, one, lambda m=media: tl.assetDropped.emit(m, "", 0)),
                     ("dropped on a clip", media, one, lambda m=media: tl.replaceDropped.emit(m, "svg")),
                     ("dropped on the picture", media, one, lambda m=media: win.preview_drop([m], [], 0.5, 0.5, "")),
                     ("dropped on the layers", media, one, lambda m=media: win.layer_drop([m], [], 0))]
        what += [("dropped", "files on the timeline", one, lambda: tl.filesDropped.emit(files, "", 0, False)),
                 ("dropped", "files on a group", one, lambda: tl.groupDropped.emit([], files, "still1", "", 0)),
                 ("dropped", "files on the picture", one, lambda: win.preview_drop([], files, 0.5, 0.5, "")),
                 ("dropped", "files on the layers", one, lambda: win.layer_drop([], files, 0)),
                 ("dropped", "several", one, lambda: tl.mediaManyDropped.emit([item, item], "", 0, False)),
                 ("dropped", "a compound", one, lambda: tl.compoundDropped.emit("still", "", 0)),
                 ("drawn", "a path", one, lambda: win.preview.penFinished.emit([{"nodes": [[0] * 6, [9] * 6], "closed": False}])),
                 ("drawn", "a stroke", one, lambda: win.preview.pencilFinished.emit([{"nodes": [[0] * 6, [9] * 6], "closed": False}])),
                 ("drawn", "a shape", one, lambda: win.preview.shapeDrawn.emit("rect", QRectF(0, 0, 9, 9)))]
        self.addCleanup(QGuiApplication.clipboard().clear)                     # (what is on it at the end is freed after Python is gone)
        for kind in ("image", "files", "svg", "words"):
            def paste(fn, kind=kind):
                md = QMimeData()
                if kind == "image":
                    md.setImageData(QImage(self.png))
                elif kind == "files":
                    md.setUrls([QUrl.fromLocalFile(self.outside)])
                else:
                    md.setText(SVG if kind == "svg" else "words")
                    if kind == "svg":
                        md.setData("image/svg+xml", SVG.encode())
                win.clipboard = None
                QGuiApplication.clipboard().setMimeData(md)
                fn()
            what += [("pasted", kind, one, lambda p=paste: p(win.do_paste)), ("pasted as a drawing", kind, one, lambda p=paste: p(lambda: win.paste_svg_as(True))),
                     ("pasted as words", kind, one, lambda p=paste: p(lambda: win.paste_svg_as(False)))]
        with self.menus_told(lambda _menu: None):
            self.assertEqual(self.tried(win, what), [])


if __name__ == "__main__":
    unittest.main()
