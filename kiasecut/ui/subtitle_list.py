"""字幕列表: every line (text clip) of one track, as 剪映 lists them, for cutting and joining lines after 自動字幕.

Each row is a line: its start, end and words. A click goes to the line (the playhead to its start, the clip selected); a
double-click (or typing) edits its words, and while editing

    Enter            cuts the line in two before the cursor, at the time that character is said (subtitles.split_at)
    Backspace        at the start of a line joins it to the line before
    Delete           at the end of a line joins the next one to it
    ↑ / ↓            go on editing the line before / after

The right-click menu also has 拆成每個詞 / 每個字 (a clip for each), 合併, 刪除. Under the list, the line being worked on is
drawn with its characters where they are said (CharStrip): drag the edges of a character to move its time, click one to go
there, double-click one to cut the line before it. 找 / 取代 look through the track's lines; 重新斷句… cuts them all again
by length and pause (without listening again); 匯入 / 匯出 read and write .srt / .vtt.

Every change is one undo step through the main window (run: MainWindow.apply).
"""
import os

from PySide6.QtCore import QEvent, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QLineEdit, QMenu, QPushButton, QSpinBox, QStyledItemDelegate,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from .. import autosub, edit, subtitles, theme
from ..i18n import N_, tr
from . import closedwindows

US = 1_000_000
ID = Qt.UserRole


NL = " ⏎ "                                  # (a line break inside a line, as the row shows it)


def shown(text):
    return text.replace("\n", NL)


def unshown(text):
    return text.replace(NL, "\n")


def stamp(us):
    s = max(us, 0) / US
    return f"{int(s // 60):02d}:{s % 60:05.2f}"


class LineEditor(QLineEdit):
    """A row's words being edited: Enter cuts, Backspace / Delete at an end join, ↑ ↓ go to the next row."""
    cut = Signal(int)
    joinBack = Signal()
    joinNext = Signal()
    go = Signal(int)

    def keyPressEvent(self, e):
        k, pos, n = e.key(), self.cursorPosition(), len(self.text())
        plain = not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
        if plain and k in (Qt.Key_Return, Qt.Key_Enter):
            if 0 < pos < n:
                self.cut.emit(pos)
            else:
                self.go.emit(1)
            return
        if plain and not self.hasSelectedText():
            if k == Qt.Key_Backspace and pos == 0:
                self.joinBack.emit()
                return
            if k == Qt.Key_Delete and pos == n:
                self.joinNext.emit()
                return
        if plain and k in (Qt.Key_Up, Qt.Key_Down):
            self.go.emit(-1 if k == Qt.Key_Up else 1)
            return
        super().keyPressEvent(e)


class Delegate(QStyledItemDelegate):
    def __init__(self, panel):
        super().__init__(panel.table)
        self.panel = panel

    def createEditor(self, parent, option, index):
        ed = LineEditor(parent)
        ed.setStyleSheet(f"QLineEdit {{ background: {theme.css('raised')}; }}")      # (opaque: the cell's own words are not seen through it)
        row = index.row()
        p = self.panel
        ed.cut.connect(lambda pos: p.key_action(row, ed, "cut", pos))
        ed.joinBack.connect(lambda: p.key_action(row, ed, "back"))
        ed.joinNext.connect(lambda: p.key_action(row, ed, "next"))
        ed.go.connect(lambda d: p.key_action(row, ed, "go", d))
        return ed

    def setEditorData(self, editor, index):
        if not getattr(editor, "loaded", False):           # (once: the rows made again under it do not undo the typing)
            editor.loaded = True
            editor.setText(index.data(Qt.EditRole) or "")

    def setModelData(self, editor, model, index):
        if getattr(editor, "handled", False):
            return
        self.panel.words_edited(index.row(), editor.text())


