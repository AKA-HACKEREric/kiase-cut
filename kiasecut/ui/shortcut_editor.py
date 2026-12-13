"""The 快速鍵 page of the settings: Premiere's Keyboard Shortcuts. A set (the built-in 預設, or one of the
user's own: keysets.py) at the top, a searchable list of every command by group with its keys, and
for the command picked the keys it has, 新增快速鍵 (click it, press the keys), 移除 and 還原為預設.
A key another command of the same place already uses is asked about: take it from that one, or
leave it. The built-in set cannot be changed: the first change asks for the name of a set of one's
own to make from it.

Nothing is written until the settings' OK (`commit`): the sets, the one in use (remembered in the
settings) and the keys in the running program (shortcuts.set_changes)."""
import copy
import os

from PySide6.QtCore import QEvent, QMimeData, Qt, Signal
from PySide6.QtGui import QFont, QKeySequence
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPushButton, QSplitter, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import keysets, shortcuts
from ..i18n import N_, tr
from . import appevents
from .keyboard_view import _FLAGS, MIME_PREFIX, KeyboardView

MODIFIER_KEYS = (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr, Qt.Key_CapsLock,
                 Qt.Key_NumLock, Qt.Key_ScrollLock, Qt.Key_Super_L, Qt.Key_Super_R, Qt.Key_Hyper_L, Qt.Key_Hyper_R)


class KeyCapture(QPushButton):
    """A button that, clicked, takes the next key combination pressed (and says it in `captured`)."""
    captured = Signal(str)

    def __init__(self, text):
        super().__init__(text)
        self.idle = text
        self.waiting = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.clicked.connect(self._toggle)

    def _toggle(self):
        self.stop() if self.waiting else self.start()

    def start(self):
        self.waiting = True
        self.setText(tr("請按下按鍵…"))
        self.grabKeyboard()

    def stop(self):
        if self.waiting:
            self.releaseKeyboard()
        self.waiting = False
        self.setText(self.idle)

    def focusNextPrevChild(self, _next):           # (Tab is a key to take, not a move)
        return not self.waiting and super().focusNextPrevChild(_next)

    def event(self, e):
        if self.waiting and e.type() == QEvent.ShortcutOverride:      # (the menus' keys must not fire meanwhile)
            e.accept()
            return True
        return super().event(e)

    def focusOutEvent(self, e):
        self.stop()
        super().focusOutEvent(e)

    def hideEvent(self, e):
        self.stop()
        super().hideEvent(e)

    def keyPressEvent(self, e):
        if not self.waiting:
            return super().keyPressEvent(e)
        if e.key() in MODIFIER_KEYS or e.key() == Qt.Key_unknown:
            return
        key = shortcuts.norm(QKeySequence(e.keyCombination()).toString(QKeySequence.PortableText))
        self.stop()
        if key:
            self.captured.emit(key)


_MOD_KEYS = {Qt.Key_Shift: "Shift", Qt.Key_Control: "Ctrl", Qt.Key_Alt: "Alt", Qt.Key_Meta: "Meta"}


class CommandTree(QTreeWidget):
    """The list of commands; a command can be dragged from it onto a key of the keyboard picture."""

    def mimeData(self, items):
        mime = QMimeData()
        ids = [i.data(0, Qt.UserRole) for i in items if i.data(0, Qt.UserRole)]
        if ids:
            mime.setText(f"{MIME_PREFIX}{ids[0]}\n")
        return mime


SCOPES = (("design", N_("KiaseDesign")), ("main", N_("主視窗")), ("preview", N_("預覽")), ("timeline", N_("時間線")),
          ("node", N_("節點編輯器")), ("curve", N_("曲線編輯器")), ("keysheet", N_("關鍵幀面板")))


def offered_scopes():
    """The scopes the page offers: those with commands in this program (shortcuts.editor_scopes when it says)."""
    have = {c.scope for c in shortcuts.COMMANDS}
    want = shortcuts.editor_scopes
    return [(sc, name) for sc, name in SCOPES if sc in have and (want is None or sc in want)]


