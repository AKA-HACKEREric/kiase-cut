"""The 按鍵行為 page of the settings (the map: kiasecut/mousemap.py): a mouse drawn with its buttons - click one (or its
name beside it, or press it on the drawing) to see what it does - a table of the bindings (區域 | 修飾鍵 | 動作 | 行為;
the modifier keys as key caps, a red mark on two rows that say different things for the same press), the set in use at
the top (KiaseCut 預設, the other programs', the user's own; ⋯: 另存為新組, 複製, 重新命名, 刪除, 匯入, 匯出) with
還原預設, and 按這裡測試: a press, a click, a double click or the wheel there says which binding fires in the area chosen.

A built-in set cannot be changed: the first change asks for the name of a set of one's own made from it. Nothing is
written until the settings' OK (`commit`), as on the 快速鍵 page."""
import copy
import os

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen, QShortcut, QTransform
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from .. import mousemap, shortcuts, theme
from ..i18n import N_, tr
from . import mousebind

ALL_BUTTONS = None                    # (the drawing's "全部": every button's rows)
COLUMNS = ("", N_("區域"), N_("按鍵"), N_("修飾鍵"), N_("動作"), N_("行為"))
MARK, AREA, BUTTON, MODS, GESTURE, ACTION = range(6)


# --- the drawing ------------------------------------------------------------------------------------------
class MouseView(QWidget):
    """A mouse seen from above, its buttons and their names beside it; picked(button id or None: all)."""
    picked = Signal(object)
    mouse_raw = True                  # (按鍵行為's watcher leaves its presses alone: a side button is itself here)

    def __init__(self):
        super().__init__()
        self.selected = ALL_BUTTONS
        self.lit = None                   # (the button just tried in 按這裡測試: drawn as picked, the list stays as it is)
        self.counts = {}
        self.hover = None
        self.setMouseTracking(True)
        self.setMinimumSize(300, 190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_counts(self, counts):
        self.counts = dict(counts)
        self.update()

    def set_selected(self, button):
        self.selected = button
        self.lit = None
        self.update()

    def set_lit(self, button):
        self.lit = button
        self.update()

    # the mouse is drawn in a 100 x 160 box, scaled into the left of the widget
    def _k(self):
        return min((self.height() - 12) / 160.0, 1.2)

    def _map(self, path):
        k = self._k()
        return QTransform().translate(16, 6).scale(k, k).map(path)

    def shapes(self):
        """{button: its path on the widget}, and the body's."""
        body = QPainterPath()
        body.addRoundedRect(QRectF(10, 4, 80, 152), 40, 46)
        top = QPainterPath()
        top.addRect(QRectF(0, 0, 100, 62))
        left = QPainterPath()
        left.addRect(QRectF(0, 0, 49, 62))
        right = QPainterPath()
        right.addRect(QRectF(51, 0, 49, 62))
        wheel = QPainterPath()
        wheel.addRoundedRect(QRectF(43, 16, 14, 30), 7, 7)
        arrows = QPainterPath()                            # (the wheel turned: arrows over it)
        arrows.addRect(QRectF(43, 4, 14, 11))
        fwd = QPainterPath()
        fwd.addRoundedRect(QRectF(5, 70, 9, 20), 3, 3)
        back = QPainterPath()
        back.addRoundedRect(QRectF(5, 94, 9, 20), 3, 3)
        out = {"left": body.intersected(left).subtracted(wheel), "right": body.intersected(right).subtracted(wheel),
               "middle": wheel, "wheel": arrows, "forward": fwd, "back": back}
        return {k: self._map(v) for k, v in out.items()}, self._map(body)

    def legend(self):
        """[(button or None, its row's rect)]: the names beside the mouse, 全部 first."""
        x = 16 + 100 * self._k() + 26
        rows = [ALL_BUTTONS] + list(mousemap.BUTTON_IDS)
        h = min(24.0, (self.height() - 8) / len(rows))
        return [(b, QRectF(x, 4 + i * h, max(80.0, self.width() - x - 4), h)) for i, b in enumerate(rows)]

    def _at(self, pos):
        for b, r in self.legend():
            if r.contains(pos):
                return b, True
        shapes, body = self.shapes()
        for b in ("wheel", "middle", "forward", "back", "left", "right"):
            if shapes[b].contains(pos):
                return b, True
        return None, body.contains(pos)

    def mouseMoveEvent(self, e):
        b, hit = self._at(e.position())
        hover = b if hit else "-"
        if hover != self.hover:
            self.hover = hover
            self.setCursor(Qt.PointingHandCursor if hit else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self.hover = "-"
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        real = mousebind.button_name(e.button())
        b, hit = self._at(e.position())
        if real not in (None, "left") and self.shapes()[1].contains(e.position()):
            b, hit = real, True                            # (a real button pressed on the drawing: that one)
        if hit:
            self.set_selected(b)
            self.picked.emit(b)

    def wheelEvent(self, e):
        if self.shapes()[1].contains(e.position()):
            self.set_selected("wheel")
            self.picked.emit("wheel")
        e.accept()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        shapes, body = self.shapes()
        accent, frame, text, muted = theme.q("accent"), theme.q("frame"), theme.q("text"), theme.q("text_muted")
        p.setPen(QPen(frame, 1.5))
        p.setBrush(theme.q("raised"))
        p.drawPath(body)
        for b in ("left", "right", "middle", "forward", "back", "wheel"):
            on = self.selected == b or self.lit == b
            lit = self.hover == b
            fill = QColor(accent) if on else theme.q("panel_alt") if b != "wheel" else QColor(0, 0, 0, 0)
            if lit and not on:
                fill = theme.q("frame")
            if b == "wheel":
                if on or lit:
                    p.setBrush(QColor(accent) if on else theme.q("frame"))
                    p.setPen(Qt.NoPen)
                    p.drawPath(shapes[b])
                self._arrows(p, shapes[b].boundingRect(), text if on else muted)
                continue
            p.setBrush(fill)
            p.setPen(QPen(frame, 1.2))
            p.drawPath(shapes[b])
        p.setPen(QPen(frame, 1.2))                         # (the line between the two buttons)
        k = self._k()
        p.drawLine(QPointF(16 + 50 * k, 6 + 4 * k), QPointF(16 + 50 * k, 6 + 62 * k))
        f = QFont(self.font())
        for b, r in self.legend():
            on = self.selected == b
            if on or self.hover == b:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(accent) if on else theme.q("panel_alt"))
                p.drawRoundedRect(r.adjusted(0, 1, 0, -1), 4, 4)
            f.setBold(on)
            p.setFont(f)
            p.setPen(text if on else muted if not self.counts.get(b) and b is not ALL_BUTTONS else text)
            name = tr("全部") if b is ALL_BUTTONS else mousemap.button_text(b)
            n = sum(self.counts.values()) if b is ALL_BUTTONS else self.counts.get(b, 0)
            p.drawText(r.adjusted(8, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, name)
            p.drawText(r.adjusted(8, 0, -8, 0), Qt.AlignVCenter | Qt.AlignRight, str(n) if n else "")
        p.end()

    @staticmethod
    def _arrows(p, r, colour):
        p.setPen(QPen(colour, 1.4))
        cx = r.center().x()
        for y, d in ((r.top() + 1, 1), (r.bottom() - 1, -1)):
            p.drawLine(QPointF(cx - 3, y + 3 * d), QPointF(cx, y))
            p.drawLine(QPointF(cx + 3, y + 3 * d), QPointF(cx, y))


# --- the modifier keys as key caps ------------------------------------------------------------------------
class KeyCaps(QWidget):
    changed = Signal(frozenset)

    def __init__(self, mods):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(3)
        self.caps = {}
        for m, name in mousemap.MODS:
            cap = QToolButton()
            cap.setText(name)
            cap.setCheckable(True)
            cap.setChecked(m in mods)
            cap.setFocusPolicy(Qt.NoFocus)
            cap.toggled.connect(self._toggled)
            self.caps[m] = cap
            lay.addWidget(cap)
        lay.addStretch(1)
        self.setStyleSheet(          # (one sheet for the row, not one on each cap: a sheet on a widget costs a re-style)
            "QToolButton, QToolButton:!checked { border: 1px solid %s; border-bottom-width: 2px; border-radius: 4px;"
            " padding: 0 4px; color: %s; background: transparent; }"
            "QToolButton:checked { background: %s; color: %s; border-color: %s; }"
            % (theme.css("frame"), theme.css("text_faint"), theme.css("panel_alt"), theme.css("text"), theme.css("handle")))

    def mods(self):
        return frozenset(m for m, cap in self.caps.items() if cap.isChecked())

    def _toggled(self, _on):
        self.changed.emit(self.mods())


# --- a command to run --------------------------------------------------------------------------------------
class CommandPicker(QDialog):
    def __init__(self, parent, current=None):
        super().__init__(parent)
        self.setWindowTitle(tr("執行快速鍵指令"))
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜尋命令或按鍵"))
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        for cmd in shortcuts.COMMANDS:
            keys = shortcuts.text(cmd.id)
            item = QListWidgetItem(f"{tr(cmd.group)} ▸ {tr(cmd.label)}" + (f"    {keys}" if keys else ""))
            item.setData(Qt.UserRole, cmd.id)
            self.list.addItem(item)
            if cmd.id == current:
                self.list.setCurrentItem(item)
        self.search.textChanged.connect(self._filter)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.search)
        lay.addWidget(self.list, 1)
        lay.addWidget(buttons)
        self.resize(460, 480)

    def _filter(self, text):
        text = text.strip().casefold()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(text) and text not in item.text().casefold())

    def chosen(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item is not None and not item.isHidden() else None


# --- 按這裡測試 ---------------------------------------------------------------------------------------------
class TestPad(QFrame):
    """Press a button (keys held), click, double click or turn the wheel here: `tried(button, mods, gesture)`."""
    tried = Signal(str, frozenset, str)
    mouse_raw = True                  # (the watcher leaves its presses alone)

    def __init__(self):
        super().__init__()
        self.setObjectName("mouseTestPad")
        self.setStyleSheet("QFrame#mouseTestPad { border: 1px dashed %s; border-radius: 6px; }" % theme.css("handle"))
        self.setMinimumHeight(56)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.label = QLabel(tr("按這裡測試"), self)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setWordWrap(True)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay = QVBoxLayout(self)
        lay.addWidget(self.label)
        self.press = None

    def say(self, text):
        self.label.setText(text)

    def _send(self, e, gesture):
        b = mousebind.button_name(e.button())
        if b is not None:
            self.tried.emit(b, mousebind.mods_of(e.modifiers()), gesture)

    def mousePressEvent(self, e):
        self.press = e.position()
        self._send(e, "drag")
        e.accept()

    def mouseReleaseEvent(self, e):
        if self.press is not None and (e.position() - self.press).manhattanLength() < 4:
            self._send(e, "click")
        self.press = None
        e.accept()

    def mouseDoubleClickEvent(self, e):
        self.press = None
        self._send(e, "double")
        e.accept()

    def wheelEvent(self, e):
        self.tried.emit("wheel", mousebind.mods_of(e.modifiers()), "wheel")
        e.accept()

    def contextMenuEvent(self, e):
        e.accept()


# --- picking rows through the cells' widgets ---------------------------------------------------------------
class RowPicker(QObject):
    """A press on a cell's widget (a box, a key cap) picks its row as a press on the row would: Ctrl+click adds or
    takes it away, Shift+click picks from the last one to it (the widget then does nothing), a plain click picks
    only it (and the widget opens as before), a right click on a row not picked picks only it."""

    def __init__(self, table, menu):
        super().__init__(table)
        self.table = table
        self.menu = menu

    def eventFilter(self, obj, e):
        if e.type() == QEvent.ContextMenu and obj.property("row") is not None:
            self.menu(self.table.viewport().mapFromGlobal(e.globalPos()))
            return True
        if e.type() != QEvent.MouseButtonPress:
            return False
        r = obj.property("row")
        if r is None:
            return False
        table, model = self.table, self.table.selectionModel()
        index = table.model().index(r, 0)
        mods = e.modifiers()
        rows_ = QItemSelectionModel.Rows
        table.setFocus(Qt.MouseFocusReason)           # (Ctrl+C / Ctrl+V then go to the table)
        if e.button() == Qt.RightButton:
            if r not in picked_rows(table):
                model.setCurrentIndex(index, QItemSelectionModel.ClearAndSelect | rows_)
            return False
        if e.button() != Qt.LeftButton:
            return False
        if mods & Qt.ShiftModifier:
            start = table.currentRow() if table.currentRow() >= 0 else r
            span = QItemSelection(table.model().index(min(start, r), 0),
                                  table.model().index(max(start, r), table.columnCount() - 1))
            model.select(span, QItemSelectionModel.ClearAndSelect | rows_)
            model.setCurrentIndex(index, QItemSelectionModel.NoUpdate)
            return True
        if mods & Qt.ControlModifier:
            how = QItemSelectionModel.Deselect if r in picked_rows(table) else QItemSelectionModel.Select
            model.select(QItemSelection(index, table.model().index(r, table.columnCount() - 1)), how | rows_)
            model.setCurrentIndex(index, QItemSelectionModel.NoUpdate)
            return True
        if r not in picked_rows(table) or len(picked_rows(table)) > 1:
            model.setCurrentIndex(index, QItemSelectionModel.ClearAndSelect | rows_)
        return False


def picked_rows(table):
    return sorted({i.row() for i in table.selectionModel().selectedRows()})


# --- the page -----------------------------------------------------------------------------------------------
class MouseEditor(QWidget):
    def __init__(self, root_dir, store, fallback=mousemap.BUILTIN, areas=None):
        """fallback: the set in use while none was ever chosen (KiaseDesign: Lunacy's). areas: the only areas shown and
        offered (another program's own: KiaseDesign has no timeline); None: all."""
        super().__init__()
        self.store = store
        self.where, self.sets, self.broken, self.on_disk, self.active = load_sets(root_dir, store, fallback)
        self.loaded, self.fallback = self.active, fallback    # (the set in use as the page was made: commit)
        self.areas = [(a, n) for a, n in mousemap.AREAS if areas is None or a in areas]
        self.button = ALL_BUTTONS
        self.shown = []                               # the indexes of the rows in the table, top to bottom
        self._todo = []                               # (row of the table, index of the binding) not given their boxes yet
        self._filler = QTimer(self)
        self._filler.setSingleShot(True)
        self._filler.timeout.connect(self._fill_more)
        self.pressed_found = False                    # (按這裡測試: the press had a drag binding)

        self.set_box = QPushButton()
        self.set_box.setMenu(QMenu(self.set_box))
        self.set_box.menu().aboutToShow.connect(self._fill_sets)
        more = QToolButton()
        more.setText("⋯")
        more.setPopupMode(QToolButton.InstantPopup)
        more.setMenu(QMenu(more))
        self.more_menu = more.menu()
        for entry in ((tr("另存為新組…"), self.save_as), (tr("複製"), self.duplicate), (tr("重新命名…"), self.rename),
                      (tr("刪除"), self.delete), None, (tr("匯入…"), self.import_file), (tr("匯出…"), self.export_file)):
            if entry is None:
                self.more_menu.addSeparator()
            else:
                self.more_menu.addAction(entry[0]).triggered.connect(lambda _=False, fn=entry[1]: fn())
        self.more_menu.aboutToShow.connect(self._enable_set_actions)
        self.reset_btn = QPushButton(tr("還原預設"))
        self.reset_btn.clicked.connect(lambda: self.use(mousemap.BUILTIN))

        self.mouse = MouseView()
        self.mouse.picked.connect(self.pick_button)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([tr(c) if c else "" for c in COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.picker = RowPicker(self.table, self._row_menu)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        for keys, fn in ((QKeySequence.Copy, self.copy_rows), (QKeySequence.Paste, self.paste_rows)):
            QShortcut(keys, self.table, fn, context=Qt.WidgetWithChildrenShortcut)
        head = self.table.horizontalHeader()
        for col in range(len(COLUMNS)):
            head.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(ACTION, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._enable_buttons)
        self.add_btn = QPushButton(tr("新增"))
        self.add_btn.clicked.connect(self.add_row)
        self.remove_btn = QPushButton(tr("移除"))
        self.remove_btn.clicked.connect(self.remove_row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: %s;" % theme.css("text_muted"))
        self.test_area = QComboBox()
        for a, name in self.areas:
            self.test_area.addItem(tr(name), a)
        self.test_area.setCurrentIndex(max(0, self.test_area.findData("timeline" if areas is None else "preview")))
        self.pad = TestPad()
        self.pad.tried.connect(self._tried)

        top = QHBoxLayout()
        top.addWidget(self.set_box, 1)
        top.addWidget(more)
        top.addWidget(self.reset_btn)
        side = QVBoxLayout()
        side.addWidget(self.add_btn)
        side.addWidget(self.remove_btn)
        side.addStretch(1)
        middle = QHBoxLayout()
        middle.addWidget(self.table, 1)
        middle.addLayout(side)
        test = QHBoxLayout()
        test.addWidget(self.test_area)
        test.addWidget(self.pad, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.mouse)
        lay.addLayout(middle, 1)
        lay.addWidget(self.status)
        lay.addLayout(test)
        self._show_set()

    # --- the sets ---------------------------------------------------------------------------------------------
    def rows(self):
        """The bindings of the set in use (a list that is edited; a built-in set's: a copy)."""
        return mousemap.preset_rows(self.active) if mousemap.built_in(self.active) else self.sets[self.active[5:]]

    def title_now(self):
        return mousemap.title(self.active)

    def _fill_sets(self):
        menu = self.set_box.menu()
        menu.clear()
        names = sorted(self.sets, key=str.casefold)
        for key in [mousemap.BUILTIN] + list(mousemap.PRESET_KEYS) + [mousemap.user_key(n) for n in names]:
            if key == mousemap.PRESET_KEYS[0] or names and key == mousemap.user_key(names[0]):
                menu.addSeparator()
            act = menu.addAction(mousemap.title(key))
            act.setCheckable(True)
            act.setChecked(key == self.active)
            act.triggered.connect(lambda _=False, key=key: self.use(key))

    def _enable_set_actions(self):
        user = not mousemap.built_in(self.active)
        for act in self.more_menu.actions():
            if act.text() in (tr("複製"), tr("重新命名…"), tr("刪除")):
                act.setEnabled(user)

    def use(self, key):
        self.active = key
        self._show_set()

    def _show_set(self):
        self.set_box.setText(self.title_now())
        self.status.setText("")
        self._refresh()

    def _free(self, base):
        return mousemap.free_name(self.sets, base)

    def _ask_name(self, title_, default):
        """The name of a new set of the user's, or None. A hook for the tests."""
        while True:
            name, ok = QInputDialog.getText(self, title_, tr("組的名稱"), text=default)
            if not ok:
                return None
            try:
                name = mousemap.clean_name(name)
            except ValueError as exc:
                QMessageBox.warning(self, title_, str(exc))
                continue
            if name in self.sets:
                QMessageBox.warning(self, title_, tr("已經有叫「{new}」的組").format(new=name))
                default = self._free(name)
                continue
            return name

    def _new_set(self, name, rows):
        self.sets[name] = list(rows)
        self.active = mousemap.user_key(name)
        self._show_set()

    def save_as(self):
        name = self._ask_name(tr("另存為新組"), self._free(self.title_now()))
        if name:
            self._new_set(name, self.rows())

    def duplicate(self):
        name = self._ask_name(tr("複製"), self._free(self.title_now()))
        if name:
            self._new_set(name, self.rows())

    def rename(self):
        if mousemap.built_in(self.active):
            return
        old = self.active[5:]
        name = self._ask_name(tr("重新命名"), old)
        if name:
            self.sets[name] = self.sets.pop(old)
            self.active = mousemap.user_key(name)
            self._show_set()

    def delete(self):
        if mousemap.built_in(self.active):
            return
        name = self.active[5:]
        if QMessageBox.question(self, tr("刪除"), tr("刪除「{name}」？").format(name=name)) != QMessageBox.Yes:
            return
        del self.sets[name]
        self.active = mousemap.BUILTIN
        self._show_set()

    def import_file(self, path=None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr("匯入按鍵行為檔"), "", "KiaseCut mouse (*.json)")
        if not path:
            return
        try:
            data = mousemap._load(path)
            rows, notes = mousemap.parse(data)
            name = self._free(mousemap.clean_name(str(data.get("name") or os.path.splitext(os.path.basename(path))[0])))
        except ValueError as exc:
            QMessageBox.warning(self, tr("匯入按鍵行為檔"), str(exc))
            return
        self._new_set(name, rows)
        if notes:
            self.status.setText("\n".join(notes))

    def export_file(self, path=None):
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, tr("匯出按鍵行為檔"), self.title_now() + mousemap.EXT,
                                                  "KiaseCut mouse (*.json)")
        if not path:
            return
        try:
            mousemap.export_to(path, self.title_now(), self.rows())
        except OSError as exc:
            QMessageBox.warning(self, tr("匯出按鍵行為檔"), str(exc))

    def _writable(self):
        """Whether the rows can be changed: a built-in set makes a set of the user's first."""
        if not mousemap.built_in(self.active):
            return True
        base = tr("我的按鍵行為") if self.active == mousemap.BUILTIN else tr("我的 {name}").format(name=self.title_now())
        name = self._ask_name(tr("另存為新組"), self._free(base))
        if not name:
            self._refresh()                          # (the cell that was changed shows the set's value again)
            return False
        self._new_set(name, self.rows())
        return True

    # --- the table ----------------------------------------------------------------------------------------------
    def pick_button(self, button):
        self.button = button
        self.mouse.set_selected(button)
        self._refresh()

    def _refresh(self):
        rows = self.rows()
        here = {a for a, _n in self.areas}
        counts = {}
        for b in rows:
            if b.area in here:
                counts[b.button] = counts.get(b.button, 0) + 1
        self.mouse.set_counts(counts)
        clash = mousemap.conflicts(rows)
        self.shown = [i for i, b in enumerate(rows) if (self.button is ALL_BUTTONS or b.button == self.button) and b.area in here]
        sel = self.table.currentRow()
        picked = picked_rows(self.table)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.shown))
        # The boxes of a row cost some 20 ms to make (148 combo boxes and 37 rows of key caps took a second): the rows in
        # view are made now, the others a few at a time while the program is idle (`fill_all`: now).
        for r, i in enumerate(self.shown):
            mark = QTableWidgetItem("●" if i in clash else "")
            mark.setForeground(theme.q("danger"))
            mark.setToolTip(tr("和另一行的區域、按鍵、修飾鍵、動作都一樣") if i in clash else "")
            self.table.setItem(r, MARK, mark)
        self._todo = [(r, i) for r, i in enumerate(self.shown)]
        self._clash = clash
        self._fill_more(first=True)
        self.table.setColumnHidden(BUTTON, self.button is not ALL_BUTTONS)
        if 0 <= sel < len(self.shown):
            self.table.selectRow(sel)
        if len(picked) > 1:
            self._pick_rows([r for r in picked if r < len(self.shown)])
        self.reset_btn.setEnabled(self.active != mousemap.BUILTIN)
        self._enable_buttons()

    def _fill_more(self, first=False):
        """Give the next rows their boxes: the ones in view (and a few more) when `first`, else a few, and the rest later."""
        if first:
            high = max(self.table.rowHeight(0) if self.table.rowCount() else 0, 24)
            count = max(10, self.table.viewport().height() // high + 3)
        else:
            count = 6
        todo, self._todo = self._todo[:count], self._todo[count:]
        rows = self.rows()
        for r, i in todo:
            if i < len(rows):
                self._fill_row(r, i, rows[i], i in self._clash)
        if self._todo:
            self._filler.start(0)

    def fill_all(self):
        """Give every row its boxes now (they are made a few at a time while the program is idle)."""
        self._filler.stop()
        while self._todo:
            self._fill_more()
            self._filler.stop()

    def _fill_row(self, r, i, b, clash):
        area = self._combo([(a, tr(n)) for a, n in self.areas], b.area)
        area.activated.connect(lambda _n, i=i, w=area: self.change(i, area=w.currentData()))
        self.table.setCellWidget(r, AREA, area)
        button = self._combo([(x, tr(n)) for x, n in mousemap.BUTTONS], b.button)
        button.activated.connect(lambda _n, i=i, w=button: self.change(i, button=w.currentData()))
        self.table.setCellWidget(r, BUTTON, button)
        caps = KeyCaps(b.mods)
        caps.changed.connect(lambda mods, i=i: self.change(i, mods=mods))
        self.table.setCellWidget(r, MODS, caps)
        gesture = self._combo([(g, mousemap.gesture_text(g)) for g in mousemap.gestures_of(b.button)], b.gesture)
        gesture.activated.connect(lambda _n, i=i, w=gesture: self.change(i, gesture=w.currentData()))
        self.table.setCellWidget(r, GESTURE, gesture)
        action = self._combo(self.action_choices(b), b.action)
        action.activated.connect(lambda _n, i=i, w=action: self._action_picked(i, w.currentData()))
        self.table.setCellWidget(r, ACTION, action)
        for w in (area, button, gesture, action):
            w.setFocusPolicy(Qt.TabFocus)             # (a click: the RowPicker picks the row, not the focus)
        for w in (area, button, caps, gesture, action, *caps.caps.values()):
            w.setProperty("row", r)
            w.installEventFilter(self.picker)

    @staticmethod
    def _combo(choices, current):
        box = QComboBox()
        for value, text in choices:
            box.addItem(text, value)
        box.setCurrentIndex(max(0, box.findData(current)))
        return box

    @staticmethod
    def action_choices(b):
        """[(action, words)] fit for binding b's area, button and gesture (its own action always among them)."""
        out = [(a, tr(ACTIONS_WORDS[a])) for a in mousemap.ACTIONS if mousemap.can(b.area, a, b.gesture)
               or b.area == "all" and b.gesture in mousemap.ACTIONS[a][1]]
        out.append((mousemap.NONE, tr(mousemap.NONE_TEXT)))
        if b.gesture == "drag" and b.button in mousemap.PRESS_BUTTONS:
            out += [(mousemap.REMAP + x, mousemap.action_text(mousemap.REMAP + x)) for x in mousemap.PRESS_BUTTONS if x != b.button]
        if b.action.startswith(mousemap.COMMAND):
            out.append((b.action, mousemap.action_text(b.action)))
        out.append((mousemap.COMMAND, tr("執行快速鍵指令…")))
        if b.action not in [v for v, _t in out]:
            out.insert(0, (b.action, mousemap.action_text(b.action)))
        return out

    def _action_picked(self, i, action):
        if action == mousemap.COMMAND:
            current = self.rows()[i].action
            cid = self._pick_command(current[len(mousemap.COMMAND):] if current.startswith(mousemap.COMMAND) else None)
            if not cid:
                self._refresh()
                return
            action = mousemap.COMMAND + cid
        self.change(i, action=action)

    def _pick_command(self, current):
        """The id of a command to run, or None. A hook for the tests."""
        dlg = CommandPicker(self, current)
        return dlg.chosen() if dlg.exec() == QDialog.Accepted else None

    def change(self, i, **parts):
        """Change row i (area, button, mods, gesture, action): an action that no longer fits becomes 不做事."""
        old = self.rows()[i]
        if not self._writable():
            return
        b = old._replace(**parts)
        if b.gesture not in mousemap.gestures_of(b.button):
            b = b._replace(gesture=mousemap.gestures_of(b.button)[0])
        if not mousemap.valid(b) or b.action in mousemap.ACTIONS and not (
                mousemap.can(b.area, b.action, b.gesture) or b.area == "all"):
            b = b._replace(action=mousemap.NONE)
        self.rows()[i] = b
        self._refresh()

    def add_row(self):
        if not self._writable():
            return
        button = self.button or "middle"
        self.rows().append(mousemap.Binding("all", button, frozenset(), mousemap.gestures_of(button)[0], mousemap.NONE))
        self._refresh()
        self.table.selectRow(len(self.shown) - 1)

    def remove_row(self):
        picked = self.picked() or [r for r in [self.table.currentRow()] if 0 <= r < len(self.shown)]
        if not picked or not self._writable():
            return
        for i in sorted((self.shown[r] for r in picked), reverse=True):
            del self.rows()[i]
        self.table.clearSelection()
        self._refresh()

    # --- 複製／貼上 -----------------------------------------------------------------------------------------------
    clip = []                                         # (the rows copied: kept while the program runs)

    def picked(self):
        """The rows picked in the table (their places in the table)."""
        return [r for r in picked_rows(self.table) if r < len(self.shown)]

    def _pick_rows(self, rows_):
        model = self.table.selectionModel()
        sel = QItemSelection()
        for r in rows_:
            sel.select(self.table.model().index(r, 0), self.table.model().index(r, self.table.columnCount() - 1))
        model.select(sel, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    def copy_rows(self):
        rows = self.rows()
        got = [rows[self.shown[r]] for r in self.picked()]
        if got:
            MouseEditor.clip = got

    @staticmethod
    def moved(b, button):
        """Binding b on another button: area, keys, gesture and action kept where they fit that button (a gesture it
        does not have becomes its first one, an action that no longer fits becomes 不做事)."""
        if button is ALL_BUTTONS or button == b.button:
            return b
        b = b._replace(button=button)
        if b.gesture not in mousemap.gestures_of(button):
            b = b._replace(gesture=mousemap.gestures_of(button)[0])
        if not mousemap.valid(b) or b.action in mousemap.ACTIONS and not (
                mousemap.can(b.area, b.action, b.gesture) or b.area == "all"):
            b = b._replace(action=mousemap.NONE)
        return b

    def paste_rows(self, button=None):
        """Add the rows copied onto `button` (None: the button picked on the drawing; with 全部 each keeps its own)."""
        if not MouseEditor.clip or not self._writable():
            return
        target = self.button if button is None else button
        new = [self.moved(b, target) for b in MouseEditor.clip]
        rows = self.rows()
        start = len(rows)
        rows.extend(new)
        if target is not ALL_BUTTONS and target != self.button:
            self.pick_button(target)
        else:
            self._refresh()
        self._pick_rows([r for r, i in enumerate(self.shown) if i >= start])

    def _row_menu(self, pos):
        menu = QMenu(self)
        copy_act = menu.addAction(tr("複製"))
        copy_act.setShortcut(QKeySequence.Copy)
        copy_act.setEnabled(bool(self.picked()))
        copy_act.triggered.connect(self.copy_rows)
        paste_act = menu.addAction(tr("貼上"))
        paste_act.setShortcut(QKeySequence.Paste)
        paste_act.setEnabled(bool(MouseEditor.clip))
        paste_act.triggered.connect(lambda: self.paste_rows())
        to = menu.addMenu(tr("貼上到"))
        to.setEnabled(bool(MouseEditor.clip))
        for b in mousemap.BUTTON_IDS:
            to.addAction(mousemap.button_text(b)).triggered.connect(lambda _=False, b=b: self.paste_rows(b))
        menu.addSeparator()
        remove = menu.addAction(tr("移除"))
        remove.setEnabled(bool(self.picked()))
        remove.triggered.connect(self.remove_row)
        self.row_menu = menu                          # (for the tests)
        menu.popup(self.table.viewport().mapToGlobal(pos))

    def _enable_buttons(self):
        self.remove_btn.setEnabled(bool(self.picked()) or 0 <= self.table.currentRow() < len(self.shown))

    # --- 按這裡測試 ----------------------------------------------------------------------------------------------
    def _tried(self, button, mods, gesture):
        area = self.test_area.currentData()
        keys = "+".join(([mousemap.mods_text(mods)] if mods else []) + [mousemap.button_text(button)])
        rows = self.rows()
        found = mousemap.candidates(rows, area, button, mods, gesture)
        self.mouse.set_lit(button)                         # (the button tried, in the accent, at once: set or not)
        if gesture == "drag":
            self.pressed_found = bool(found)
            if not found:                                  # (a press with nothing for a drag: the click's, if any)
                return
        elif gesture == "click" and not found and self.pressed_found:
            return                                         # (the drag's binding stays said)
        if not found:
            self.pad.say(tr("{keys} {gesture}：沒有設定，照原本的做法").format(keys=keys, gesture=mousemap.gesture_text(gesture)))
            return
        self.pad.say(mousemap.describe(found[0]))
        self.show_row(next((i for i, b in enumerate(rows) if b is found[0]), None))

    def show_row(self, i):
        """Pick row i of the set in use in the table and scroll to it (the list shows all the buttons' if it showed another's)."""
        if i is None:
            return
        if i not in self.shown:
            lit = self.mouse.lit
            self.pick_button(ALL_BUTTONS)
            self.mouse.set_lit(lit)
        r = self.shown.index(i)
        self.table.selectRow(r)
        self.table.scrollTo(self.table.model().index(r, ACTION))

    # --- OK -----------------------------------------------------------------------------------------------------
    def commit(self):
        """Write the sets, remember the one in use, and use it."""
        try:
            write_sets(self.where, self.sets, self.on_disk)
            self.on_disk = set(self.sets)                # (a second 套用 removes only what is on disk then)
        except OSError as exc:
            QMessageBox.warning(self, tr("按鍵行為"), str(exc))
        if self.active != self.loaded or self.fallback == mousemap.BUILTIN or self.store.value(mousemap.SETTING) is not None:
            self.store.setValue(mousemap.SETTING, self.active)     # (another program's fallback, never chosen and still it: stays "never chosen")
            self.loaded = self.active
        mousemap.state.set(self.active, copy.copy(self.rows()))


def load_sets(root_dir, store, fallback=mousemap.BUILTIN):
    """The page's start: (its folder, {name: rows} of the user's sets, {name: why it cannot be read}, the names on disk, the
    set in use - fallback while none was ever chosen)."""
    where = mousemap.folder_in(root_dir) if root_dir else ""
    sets, broken = {}, {}
    on_disk = set(mousemap.list_user(where)) if where else set()
    for name in on_disk:
        try:
            sets[name], _ = mousemap.read(where, name)
        except (ValueError, OSError) as exc:
            broken[name] = str(exc)
    on_disk -= set(broken)
    key = str(store.value(mousemap.SETTING, fallback) or fallback)
    active = key if mousemap.built_in(key) or key[5:] in sets else mousemap.BUILTIN
    return where, sets, broken, on_disk, active


def write_sets(where, sets, on_disk):
    """The user's sets into the folder `where` (those gone from on_disk removed); OSError when it cannot."""
    if where:
        for name in on_disk - set(sets):
            mousemap.remove(where, name)
        for name, rows in sets.items():
            mousemap.write(where, name, rows)


def commit_unopened(root_dir, store):
    """確定 / 套用 with the page never made: nothing on it was changed, so nothing is written. (It wrote every set again as
    read: rows this version does not know - a newer one's command, an area - were dropped from the files, and a set in
    use whose file could not be read was replaced by KiaseCut 預設 for good; and KiaseDesign, whose
    set is Lunacy's until one is chosen, was given KiaseCut 預設 by a 確定 that changed nothing.)"""


ACTIONS_WORDS = {a: words for a, (words, _g) in mousemap.ACTIONS.items()}