class CharStrip(QWidget):
    """One line's characters where they are said: drag an edge to move it, click to go there, double-click to cut before it."""
    timesEdited = Signal(str, list)          # clip id, [[start, end]] per character (timeline us)
    seek = Signal(int)
    cutAt = Signal(str, int)

    PAD = 8

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(54)
        self.setMouseTracking(True)
        self.clip, self.text, self.times = None, "", []
        self.lo = self.hi = 0
        self.playhead = None
        self.drag = None                     # [(char index, 0 start / 1 end)] moved together

    def show_clip(self, c):
        if self.drag:
            return
        self.clip = c
        self.text = subtitles.content(c) if c else ""
        self.times = subtitles.times(c) if c else []
        if c:
            self.lo, self.hi = c["start_us"], edit.end(c)
        self.update()

    def x_of(self, us):
        w = self.width() - 2 * self.PAD
        return self.PAD + (us - self.lo) / max(self.hi - self.lo, 1) * w

    def us_of(self, x):
        w = self.width() - 2 * self.PAD
        return round(self.lo + (x - self.PAD) / max(w, 1) * (self.hi - self.lo))

    def set_playhead(self, us):
        if us != self.playhead:
            self.playhead = us
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#1e1e22"))
        if not self.clip:
            return
        h = self.height()
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + 1)
        p.setFont(f)
        for i, (ch, (a, b)) in enumerate(zip(self.text, self.times)):
            if ch.isspace():
                continue
            x0, x1 = self.x_of(a), self.x_of(b)
            r = QRectF(x0, 14, max(x1 - x0, 1), h - 22)
            p.fillRect(r, QColor("#3b5f8a" if i % 2 else "#35557a"))
            p.setPen(QColor("#e8e8ec"))
            p.drawText(QRectF(x0 - 20, 14, max(x1 - x0, 1) + 40, h - 22), Qt.AlignCenter, ch)
            p.setPen(QPen(QColor("#9fc3ef"), 1))
            p.drawLine(int(x0), 14, int(x0), h - 8)
            p.drawLine(int(x1), 14, int(x1), h - 8)
        p.setPen(QColor("#8a8a90"))
        p.drawText(QRectF(self.PAD, 0, 200, 14), Qt.AlignLeft | Qt.AlignVCenter, stamp(self.lo))
        p.drawText(QRectF(self.width() - self.PAD - 200, 0, 200, 14), Qt.AlignRight | Qt.AlignVCenter, stamp(self.hi))
        if self.playhead is not None and self.lo <= self.playhead <= self.hi:
            p.setPen(QPen(QColor("#e05555"), 1.5))
            x = self.x_of(self.playhead)
            p.drawLine(int(x), 0, int(x), h)

    def _edge_at(self, x):
        """The edges (char, side) under x, those at the same time together; the nearest within 5 px."""
        best, near = None, 6.0
        for i, (ch, t) in enumerate(zip(self.text, self.times)):
            if ch.isspace():
                continue
            for side in (0, 1):
                d = abs(self.x_of(t[side]) - x)
                if d < near:
                    best, near = (i, side), d
        if best is None:
            return None
        at = self.times[best[0]][best[1]]
        return [(i, s) for i, t in enumerate(self.times) for s in (0, 1) if t[s] == at and not self.text[i].isspace()
                and abs(i - best[0]) <= 1]

    def _char_at(self, x):
        us = self.us_of(x)
        for i, (ch, (a, b)) in enumerate(zip(self.text, self.times)):
            if not ch.isspace() and a <= us <= b:
                return i
        return None

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.clip:
            return
        self.drag = self._edge_at(e.position().x())
        self.moved = False
        if self.drag is None:
            i = self._char_at(e.position().x())
            self.seek.emit(self.times[i][0] if i is not None else self.us_of(e.position().x()))

    def mouseMoveEvent(self, e):
        x = e.position().x()
        if self.drag:
            us = min(max(self.us_of(x), self.lo), self.hi)
            for i, s in self.drag:
                lo = self.times[i][0] if s == 1 else (self.times[i - 1][0] if i else self.lo)
                hi = self.times[i][1] if s == 0 else (self.times[i + 1][1] if i + 1 < len(self.times) else self.hi)
                self.times[i][s] = min(max(us, lo), hi)
            self.moved = True
            self.update()
        else:
            self.setCursor(Qt.SizeHorCursor if self._edge_at(x) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _e):
        drag, self.drag = self.drag, None
        if drag and self.moved and self.clip:
            self.timesEdited.emit(self.clip["id"], [list(t) for t in self.times])

    def mouseDoubleClickEvent(self, e):
        i = self._char_at(e.position().x())
        if self.clip and i:
            self.cutAt.emit(self.clip["id"], i)


