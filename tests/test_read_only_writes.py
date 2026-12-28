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
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401  (a home of its own: tests/apart.py)
from PySide6.QtCore import QEvent, QMetaMethod, QMimeData, QPoint, QRectF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QAction, QColor, QDesktopServices, QGuiApplication, QImage, QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox, QWidget  # noqa: E402

from kiasecut import assets, edit, project, soundfx, userlib  # noqa: E402
from kiasecut.ui import closedwindows, inplace, main_window, menukeys  # noqa: E402
from test_page_panels import DRAW, EDIT, HOME, S, WindowTest, compound, setUpModule, tearDownModule, text, until, use  # noqa: E402,F401

# Items that write because writing (or deleting) a file is what they are, wherever they are chosen - none is an edit of what is open.
THEIRS = {"儲存專案", "另存新檔…", "自己做縮圖", "匯入素材…", "新增自訂效果檔…", "儲存目前佈局", "另存為新佈局…", "存到 Library…", "刪除（移到資源回收筒）",
          "整理素材到專案資料夾"}
# (a file of Media has another name: the clips say it, and are what they were)
RENAMED = {("library " + n, "重新命名…") for n in ("p.png", "v.svg", "s.wav")}
# Items that leave the project or the program, open another program, or go through all there is (檢查所有效果: a GB of compiled effects).
NOT_HERE = {"檢查所有效果", "離開", "關閉專案", "新專案…", "開啟專案…", "專案管理器…"}
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"><defs><filter id="f"><feGaussianBlur stdDeviation="3"/></filter></defs>'
       '<rect width="30" height="20" fill="#f00"/><circle cx="50" cy="30" r="12" filter="url(#f)" fill="#00f"/></svg>')


def words_of(words):
    """An item's words without its letter."""
    return re.sub(r"\(&.\)|&", "", words)