class ShortcutEditor(QWidget):
    def __init__(self, root_dir, store):
        super().__init__()
        self.where = keysets.folder_in(root_dir) if root_dir else ""
        self.store = store                          # (the settings that remember the set in use)
        self.sets = {}                              # name -> {command id: [keys]}: the user's sets, as edited
        self.on_disk = set(keysets.list_user(self.where)) if self.where else set()
        self.broken = {}
        for name in self.on_disk:
            try:
                self.sets[name], _ = keysets.read(self.where, name)
            except (ValueError, OSError) as exc:
                self.broken[name] = str(exc)
        self.on_disk -= set(self.broken)
        key = str(store.value(keysets.SETTING, keysets.BUILTIN) or keysets.BUILTIN)
        self.active = key if keysets.built_in(key) or key[5:] in self.sets else keysets.BUILTIN
        self.items = {}
        self.scope = "main"
        self.undo_stack, self.redo_stack = [], []
        self._sized = False

        self.set_box = QPushButton()                # (a combo would draw its list over the page: a menu does not)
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
        self.undo_btn = QPushButton(tr("復原"))
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = QPushButton(tr("重做"))
        self.redo_btn.clicked.connect(self.redo)
        self.scope_box = QPushButton()
        self.scope_box.setMenu(QMenu(self.scope_box))
        for scope, name in offered_scopes():
            self.scope_box.menu().addAction(tr(name)).triggered.connect(lambda _=False, sc=scope: self.set_scope(sc))
        self.keyboard = KeyboardView()
        self.keyboard.picked.connect(self.select)
        self.keyboard.dropped.connect(self._dropped)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜尋命令或按鍵"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.tree = CommandTree()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels([tr("命令"), tr("快速鍵"), ""])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, self.tree.header().ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, self.tree.header().ResizeMode.ResizeToContents)
        self.tree.setMinimumHeight(140)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QTreeWidget.DragOnly)
        self.tree.currentItemChanged.connect(self._picked)
        self.tree.itemDoubleClicked.connect(lambda item, _c: item.data(0, Qt.UserRole) and self.capture.start())
        self.key_list = QListWidget()
        self.key_list.setMaximumHeight(84)
        self.key_list.currentRowChanged.connect(self._enable_buttons)
        self.capture = KeyCapture(tr("新增快速鍵"))
        self.capture.captured.connect(self._captured)
        self.remove_btn = QPushButton(tr("移除"))
        self.remove_btn.clicked.connect(self.remove_key)
        self.reset_btn = QPushButton(tr("還原為預設"))
        self.reset_btn.clicked.connect(self.reset_command)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #9a9aa0;")

        top = QHBoxLayout()
        top.addWidget(self.set_box, 1)
        top.addWidget(more)
        top.addWidget(self.undo_btn)
        top.addWidget(self.redo_btn)
        find = QHBoxLayout()
        find.addWidget(self.scope_box)
        find.addWidget(self.search, 1)
        side = QVBoxLayout()
        side.addWidget(self.capture)
        side.addWidget(self.remove_btn)
        side.addWidget(self.reset_btn)
        side.addStretch(1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.key_list, 1)
        bottom.addLayout(side)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lower = QWidget()                           # (everything under the picture: the sash between them is dragged)
        low = QVBoxLayout(lower)
        low.setContentsMargins(0, 0, 0, 0)
        low.addLayout(find)
        low.addWidget(self.tree, 1)
        low.addLayout(bottom)
        low.addWidget(self.status)
        self.split = QSplitter(Qt.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.keyboard)
        self.split.addWidget(lower)
        self.split.setCollapsible(0, False)
        self.split.setCollapsible(1, False)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        lay.addWidget(self.split, 1)
        self._build()
        self.set_scope(offered_scopes()[0][0])
        self._show_set()
        self._picked()

    # --- undo -------------------------------------------------------------------------------------
    def _snapshot(self):
        return self.active, copy.deepcopy(self.sets)

    def _record(self, snap):
        """Remember the state from before a change (snap) so that 復原 can go back to it."""
        self.undo_stack.append(snap)
        del self.undo_stack[:-100]
        self.redo_stack.clear()
        self._enable_undo()

    def _restore(self, snap):
        self.active, self.sets = snap[0], copy.deepcopy(snap[1])
        if not keysets.built_in(self.active) and self.active[5:] not in self.sets:
            self.active = keysets.BUILTIN
        self._show_set()
        self._enable_undo()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self._snapshot())
            self._restore(self.undo_stack.pop())

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self._snapshot())
            self._restore(self.redo_stack.pop())

    def _enable_undo(self):
        self.undo_btn.setEnabled(bool(self.undo_stack))
        self.redo_btn.setEnabled(bool(self.redo_stack))

    # --- where the keyboard looks (Premiere's panel list) -----------------------------------------
    def set_scope(self, scope):
        self.scope = scope
        self.scope_box.setText(tr(dict(SCOPES)[scope]))
        self.keyboard.set_data(scope, self.full())
        self._filter()
        cid = self.current_id()
        if cid and shortcuts.BY_ID[cid].scope != scope:
            self.tree.setCurrentItem(None)
        self.keyboard.select(self.current_id())

    # --- the sets ---------------------------------------------------------------------------------
    def changes(self):
        """The changes of the set in use (a dict that is edited; for a built-in one a copy, {} for the default)."""
        return keysets.preset_changes(self.active) if keysets.built_in(self.active) else self.sets[self.active[5:]]

    def keys_of(self, cid):
        return tuple(self.changes().get(cid, shortcuts.BY_ID[cid].keys))

    def full(self):
        return {c.id: self.keys_of(c.id) for c in shortcuts.COMMANDS}

    def set_names(self):
        return sorted(self.sets, key=str.casefold)

    def _fill_sets(self):
        menu = self.set_box.menu()
        menu.clear()
        for key in [keysets.BUILTIN] + list(keysets.PRESET_KEYS) + [keysets.user_key(n) for n in self.set_names()]:
            if key in (keysets.PRESET_KEYS[0], keysets.user_key(self.set_names()[0]) if self.sets else None):
                menu.addSeparator()                  # (the default | other editors' keys | the user's own)
            act = menu.addAction(keysets.title(key))
            act.setCheckable(True)
            act.setChecked(key == self.active)
            act.triggered.connect(lambda _=False, key=key: self.use(key))

    def _enable_set_actions(self):
        user = not keysets.built_in(self.active)
        for act in self.more_menu.actions():
            if act.text() in (tr("複製"), tr("重新命名…"), tr("刪除")):
                act.setEnabled(user)

    def use(self, key):
        if key != self.active:
            self._record(self._snapshot())
        self.active = key
        self._show_set()

    def _show_set(self):
        self.set_box.setText(keysets.title(self.active))
        self._refresh()
        self.status.setText("")

    def _ask_name(self, title_, default):
        """The name of a new set (the user's, or None). A hook for the tests."""
        while True:
            name, ok = QInputDialog.getText(self, title_, tr("組的名稱"), text=default)
            if not ok:
                return None
            try:
                name = keysets.clean_name(name)
            except ValueError as exc:
                QMessageBox.warning(self, title_, str(exc))
                continue
            if name in self.sets:
                QMessageBox.warning(self, title_, tr("已經有叫「{new}」的組").format(new=name))
                default = self._free(name)
                continue
            return name

    def _new_set(self, name, changes):
        self.sets[name] = {c: list(k) for c, k in changes.items()}
        self.active = keysets.user_key(name)
        self._show_set()

    def save_as(self):
        snap = self._snapshot()
        name = self._ask_name(tr("另存為新組"), self._free(self.title_now()))
        if name:
            self._new_set(name, self.changes())
            self._record(snap)

    def duplicate(self):
        snap = self._snapshot()
        name = self._ask_name(tr("複製"), self._free(self.title_now()))
        if name:
            self._new_set(name, self.changes())
            self._record(snap)

    def rename_current(self):
        """F2: rename the set in use (a set of one's own); False for a built-in one."""
        if not self.active.startswith("user:"):
            return False
        self.rename()
        return True

    def rename(self):
        old = self.active[5:]
        snap = self._snapshot()
        name = self._ask_name(tr("重新命名"), old)
        if name:
            self._record(snap)
            self.sets[name] = self.sets.pop(old)
            self.active = keysets.user_key(name)
            self._show_set()

    def delete(self):
        name = self.active[5:]
        if not self._confirm_delete(name):
            return
        self._record(self._snapshot())
        del self.sets[name]
        self.active = keysets.BUILTIN
        self._show_set()

    def _confirm_delete(self, name):
        return QMessageBox.question(self, tr("刪除"), tr("刪除「{name}」？").format(name=name)) == QMessageBox.Yes

    def title_now(self):
        return keysets.title(self.active)

    def _free(self, base):
        taken = set(self.sets)
        name, i = base, 1
        while name in taken or name in keysets._built_in_names():
            i += 1
            name = f"{base} {i}"
        return name

    def import_file(self, path=None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr("匯入快速鍵檔"), "", "KiaseCut shortcuts (*.json)")
        if not path:
            return
        try:
            data = keysets._load(path)
            changes, notes = keysets.parse(data)
            name = self._free(keysets.clean_name(str(data.get("name") or os.path.splitext(os.path.basename(path))[0])))
        except ValueError as exc:
            QMessageBox.warning(self, tr("匯入快速鍵檔"), str(exc))
            return
        self._record(self._snapshot())
        self._new_set(name, changes)
        if notes:
            self.status.setText("\n".join(notes))

    def export_file(self, path=None):
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, tr("匯出快速鍵檔"), self.title_now() + keysets.EXT,
                                                  "KiaseCut shortcuts (*.json)")
        if not path:
            return
        try:
            keysets.export_to(path, self.title_now(), dict(keysets.differences(self.full()), **keysets.others(self.changes())))
        except OSError as exc:
            QMessageBox.warning(self, tr("匯出快速鍵檔"), str(exc))

    # --- the list ---------------------------------------------------------------------------------
    def _build(self):
        groups = {}
        for cmd in shortcuts.COMMANDS:
            if cmd.group not in groups:
                top = QTreeWidgetItem([tr(cmd.group)])
                font = top.font(0)
                font.setBold(True)
                top.setFont(0, font)
                self.tree.addTopLevelItem(top)
                top.setExpanded(True)
                groups[cmd.group] = top
            item = QTreeWidgetItem(groups[cmd.group], [tr(cmd.label), "", ""])
            item.setData(0, Qt.UserRole, cmd.id)
            self.items[cmd.id] = item

    def _refresh(self):
        for cid, item in self.items.items():
            ks = self.keys_of(cid)
            item.setText(1, ", ".join(QKeySequence(k, QKeySequence.PortableText).toString(QKeySequence.NativeText)
                                      for k in ks))
            changed = ks != shortcuts.BY_ID[cid].keys
            item.setText(2, "●" if changed else "")
            item.setToolTip(2, tr("和預設不同") if changed else "")
            font = QFont(item.font(0))
            font.setItalic(changed)
            item.setFont(1, font)
        self._fill_keys()
        self._filter()
        self.keyboard.set_data(self.scope, self.full())
        self.keyboard.select(self.current_id(), follow=False)
        self._enable_undo()

    def _filter(self, *_):
        text = self.search.text().strip().casefold()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            shown = 0
            for j in range(top.childCount()):
                item = top.child(j)
                cid = item.data(0, Qt.UserRole)
                hit = shortcuts.BY_ID[cid].scope == self.scope and (not text or text in item.text(0).casefold() or text in item.text(1).casefold() \
                    or text in shortcuts.BY_ID[cid].label.casefold())
                item.setHidden(not hit)
                shown += hit
            top.setHidden(not shown)

    def current_id(self):
        item = self.tree.currentItem()
        return item.data(0, Qt.UserRole) if item else None

    def select(self, cid):
        if shortcuts.BY_ID[cid].scope != self.scope:
            self.set_scope(shortcuts.BY_ID[cid].scope)
        self.tree.setCurrentItem(self.items[cid])
        self.tree.scrollToItem(self.items[cid])

    def _picked(self, *_):
        self._fill_keys()
        self.keyboard.select(self.current_id())

    def _fill_keys(self):
        cid = self.current_id()
        self.key_list.clear()
        if cid:
            for k in self.keys_of(cid):
                item = QListWidgetItem(QKeySequence(k, QKeySequence.PortableText).toString(QKeySequence.NativeText))
                item.setData(Qt.UserRole, k)
                self.key_list.addItem(item)
        self._enable_buttons()

    def _enable_buttons(self, *_):
        cid = self.current_id()
        self.capture.setEnabled(bool(cid))
        self.remove_btn.setEnabled(bool(cid) and self.key_list.currentRow() >= 0)
        self.reset_btn.setEnabled(bool(cid) and self.keys_of(cid) != shortcuts.BY_ID[cid].keys)

    # --- changing keys ----------------------------------------------------------------------------
    def _writable(self):
        """Whether the keys can be changed: not in the built-in set, which makes its own set first."""
        if not keysets.built_in(self.active):
            return True
        base = tr("我的快速鍵") if self.active == keysets.BUILTIN else tr("我的 {name}").format(name=self.title_now())
        name = self._ask_name(tr("另存為新組"), self._free(base))
        if not name:
            return False
        self._new_set(name, self.changes())
        return True

    def _ask_reassign(self, key, labels):
        """Whether to take the key from the commands that have it. A hook for the tests."""
        box = QMessageBox(QMessageBox.Question, tr("快速鍵重複"),
                          tr("「{key}」已經是「{names}」的快速鍵。").format(key=key, names="、".join(labels)), parent=self)
        take = box.addButton(tr("重新指定"), QMessageBox.AcceptRole)
        box.addButton(tr("取消"), QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is take

    def _captured(self, key):
        cid = self.current_id()
        if cid:
            self.assign(cid, key)

    def _dropped(self, cid, key, old):
        """A command was dropped on a key of the picture (old: the key it was dragged from, "" from the list)."""
        self.assign(cid, key, move_from=old)

    def assign(self, cid, key, move_from=""):
        """Add the key to the command (asking when another command of the same place has it): whether it was added.
        move_from: a key of the command to take away at the same time (it was dragged from there)."""
        key = shortcuts.norm(key)
        if not key or key in self.keys_of(cid):
            return False
        clash = shortcuts.clashes(cid, key, self.full())
        if clash and not self._ask_reassign(QKeySequence(key, QKeySequence.PortableText).toString(QKeySequence.NativeText),
                                            [tr(shortcuts.BY_ID[c].label) for c in clash]):
            return False
        snap = self._snapshot()
        if not self._writable():
            return False
        self._record(snap)
        ch = self.changes()
        for other in clash:
            ch[other] = [k for k in self.keys_of(other) if k != key]
        ch[cid] = [k for k in self.keys_of(cid) if k != shortcuts.norm(move_from)] + [key]
        self._tidy(ch)
        self._refresh()
        return True

    def remove_key(self):
        cid, row = self.current_id(), self.key_list.currentRow()
        snap = self._snapshot()
        if not cid or row < 0 or not self._writable():
            return
        self._record(snap)
        ks = list(self.keys_of(cid))
        del ks[row]
        self.changes()[cid] = ks
        self._tidy(self.changes())
        self._refresh()

    def reset_command(self):
        cid = self.current_id()
        snap = self._snapshot()
        if cid and self._writable():
            self._record(snap)
            self.changes().pop(cid, None)
            self._refresh()

    @staticmethod
    def _tidy(ch):
        """Drop what equals the default."""
        for cid in [c for c, ks in ch.items() if c in shortcuts.BY_ID and tuple(ks) == shortcuts.BY_ID[c].keys]:
            del ch[cid]

    # --- the keys held on the real keyboard show on the picture ------------------------------------
    def showEvent(self, e):
        if not self._sized:                                  # (the picture starts as big as it can be; the sash moves it)
            self._sized = True
            want = self.keyboard.heightForWidth(self.width())
            self.split.setSizes([want, max(1, self.split.height() - want)])
        appevents.unwatch(self)                              # (only the keys and the window let go, not every event of the program)
        appevents.watch(self, (QEvent.KeyPress, QEvent.KeyRelease, QEvent.WindowDeactivate), self.eventFilter)
        super().showEvent(e)

    def hideEvent(self, e):
        appevents.unwatch(self)
        self.keyboard.set_held(())
        super().hideEvent(e)

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.KeyPress, QEvent.KeyRelease) and self.isVisible():
            flags = e.modifiers()
            held = {n for n, f in _FLAGS.items() if flags & f}
            own = _MOD_KEYS.get(e.key())                 # (the key itself, whatever the platform says of the flags)
            if own:
                held.add(own) if e.type() == QEvent.KeyPress else held.discard(own)
            self.keyboard.set_held(held)
        elif e.type() == QEvent.WindowDeactivate:
            self.keyboard.set_held(())
        return False

    # --- OK ---------------------------------------------------------------------------------------
    def commit(self):
        """Write the sets, remember the one in use, and use it."""
        if self.where:
            try:
                for name in self.on_disk - set(self.sets):
                    keysets.remove(self.where, name)
                for name, ch in self.sets.items():
                    keysets.write(self.where, name, ch)
                self.on_disk = set(self.sets)            # (a second 套用 removes only what is on disk then)
            except OSError as exc:
                QMessageBox.warning(self, tr("快速鍵"), str(exc))
        self.store.setValue(keysets.SETTING, self.active)
        shortcuts.set_changes(self.changes())