class RegroupDialog(QDialog):
    def __init__(self, parent, some_selected):
        super().__init__(parent)
        self.setWindowTitle(tr("重新斷句"))
        f = QFormLayout(self)
        self.chars = QSpinBox()
        self.chars.setRange(1, 200)
        self.chars.setValue(autosub.LINE_CHARS)
        self.pause = QDoubleSpinBox()
        self.pause.setRange(0.05, 10.0)
        self.pause.setSingleStep(0.1)
        self.pause.setSuffix(" s")
        self.pause.setValue(autosub.LINE_PAUSE_US / US)
        self.scope = QComboBox()
        self.scope.addItem(tr("整條軌道"), False)
        if some_selected:
            self.scope.addItem(tr("選取的句子"), True)
            self.scope.setCurrentIndex(1)
        f.addRow(tr("每句最多字數"), self.chars)
        f.addRow(tr("停頓多久換句"), self.pause)
        f.addRow(tr("範圍"), self.scope)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


class SubtitleList(QWidget):
    seekRequested = Signal(int)              # timeline us
    clipPicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.run = None                      # run(label, fn, *args): one undo step on the open level (MainWindow.apply)
        self.tracks_source = lambda: []      # the open level's tracks (set by the main window)
        self.tracks = []
        self.track_id = None
        self.sig = None
        self.clips = []
        self.pending_row = None              # (clip id, cursor) to edit once the rows are made again
        self.playing_row = -1
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.track = QComboBox()
        self.track.currentIndexChanged.connect(self._track_chosen)
        top.addWidget(self.track, 1)
        regroup = QPushButton(tr("重新斷句…"))
        regroup.clicked.connect(self.ask_regroup)
        top.addWidget(regroup)
        self.sync_btn = QToolButton()
        self.sync_btn.setText(tr("同步外觀"))
        self.sync_btn.setToolTip(tr("把目前這一句的外觀（字體、大小、顏色、外框、陰影、背景、粗體、位置…）套用到其他字幕；文字和時間不變"))
        self.sync_btn.setPopupMode(QToolButton.InstantPopup)
        sm = QMenu(self.sync_btn)
        self.sync_all = sm.addAction(tr("套用到這條軌道所有字幕"), lambda: self.sync_look(self.current_id(), "all"))
        self.sync_sel = sm.addAction(tr("套用到選取的字幕"), lambda: self.sync_look(self.current_id(), "selected"))
        sm.aboutToShow.connect(self._sync_menu)
        self.sync_btn.setMenu(sm)
        top.addWidget(self.sync_btn)
        imp = QPushButton(tr("匯入…"))
        imp.setToolTip(tr("讀入 .srt / .vtt 字幕，放在新的軌道上"))
        imp.clicked.connect(self.import_file)
        top.addWidget(imp)
        exp = QToolButton()
        exp.setText(tr("匯出"))
        exp.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(exp)
        m.addAction("SRT (.srt)…", lambda: self.export_file("srt"))
        m.addAction("WebVTT (.vtt)…", lambda: self.export_file("vtt"))
        exp.setMenu(m)
        top.addWidget(exp)
        lay.addLayout(top)
        find = QHBoxLayout()
        self.find_box = QLineEdit()
        self.find_box.setPlaceholderText(tr("找"))
        self.find_box.returnPressed.connect(self.find_next)
        self.repl = QLineEdit()
        self.repl.setPlaceholderText(tr("取代為"))
        nxt = QPushButton(tr("下一個"))
        nxt.clicked.connect(self.find_next)
        one = QPushButton(tr("取代"))
        one.setToolTip(tr("取代這一句裡的"))
        one.clicked.connect(lambda: self.replace(False))
        every = QPushButton(tr("全部取代"))
        every.clicked.connect(lambda: self.replace(True))
        for w in (self.find_box, self.repl):
            find.addWidget(w, 1)
        for w in (nxt, one, every):
            find.addWidget(w)
        lay.addLayout(find)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("開始"), tr("結束"), tr("文字")])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        self._tint()
        self.delegate = Delegate(self)
        self.table.setItemDelegateForColumn(2, self.delegate)
        self.table.itemSelectionChanged.connect(self._picked)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        lay.addWidget(self.table, 1)
        self.strip = CharStrip()
        self.strip.timesEdited.connect(lambda cid, t: self._run(N_("逐字時間"), subtitles.set_char_times, cid, t))
        self.strip.seek.connect(self.seekRequested.emit)
        self.strip.cutAt.connect(lambda cid, i: self._cut(cid, i))
        lay.addWidget(self.strip)

    def _tint(self):
        """The picked row as every list of the window shows it: the style sheet lays the text colour faintly over the row, but
        over the palette's accent colour here (a light accent made the white words unreadable): that one is made the list's own."""
        pal = self.table.palette()
        pal.setColor(QPalette.Highlight, theme.q("panel"))
        pal.setColor(QPalette.HighlightedText, theme.q("text"))
        self.table.setPalette(pal)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.PaletteChange and hasattr(self, "table"):
            self._tint()

    # -- what is shown --------------------------------------------------------------------------
    def show_level(self, tracks, selected_ids=()):
        """tracks: the open level's; the track shown is one whose line was selected, else the one shown before, else the
        first with text clips."""
        self.tracks = [t for t in tracks if t.get("kind") != "audio" and any(c.get("type") == "text" for c in t["clips"])]
        picked = next((t["id"] for t in self.tracks if any(c["id"] in selected_ids for c in t["clips"] if c.get("type") == "text")), None)
        ids = [t["id"] for t in self.tracks]
        want = picked or (self.track_id if self.track_id in ids else (ids[0] if ids else None))
        self._loading = True
        names = [(t.get("name") or tr("軌道")) + f"  ({len(subtitles.lines(t))})" for t in self.tracks]
        if [self.track.itemText(i) for i in range(self.track.count())] != names or \
                [self.track.itemData(i) for i in range(self.track.count())] != ids:
            self.track.clear()
            for t, name in zip(self.tracks, names):
                self.track.addItem(name, t["id"])
        if want is not None:
            self.track.setCurrentIndex(ids.index(want))
        self._loading = False
        self.track_id = want
        self._fill()

    def _track_chosen(self):
        if not self._loading:
            self.track_id = self.track.currentData()
            self._fill()

    def current_track(self):
        return next((t for t in self.tracks if t["id"] == self.track_id), None)

    def _fill(self):
        t = self.current_track()
        clips = subtitles.lines(t) if t else []
        sig = tuple((c["id"], c["start_us"], c["duration_us"], subtitles.content(c), str(c.get(subtitles.KEY))) for c in clips)
        self.clips = clips
        if sig == self.sig and self.pending_row is None:
            self._show_strip()
            return
        self.sig = sig
        keep = self.current_id()
        self._loading = True
        if self.table.state() == QAbstractItemView.EditingState:
            self.table.setCurrentIndex(self.table.currentIndex())    # (an editor left open on a row that is made again: closed)
        self.table.setRowCount(len(clips))
        for r, c in enumerate(clips):
            for col, text in enumerate((stamp(c["start_us"]), stamp(edit.end(c)), shown(subtitles.content(c)))):
                it = self.table.item(r, col) or QTableWidgetItem()
                it.setText(text)
                it.setData(ID, c["id"])
                flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled | (Qt.ItemIsEditable if col == 2 else Qt.NoItemFlags)
                it.setFlags(flags)
                if self.table.item(r, col) is None:
                    self.table.setItem(r, col, it)
        self.playing_row = -1
        want, cursor = self.pending_row or (keep, None)
        self.pending_row = None
        row = self.row_of(want)
        if row is not None:
            self.table.setCurrentCell(row, 2)
        self._loading = False
        self._show_strip()
        if cursor is not None and row is not None:
            QTimer.singleShot(0, lambda: self._edit_at(row, cursor))

    def _edit_at(self, row, cursor):
        """Edit row with the cursor at cursor (in its words); the view selects all of a new editor's text: undone here."""
        if row >= self.table.rowCount():
            return
        self.table.editItem(self.table.item(row, 2))
        ed = self.editor()
        if ed is not None:
            ed.deselect()
            ed.setCursorPosition(len(shown(unshown(ed.text())[:cursor])))

    def editor(self):
        """The row editor open now, or None."""
        return next((e for e in self.table.findChildren(LineEditor) if e.isVisible() and not getattr(e, "handled", False)), None)

    def row_of(self, cid):
        return next((r for r, c in enumerate(self.clips) if c["id"] == cid), None)

    def current_id(self):
        r = self.table.currentRow()
        return self.clips[r]["id"] if 0 <= r < len(self.clips) else None

    def selected_ids(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.clips[r]["id"] for r in rows if r < len(self.clips)]

    def _show_strip(self):
        r = self.table.currentRow()
        self.strip.show_clip(self.clips[r] if 0 <= r < len(self.clips) else None)

    def _picked(self):
        self._show_strip()
        if self._loading:
            return
        cid = self.current_id()
        if cid:
            self.seekRequested.emit(self.clips[self.table.currentRow()]["start_us"])
            self.clipPicked.emit(cid)

    def set_playhead(self, us):
        self.strip.set_playhead(us)
        row = next((r for r, c in enumerate(self.clips) if c["start_us"] <= us < edit.end(c)), -1)
        if row == self.playing_row:
            return
        for r in (self.playing_row, row):
            if 0 <= r < self.table.rowCount():
                for col in (0, 1):
                    it = self.table.item(r, col)
                    if it:
                        f = it.font()
                        f.setBold(r == row)
                        it.setFont(f)
                        it.setForeground(QColor("#e05555") if r == row else self.palette().text().color())
        self.playing_row = row
        if row >= 0 and self.table.state() != QAbstractItemView.EditingState:
            self.table.scrollToItem(self.table.item(row, 0), QAbstractItemView.EnsureVisible)

    # -- edits ----------------------------------------------------------------------------------
    def _run(self, label, fn, *args):
        if self.run:
            return self.run(label, fn, *args)
        return None

    def words_edited(self, row, text):
        if row < len(self.clips) and unshown(text) != subtitles.content(self.clips[row]):
            cid = self.clips[row]["id"]
            QTimer.singleShot(0, lambda: self._run(N_("修改字幕"), subtitles.set_words, cid, unshown(text)))

    def key_action(self, row, editor, what, arg=None):
        """Enter / Backspace / Delete / ↑ ↓ in a row's editor (after this event: the rows are made again by the edit)."""
        if row >= len(self.clips):
            return
        editor.handled = True
        cid = self.clips[row]["id"]
        text = unshown(editor.text())
        typed = text if text != subtitles.content(self.clips[row]) else None
        cursor = len(unshown(editor.text()[:editor.cursorPosition()]))
        editor.removeEventFilter(self.delegate)          # (its focus going away would hand its words in again)
        self.delegate.closeEditor.emit(editor, QStyledItemDelegate.NoHint)

        def typed_in(level):
            if typed is not None:
                subtitles.set_words(level, cid, typed)

        def later():
            if what == "cut":
                right = self._run(N_("切開字幕"), subtitles.split_at, cid, cursor, typed)
                if right is not None:
                    self._edit_row(right["id"], 0)
            elif what == "back" and row > 0:
                prev = self.clips[row - 1]["id"]
                before = subtitles.content(self.clips[row - 1])
                at = len(before) + len(subtitles.joiner(before, text))

                def op(level):
                    typed_in(level)
                    return subtitles.merge(level, prev, cid)
                if self._run(N_("合併字幕"), op) is not None:
                    self._edit_row(prev, at)
            elif what == "next" and row + 1 < len(self.clips):
                if self._run(N_("合併字幕"), subtitles.merge, cid, self.clips[row + 1]["id"], typed) is not None:
                    self._edit_row(cid, len(text))
            elif what == "go":
                if typed is not None:
                    self._run(N_("修改字幕"), subtitles.set_words, cid, typed)
                r = self.row_of(cid)
                r = min(max((r if r is not None else row) + arg, 0), len(self.clips) - 1)
                if 0 <= r < len(self.clips):
                    self._edit_row(self.clips[r]["id"], cursor)

        QTimer.singleShot(0, later)

    def _edit_row(self, cid, cursor):
        """Edit the row of clip cid (cursor: where, in its words; None: only go to it) once the rows are made again."""
        self.pending_row = (cid, cursor)
        self._fill()

    def _cut(self, cid, i):
        right = self._run(N_("切開字幕"), subtitles.split_at, cid, i)
        if right is not None:
            self._edit_row(right["id"], None)

    def menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        ids = self.selected_ids() or [self.clips[row]["id"]]
        cid = self.clips[row]["id"]
        m = QMenu(self)
        m.addAction(tr("拆成每個詞"), lambda: self._each(ids, "word"))
        m.addAction(tr("拆成每個字"), lambda: self._each(ids, "char"))
        m.addSeparator()
        if len(ids) > 1:
            m.addAction(tr("合併選取的句子"), lambda: self._run(N_("合併字幕"), subtitles.merge_many, ids))
        if row + 1 < len(self.clips):
            m.addAction(tr("和下一句合併"), lambda: self._run(N_("合併字幕"), subtitles.merge, cid, self.clips[row + 1]["id"]))
        m.addSeparator()
        if len(self.clips) > 1:
            m.addAction(tr("用這一句的外觀套用到整條軌道"), lambda: self.sync_look(cid, "all"))
        m.addAction(tr("刪除"), lambda: self._run(N_("刪除字幕"), edit.delete_many, ids))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _sync_menu(self):
        have = self.current_id() is not None
        self.sync_all.setEnabled(have and len(self.clips) > 1)
        self.sync_sel.setEnabled(have and len(self.selected_ids()) > 1)

    def sync_look(self, source_id, scope):
        """字幕 同步外觀: the look of the line source_id on the track's lines (scope "all") or the lines selected ("selected")."""
        ids = [c["id"] for c in self.clips] if scope == "all" else self.selected_ids()
        ids = [i for i in ids if i != source_id]
        if source_id and ids:
            self._run(N_("同步字幕外觀"), edit.sync_text_look, source_id, ids)

    def _each(self, ids, by):
        def each(level):
            out = []
            for cid in ids:
                try:
                    out += subtitles.explode(level, cid, by)
                except edit.EditError:
                    if len(ids) == 1:
                        raise
            if not out:
                raise edit.EditError(tr("這句太短，不能再切"))
            return out
        self._run(N_("拆開字幕"), each)

    def ask_regroup(self):
        t = self.current_track()
        if not t or not self.clips:
            return
        sel = self.selected_ids()
        dlg = RegroupDialog(self, len(sel) > 1)
        got = closedwindows.answer(dlg, lambda d: (d.scope.currentData(), d.chars.value(), round(d.pause.value() * US)))
        if got is None:
            return
        only, chars, pause = got
        self._run(N_("重新斷句"), subtitles.regroup, sel if only else [c["id"] for c in self.clips], chars, pause)

    # -- find / replace -------------------------------------------------------------------------
    def find_next(self):
        needle = self.find_box.text()
        if not needle or not self.clips:
            return
        start = self.table.currentRow()
        n = len(self.clips)
        for k in range(1, n + 1):
            r = (start + k) % n
            at = subtitles.content(self.clips[r]).find(needle)
            if at >= 0:
                self.table.setCurrentCell(r, 2)
                self.table.editItem(self.table.item(r, 2))
                ed = self.editor()
                if ed:
                    ed.setSelection(at, len(needle))
                return
        self.window().statusBar().showMessage(tr("找不到「{find}」").format(find=needle), 3000) if hasattr(self.window(), "statusBar") else None

    def replace(self, every):
        needle = self.find_box.text()
        if not needle:
            return
        ids = [c["id"] for c in self.clips] if every else ([self.current_id()] if self.current_id() else [])
        if ids:
            self._run(N_("取代字幕"), subtitles.replace_all, ids, needle, self.repl.text())

    # -- files ----------------------------------------------------------------------------------
    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("匯入字幕"), "", tr("字幕 (*.srt *.vtt)"))
        if not path:
            return
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                items = autosub.parse_srt(f.read())
        except OSError as exc:
            self.window().statusBar().showMessage(str(exc), 5000)
            return
        name = os.path.splitext(os.path.basename(path))[0]

        def add(level):
            clips = edit.add_subtitles(level, items)
            edit.find(level, clips[0]["id"])[0]["name"] = name
            return clips
        clips = self._run(N_("匯入字幕"), add)
        if clips:
            self.show_level(self.tracks_source(), {clips[0]["id"]})

    def export_file(self, kind):
        t = self.current_track()
        if not t:
            return
        items = subtitles.items(t)
        if not items:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("匯出字幕"), (t.get("name") or tr("字幕")) + "." + kind,
                                              "SRT (*.srt)" if kind == "srt" else "WebVTT (*.vtt)")
        if not path:
            return
        if not path.lower().endswith("." + kind):
            path += "." + kind
        with open(path, "w", encoding="utf-8") as f:
            f.write(autosub.to_srt(items) if kind == "srt" else autosub.to_vtt(items))
        self.window().statusBar().showMessage(tr("已匯出 {path}").format(path=path), 4000)