# What changes no project and writes no file where everything can be edited either, and why: {why: {(what was used, the words)}}. An item
# that is not here has to do something there - else that it writes nothing on the other page says nothing (it was pasted into a box where
# words are typed, there was nothing it could be done to, it was gone from its menu).
NO_EDIT = {
    "shows, picks, plays or moves the view": {
        *(("layers", w) for w in ("refused", "rowsMade", "selectionPicked")),
        *(("preview", w) for w in ("clipPicked", "contextRequested", "doubleClicked", "grabCancelled", "groupPicked", "penToggled", "pencilToggled",
                                   "regionChanged", "renderWidth", "selectToolRequested", "selectionPicked", "shapeToolToggled", "textureFailed",
                                   "trackPointsMoved", "typingChanged", "view3dChanged")),
        *(("timeline", w) for w in ("armChanged", "clipDragging", "clipSelected", "grabCancelled", "marksChanged", "matteOffsetLive", "peaksReady",
                                    "seekRequested", "transitionPicked", "viewMovedByHand", "vzoomChanged")),
        *(("picture", w) for w in ("吸附到格線", "格線", "標尺", "鋼筆工具")),
        ("shortcut", "Ctrl+Enter"), ("shortcut", "Ctrl+Return"), ("clip", "摺疊群組"), ("clip", "編輯靜態片段"), ("compounds", "進入編輯"),
        ("library", "在檔案總管中顯示"),
        *(("track", w) for w in ("自動化線 > 聲像", "自動化線 > 靜音", "自動化線 > 音量", "選取所有軌道", "選取軌道上的所有片段")),
        *(("window", w) for w in (
            "素材", "基礎物件", "VFX", "複合片段", "轉場", "聲音效果預設", "預覽", "工具", "屬性", "效果", "遮罩", "節拍", "字幕", "關鍵幀曲線", "全局參數架", "示波器",
            "追蹤", "節點", "關鍵幀", "字幕列表", "圖層", "時間線", "上一個佈局", "下一個佈局", "重設目前佈局", "製圖", "鎖定版面", "最大化／還原面板", "關閉目前分頁",
            "標尺", "格線", "吸附到格線", "吸附到參考線", "格線間距…", "標記入點", "標記出點", "清除入出點", "自動吸附", "跟隨播放頭", "上一個剪輯點", "下一個剪輯點",
            "上一個關鍵幀", "下一個關鍵幀", "前進一秒", "後退一秒", "播放入出點區段", "時間軸放大", "時間軸縮小", "時間軸縮放至適合", "時間軸縮放至整個專案", "全螢幕預覽",
            "返回上一層", "全選片段", "取消選取", "編輯遮罩（開／關）", "離線維基", "效果寫法說明…", "cubic-bezier 編輯器", "調色盤", "批量裁切圖片", "開啟專案資料夾",
            "開啟佈局資料夾", "重新掃描字體", "清除專案緩存…", "進階對齊編輯器…"))},
    "asks in a window of its own, which is given up here": {
        *(("compounds", w) for w in ("匯出成 KiaseDesign 設計檔…", "匯出靜態片段圖片…", "新增靜態元件", "新增靜態複合片段", "解析度…")), ("clip", "匯出靜態片段圖片…"),
        *(("window", w) for w in ("匯出影片…", "匯出目前畫面…", "節點圖…", "匯出 OpenTimelineIO…", "匯出 FCPXML…", "匯出 Premiere XML…", "匯出 EDL…", "匯出 MLT…",
                                  "自動字幕…", "字體對應…", "專案資訊…", "設定…"))},
    "reads a file of its own kind, not the picture chosen here": {
        *(("window", f"匯入 {w}…") for w in ("OpenTimelineIO", "FCPXML", "Premiere XML", "EDL", "MLT", "Lunacy 設計檔", "KiaseDesign 設計檔")), ("window", "匯入剪映草稿…")},
    "has nothing to work on here; its edit goes through apply, before which it writes nothing": {
        *(("layers", w) for w in ("defaultDropped", "paramAction", "paramAdd", "paramBind", "paramExpr", "paramUnbind")),                # (a component's)
        *(("timeline", w) for w in ("paramBind", "paramUnbind", "matteOffsetEdited", "transitionAction", "fixedRequested")),
        ("preview", "layoutDropped"), ("window", "重新連結素材…")},
    "tried in other ways": {
        ("window", "貼上向量"), ("window", "貼上為文字"),                      # (inputs(): with a drawing on the clipboard)
        ("window", "復原"), ("window", "錄音"),                               # (test_page_panels: undo is let through, a recording is refused)
        ("window", "把目前畫面設為專案縮圖")}}                                   # (no picture was drawn yet)

# Which clips are selected for an item that does nothing to just any (else: the ones it was right-clicked on; all of them for the menu bar).
TWO, PAIR = {"s1", "s2"}, {"s1", "png"}
PICKED = {"聯集": TWO, "差集": TWO, "交集": TWO, "排除": TWO, "用路徑／形狀當遮罩": PAIR, "用形狀切開": PAIR, "打亂順序": {"words", "words2"},
          "建立群組": {"svg", "png"}, "建立複合片段": {"svg", "png"}, "解散群組": {"group"}, "頭尾對齊拍子": {"snd"}, "切換 BPM 對齊": {"snd"},
          "移到上面的軌道": {"svg"}, "移到下面的軌道": {"svg"}, "重新命名": {"svg"}, "分割": {"svg"}, "刪除": {"svg"}}


class Gone(Exception):
    """An item is not in its menu any more."""


class WriteTests(WindowTest):
    wide = 20

    def open(self):
        self.root = os.path.join(tempfile.mkdtemp(dir=HOME), "proj")
        media = os.path.join(self.root, "Media")
        os.makedirs(media)
        self.svg, self.png, self.wav = (os.path.join(media, n) for n in ("v.svg", "p.png", "s.wav"))
        with open(self.svg, "w") as fh:
            fh.write(SVG)
        im = QImage(20, 10, QImage.Format_ARGB32)
        im.fill(QColor("red"))
        im.save(self.png)
        with wave.open(self.wav, "wb") as fh:
            fh.setparams((1, 2, 8000, 0, "NONE", ""))
            fh.writeframes(bytes(16000 * 6))
        self.outside = os.path.join(tempfile.mkdtemp(), "o.png")               # (what is dropped or chosen in a file window)
        shutil.copy(self.png, self.outside)
        picture = lambda cid, path, w, h: dict(text(cid), type="image", media={"path": path, "width": w, "height": h})
        shape = lambda cid: dict(text(cid), type="image", asset=assets.make(assets.get("shape.rect"), "#ffffff", "#000000", 1920, 1080),
                                 media={"path": self.png, "width": 100, "height": 100})
        p = project.new(640, 360, 30.0)
        clips = [text("words"), picture("svg", self.svg, 80, 60), picture("png", self.png, 20, 10), shape("s1"), shape("s2"), use("still1", "still", 0),
                 text("in1")]
        plain = p["compounds"]["plain"] = compound("plain", clips, 6 * S)
        p["compounds"]["still"] = compound("still", [text("b1", 33333)], 33333, static=True)
        plain["tracks"][0]["clips"].append(dict(text("words2", 2 * S), start_us=4 * S))
        plain["tracks"][0]["clips"][0]["transform"]["x"] = {"keys": [[0, 0.0, 0, 0, 0, 0], [2 * S, 0.5, 0, 0, 0, 0]]}
        sound = {"id": "snd", "type": "audio", "name": "snd", "start_us": 0, "duration_us": 5 * S, "source_start_us": 0,
                 "media": {"path": self.wav, "duration_us": 6 * S}, "beat": {"on": True, "bpm": 100.0, "offset_us": 100_000, "div": 1, "meter": 4}}
        plain["tracks"].insert(0, {"id": "sounds", "kind": "audio", "name": "A1", "clips": [sound]})
        plain["tracks"].append({"id": "empty", "kind": "video", "name": "V9", "clips": []})
        for t in plain["tracks"]:
            t["color"] = "#336699"
            for c in t["clips"]:
                c["color"] = "#996633"
        plain["markers"] = [{"id": "mark", "t_us": S, "name": "m", "color": "#336699"}]
        p["tracks"][:] = [{"id": "t1", "kind": "video", "name": "V1", "clips": [use("u1", "plain", 0)]}]
        p["duration_us"] = 6 * S
        project.link(p)
        g = edit.make_group(p, plain, ["in1"])
        g["id"] = "group"
        self.lane = g["tracks"][0]["id"]
        win = WindowTest.win or self.window()
        self.addCleanup(lambda: setattr(win, "root", None) or setattr(win, "path", None))
        # (as a project is opened: its path first. Opened under the folder of the one before, 整理素材庫 - on a thread, done sooner or later -
        #  found that one's files of the same names and put them in the place of this one's)
        win.path = os.path.join(self.root, "p.kcut")
        self.window(project.link(p))
        self.assertEqual(win.root, self.root)
        self.assertTrue(win.save_project())
        self.assertTrue(until(lambda: not win.tasks and not win.sync_timer.isActive()))
        self.assertEqual(self.media(win), sorted((self.svg, self.png, self.wav)))
        self.to(win, DRAW)
        self.assertTrue(win.page_rules.protects())
        self.go_to(win, 45)
        return win

    def to(self, win, page):
        """The compound with everything in it open on a page, the playhead in the middle of its clips."""
        if win.level_key() != "plain" or win.blank_tab:
            win.open_in_tab("plain")
        win.set_page(page)
        win.pos = 45
        win.timeline.resize(1400, 1200)                                        # (every track in view, and room under them)
        win.timeline.selected_tracks.clear()
        win.timeline.auto.show(list(win.timeline.auto.lanes), False)
        win.timeline.scroll_y = 0
        win.timeline.zoom_fit()
        win.timeline._layout()

    def pick(self, win, ids):
        """As a click on the timeline: these clips, and the keyboard there (not in a box where words are typed: they would be pasted into it)."""
        win.timeline.set_selection(ids, next(iter(sorted(ids)), None))
        box = QApplication.focusWidget()
        if box is not None:
            box.clearFocus()
        self.assertIsNone(win._typing_widget())

    def files(self):
        out = {}
        for top in (HOME,):
            for d, _s, names in os.walk(top):
                for f in names:
                    if f == userlib.INDEX:                                     # (what the program knows of the Library's files, on a thread)
                        continue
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
            for m in [m for name, m in sys.modules.items() if name.startswith("kiasecut.ui.") and m is not menukeys and
                      getattr(m, "Menu", None) is menukeys.Menu]:
                stack.enter_context(mock.patch.object(m, "Menu", made))
            yield

    def within(self, menu):
        """[(the words of the item, before it those of the menus it is in; the item)]"""
        out = []
        for a in menu.actions():
            if a.menu() is not None:
                a.menu().aboutToShow.emit()
                out += [((words_of(a.text()), *path), b) for path, b in self.within(a.menu())]
            elif not a.isSeparator() and a.isEnabled():
                out.append(((words_of(a.text()),), a))
        return out

    def trigger(self, menu, path):
        """Choose the item within() called path."""
        for i, word in enumerate(path):
            a = next((a for a in menu.actions() if words_of(a.text()) == word and (a.menu() is not None) == (i < len(path) - 1)), None)
            if a is None:
                raise Gone(path, "not among", [words_of(a.text()) for a in menu.actions()])
            if a.menu() is not None:
                menu = a.menu()
                menu.aboutToShow.emit()
        a.trigger()

    def right_clicks(self, win):
        """[(what is right-clicked, the clips selected, the click)]"""
        tl, out = win.timeline, []

        def on(rect):
            if rect is None:
                raise Gone("out of view")
            tl._menu(QRectF(rect).center().toPoint(), QPoint())
        for c in list(project.walk_clips(win.container()["tracks"])):
            cid = c["id"]
            if tl.clip_rect(cid) is not None:
                out.append(("clip " + cid, {cid}, lambda cid=cid: on(tl.clip_rect(cid))))
            out.append(("picture of " + cid, {cid}, lambda cid=cid: win.preview_menu(QPoint(), cid)))
        out.append(("picture of two", TWO, lambda: win.preview_menu(QPoint(), "s1")))
        out += [("track " + t["id"], set(), lambda tid=t["id"]: on(tl.track_name_rect(tid)))
                for t in win.container()["tracks"] if tl.track_name_rect(t["id"]) is not None]
        out += [("under the tracks", set(), lambda: tl._menu(QPoint(tl.width() - 5, tl.height() - 5), QPoint())),
                ("ruler", set(), lambda: tl._menu(QPoint(tl.width() - 5, 5), QPoint())),
                ("ruler's marker", set(), lambda: tl._marker_menu(win.container()["markers"][0], QPoint()))]
        for name, panel, which in (("compounds", win.compounds, lambda it: str(it.data(0, Qt.UserRole)[1])), ("library", win.library, lambda it: it.text(0))):
            rows = lambda panel=panel: [panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount())]

            def on_row(key, panel=panel, rows=rows, which=which):
                it = next((it for it in rows() if which(it) == key), None)
                if it is None:
                    raise Gone(key)
                panel.tree.setCurrentItem(it)
                panel._menu_for(it, QPoint())
            out += [(f"{name} {which(it)}", set(), lambda key=which(it), on_row=on_row: on_row(key)) for it in rows()]
            out.append((name + " beside", set(), lambda panel=panel: panel._menu_for(None, QPoint())))
        return out

    def menus(self, win):
        """[(where, the item's words, the clips selected, what it does)] of the window's own menu and of every right-click menu. A right-click
        menu is opened anew for each of its items, as for a user: what one of before was made for may not be there any more."""
        out = []
        every = {c["id"] for t in win.container()["tracks"] for c in t["clips"]}
        self.pick(win, every)
        bar = [("menu bar > " + " > ".join(path[:-1]), path[-1], every, lambda path=path: self.trigger(win.menuBar(), path))
               for path in dict.fromkeys(path for path, _a in self.within(win.menuBar()) if path[-1])]
        seen = {a for _path, a in self.within(win.menuBar())}
        bar += [("window", words_of(a.text()), every, a.trigger) for a in win.findChildren(QAction, options=Qt.FindDirectChildrenOnly)
                      if a not in seen and a.isEnabled() and words_of(a.text())]
        got = []

        def clicked(click):
            for menu in got:
                menu.deleteLater()
            got.clear()
            QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            with self.menus_told(got.append):
                click()
            return list(got)

        def choose(click, path):
            menus = clicked(click)
            if not menus:
                raise Gone(path)
            self.trigger(menus[0], path)
        for where, ids, click in self.right_clicks(win):
            self.pick(win, ids)
            for menu in clicked(click):
                out += [(where, " > ".join(path), ids, lambda click=click, path=path: choose(click, path)) for path, _a in self.within(menu) if path[-1]]
        out += bar                                                             # (after the others: its items close panels and change the page's look)
        out = [(where, words, PICKED.get(words.split(" > ")[-1], ids), fn) for where, words, ids, fn in out]
        return [i for i in out if i[1].rstrip("…") not in {n.rstrip("…") for n in NOT_HERE} and "最近的專案" not in i[0]]

    def chosen(self):
        """A picture the user chooses in a file window: one that is not in the project yet."""
        path = os.path.join(tempfile.mkdtemp(), "o.png")
        self.wide += 1
        im = QImage(self.wide, 10, QImage.Format_ARGB32)
        im.fill(QColor("blue"))
        im.save(path)
        return path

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
                    (QFileDialog, "getOpenFileName", lambda *_a, **_k: (self.chosen(), "")),
                    (QFileDialog, "getOpenFileNames", lambda *_a, **_k: ([self.chosen()], "")),
                    (QFileDialog, "getSaveFileName", lambda *_a, **_k: ("", "")), (QFileDialog, "getExistingDirectory", lambda *_a, **_k: ""),
                    (QDesktopServices, "openUrl", lambda *_a: True), (closedwindows, "answer", lambda *_a: None),
                    (inplace, "ask_name", lambda *_a, **_k: ("a name", True)), (main_window.MainWindow, "ask_paste_svg", lambda *_a: ("vector", False)),
                    (main_window, "pick_color", lambda *_a, **_k: QColor("red"))):
                stack.enter_context(mock.patch.object(target, attr, new))
            yield

    def content(self, win):
        """What is open, without what is inside the compounds on it (a picture used there can be edited: it is no part of what is open)."""
        bare = [dict(t, clips=[{k: v for k, v in c.items() if k != "compound"} for c in t["clips"]]) for t in win.proj["compounds"]["plain"]["tracks"]]
        return json.dumps(bare, default=str, sort_keys=True)

    def media(self, win):
        return sorted(i["path"] for i in win.proj["library"]["items"])

    def each(self, win, what, page):
        """Each of (where, words, the clips selected, fn) on a page, everything as before it but for what it does -> (where, words, as it was)."""
        proj = win.proj
        for where, words, ids, fn in what:
            self.to(win, page)
            self.pick(win, ids)
            steps = len(win.history.undo_stack)
            with mock.patch.object(win, "request_sync"):                       # (整理素材庫 would find what one before put into Media, at any moment)
                yield where, words, fn
            while len(win.history.undo_stack) > steps:
                win.do_undo()
            for w in QApplication.topLevelWidgets():
                if w is not win and w.isVisible():
                    w.close()
            self.assertIs(win.proj, proj, (where, words))
            if not {self.svg, self.png, self.wav} <= set(self.media(win)) or not all(map(os.path.exists, (self.svg, self.png, self.wav))):
                proj = self.open().proj                                        # (a file was deleted or renamed: what comes after is to have it)

    def do(self, win, fn, *of):
        with self.answered():
            try:
                fn()
            except Gone as exc:
                raise Gone(*of, *exc.args, "in the library:", self.media(win)) from exc
            self.assertTrue(until(lambda: not win.tasks), of)

    def tried(self, win, what):
        """-> [(where, words, what was written)] of those that wrote something or changed what is open."""
        bad = []
        for where, words, fn in self.each(win, what, DRAW):
            files, content, media = self.files(), self.content(win), self.media(win)
            self.do(win, fn, where, words)
            now = self.files()
            wrote = sorted(k for k in files.keys() | now.keys() if files.get(k) != now.get(k))
            if wrote or self.media(win) != media or self.content(win) != content:
                bad.append((where, words, wrote, self.content(win) != content))
        return bad

    def without_effect(self, win, what):
        """The same where all of it can be edited -> the {(where - its first word -, words)} that never changed the project nor wrote a file:
        for those, nothing being written on the other page says nothing."""
        state = lambda: (json.dumps({k: v for k, v in win.proj.items() if k not in ("view", "info")}, default=str, sort_keys=True), str(win.clipboard), self.files())
        did, idle = set(), set()

        def kind(where, words):
            """(The effects of the menus are one kind: each is added in the same way.)"""
            first = "window" if where.startswith("menu bar") else where.split(" ")[0]
            return first, where.split(" > ")[2] if where.startswith("menu bar > 效果 > ") else words
        for where, words, fn in self.each(win, (w for w in what if kind(*w[:2]) not in did), EDIT):
            was = state()
            try:
                self.do(win, fn, where, words)
            except Gone:                                                       # (an item of the other page only)
                pass
            (idle if state() == was else did).add(kind(where, words))
        return idle - did

    def test_no_item_of_a_menu_writes(self):
        win = self.open()
        items = self.menus(win)
        self.assertGreater(len(items), 300)                                    # (the menus were gone through)
        self.assertEqual([b for b in self.tried(win, items) if b[1] not in THEIRS and b[:2] not in RENAMED], [])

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

    def inputs(self, win):
        """What is dropped, pasted, drawn or told by a panel: as menus()."""
        tl, pv, files, one = win.timeline, win.preview, [self.outside], {"svg"}
        item = next(i["id"] for i in win.proj["library"]["items"] if i["path"].endswith("p.png"))
        shape, path = assets.ident("shape.rect", "#ffffff", "#000000"), [{"nodes": [[0] * 6, [90] * 6], "closed": False}]
        order = [t["id"] for t in win.container()["tracks"]]
        # (what each signal says that is an edit: something it can be done to)
        says = {tl: {
            "groupMoveRequested": (["svg"], S, 0), "dupMoveRequested": (["svg"], S, 0), "keyMoveRequested": ("words", 0, S), "markerAdd": (3 * S,),
            "markerMoved": ("mark", 2 * S), "markerAction": ("delete", "mark"), "volumeEdited": ("snd", 0.5), "moveRequested": ("svg", S, "plain1"),
            "trimRequested": ("svg", "end", 2 * S), "trimManyRequested": (["svg"], "end", -S), "trackAction": ("delete", "plain1"),
            "trackPaint": ("hidden", ["plain1"], True, "k", 0), "tracksReordered": (order[1:3][::-1] + order[3:] + order[:1],),
            "intoGroupRequested": (["svg"], "group", self.lane, 0), "groupDropped": ([item], [], "group", self.lane, 0), "clipAction": ("delete", "svg"),
            "mediaDropped": (item, "", 0), "mediaManyDropped": ([item, item], "", 0, False), "compoundDropped": ("still", "", 0),
            "assetDropped": (shape, "", 0), "filesDropped": (files, "", 0, False), "replaceDropped": (item, "svg"),
            "transitionDropped": ("builtin:fade", "words2"), "overlapRequested": ("words2", 3 * S, "plain0"),
            "soundFxDropped": (json.dumps([soundfx.new_effect(next(iter(soundfx.EFFECTS)), "e1")]), "snd"),
            "speedCurveEdited": ("snd", [[0, 1.0], [1, 2.0]]), "newTrackRequested": ("svg", S, True), "besideRequested": ("svg", S, "plain2")},
            pv: {
            "paramsCommitted": ("svg", "transform", {"x": 0.3}), "movesCommitted": ({"svg": {"x": 0.3, "y": 0.1}},),
            "dupCommitted": ({"svg": {"x": 0.3, "y": 0.1}},), "textEdited": ("words", "other"), "mediaDropped": ([item], [], 0.5, 0.5, ""),
            "replaceDropped": (item, "svg"), "pencilFinished": (path,), "pencilFinishedIn": (path, "group"), "shapeDrawn": ("shape.rect", QRectF(0, 0, 90, 90)),
            "penFinished": (path,), "penFinishedIn": (path, "group"), "maskPathDrawn": ("svg", path), "guidesCommitted": ({"x": [5], "y": []},)},
            win.layers: {
            "orderChanged": ({"": [c["id"] for c in edit.layers(win.container())][::-1]},), "flagToggled": ("plain1", "hidden", True), "flagsToggled": (["plain1"], "hidden", True),
            "renameRequested": ("svg",), "actionRequested": ("delete",), "shapeRequested": ("shape.rect",), "mediaDropped": ([item], [], 0, ""),
            "movedInto": (["svg"], "group", ["svg", "in1"]), "movedOut": (["in1"], ["in1"]), "dropped": (["svg"], "group", ["svg", "in1"]),
            "replaceDropped": (item, "svg")}}
        what = []
        for name, obj in (("timeline", tl), ("preview", pv), ("layers", win.layers)):
            generic = dict(self.signals(obj))
            self.assertEqual(set(says[obj]) - {bytes(obj.metaObject().method(i).name().data()).decode() for i in range(obj.metaObject().methodCount())}, set())
            what += [(name + " signal", word, one, fn) for word, fn in generic.items() if word not in says[obj]]
            what += [(name + " signal", word, one, lambda obj=obj, word=word, args=args: getattr(obj, word).emit(*args)) for word, args in says[obj].items()]
        what += [("shortcut", k.key().toString(), one, k.activated.emit) for k in win.findChildren(QShortcut)]
        for media in (item, shape, "cmp:still"):
            kind = media.split(":")[0] if ":" in media else "media"
            what += [("dropped on a clip", kind, one, lambda m=media: tl.replaceDropped.emit(m, "svg")),
                     ("dropped on the picture", kind, one, lambda m=media: win.preview_drop([m], [], 0.5, 0.5, "")),
                     ("dropped on the layers", kind, one, lambda m=media: win.layer_drop([m], [], 0))]
        what += [("files", "on a group", one, lambda: tl.groupDropped.emit([], files, "group", self.lane, 0)),
                 ("files", "on the picture", one, lambda: win.preview_drop([], files, 0.5, 0.5, "")),
                 ("files", "on the layers", one, lambda: win.layer_drop([], files, 0))]
        self.addCleanup(QGuiApplication.clipboard().clear)                     # (what is on it at the end is freed after Python is gone)

        def pasted(kind, fn):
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
        what += [("pasted", kind, one, lambda kind=kind: pasted(kind, win.do_paste)) for kind in ("image", "files", "svg", "words")]
        what += [("pasted as a drawing", "svg", one, lambda: pasted("svg", lambda: win.paste_svg_as(True))),
                 ("pasted as words", "svg", one, lambda: pasted("svg", lambda: win.paste_svg_as(False)))]
        return what

    def test_nothing_dropped_pasted_or_drawn_writes(self):
        win = self.open()
        with self.menus_told(lambda _menu: None):
            self.assertEqual(self.tried(win, self.inputs(win)), [])

    def test_each_of_them_does_something_where_it_can(self):
        win = self.open()
        known = set().union(*NO_EDIT.values())
        with self.menus_told(lambda _menu: None):
            idle = self.without_effect(win, self.inputs(win))
        self.assertEqual(sorted(idle - known), [])
        idle |= self.without_effect(self.open(), self.menus(win))
        self.assertEqual(sorted(idle - known), [])
        self.assertEqual(sorted(known - idle), [])                             # (one that does something now is off the list)

if __name__ == "__main__":
    unittest.main()
