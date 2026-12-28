"""Photos and videos that are stored turned (kiasecut/upright.py), in the main window: what became of those of a project from before
their turn was looked at - said once, in the status bar - and 沒轉正的片段, the list of the clips that kept the look they had, which can
be shown there and put upright (照原檔方向修正; also in a clip's menu). A file found again later is looked at then, as an undo step.
"""
import os

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QAbstractItemView, QDialog, QHBoxLayout, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from .. import edit, project, upright
from ..i18n import tr
from ..session import OPEN_PREFIX

SHOWN_MS = 12000
FIX = "照原檔方向修正"


def said(up, kept, no_copy=False):
    """What the status bar says of a Plan's numbers ("": nothing happened)."""
    if no_copy:
        return tr("備份寫不進專案的 Backup 資料夾，直拍的片段先維持原樣")
    parts = [tr("{n} 個直拍片段已轉正").format(n=up)] if up else []
    if kept:
        parts.append(tr("{n} 個調過的維持原樣（編輯 → 沒轉正的片段）").format(n=kept))
    return tr("，").join(parts)


class UprightControl(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.dialog = None
        self.words = ""                                      # what is still to be said of the project just opened
        self.told = ""                                       # ... and what was
        self.unsaved = False                                 # the project was changed by being opened, and was not saved since
        self.settled = False                                 # something was written down that is no edit (_settle): an undo may go back behind it
        self.no_copy = False                                 # the project's file could not be copied before it is changed: nothing was put upright

    def opening(self, proj, path):
        """Project proj is about to be shown: what project.load decided, and now of the files that were only found again since. Whether
        it differs from its file for that."""
        t = project.turned
        mine = t is not None and t.of == id(proj)
        up, kept, no_copy = (set(t.up), set(t.kept), t.no_copy) if mine else (set(), set(), False)
        project.turned = None                                # (said once)
        self.settled = False
        todo = None if no_copy else upright.plan(proj)
        if todo:
            if path and os.path.exists(path) and project.original_copy(path, project.versions(proj)[0]) is None:
                no_copy = True
            else:
                todo.apply()
                up, kept = up | set(todo.up), kept | set(todo.kept)
        elif todo is not None:
            todo.apply()                                     # (nothing to tell, but known now)
        self.no_copy = no_copy
        self.words = said(len(up), len(kept), no_copy)
        self.unsaved = bool(up or kept)
        return self.unsaved

    def say(self, before=""):
        """Say it (after `before`, what else there is to say)."""
        words, self.words = self.words, ""
        self.told = words
        if words:
            self.win.statusBar().showMessage(tr("；").join(w for w in (before, words) if w), SHOWN_MS)

    def found(self):
        """A file that was not there may be now."""
        win = self.win
        if win.proj is None or not upright.waiting(win.proj):
            return
        todo = upright.plan(win.proj)
        if todo:
            if not self._copied():
                return
            with win.page_rules.allowed():               # (every clip of the project; nobody asked for it)
                win.apply_root("照檔案方向轉正", lambda root: upright.plan(root).apply() and None)
            win.statusBar().showMessage(said(len(todo.up), len(todo.kept)), SHOWN_MS)
        elif self._settle(todo):
            win.rebuild()

    def _copied(self):
        """Whether the project's file as it was is kept, or need not be: tried again when it could not be as it was opened."""
        path = self.win.path
        if self.no_copy and path and os.path.exists(path):
            self.no_copy = project.original_copy(path, project.stored_version(path)) is None
        return not self.no_copy

    def _settle(self, todo):
        """Write down what is known of files now that there is nothing to tell of: no edit, and no unsaved change. Whether there was any."""
        if todo or not todo.pending:
            return False
        todo.apply()
        self.win.history.touch()
        self.settled = True
        return True

    def pasted(self, plan=None):
        """Clips were put in that a program from before had copied (edit.paste_clips) or saved (a compound of the Library: plan)."""
        t, upright.last = plan or upright.last, None
        if t:
            self.win.statusBar().showMessage(said(len(t.up), len(t.kept)), SHOWN_MS)

    # -- the clips that were left as they were ---------------------------------------------------------------------------------------
    def fix(self, ids):
        self.win.apply_root(FIX, lambda root: edit.fix_upright(root, ids))

    def changed(self):
        """The project changed, or is another one: the list shows it."""
        if self.settled and upright.waiting(self.win.proj):  # (undone to before a file was known)
            self._settle(upright.plan(self.win.proj))
        if self.dialog is not None:
            self.dialog.fill()

    def show_kept(self):
        if self.dialog is None:
            self.dialog = KeptDialog(self)
            self.dialog.finished.connect(self._closed)
        self.dialog.fill()
        self.dialog.show()
        self.dialog.raise_()

    def _closed(self):
        self.dialog.deleteLater()
        self.dialog = None

    def level_of(self, kid):
        """The compound that a clip of compound kid is seen in when it is opened (a group's clips: the level the group is on)."""
        comps, seen = self.win.proj["compounds"], set()
        while comps[kid].get("canvas") == "parent" and kid not in seen:
            seen.add(kid)
            kid = next((k for k, comp in comps.items() for t in project.all_tracks(comp["tracks"], inline=False) for c in t["clips"]
                        if c.get("compound_id") == kid), kid)
        return kid

    def go_to(self, kid, cid):
        """Show clip cid (in compound kid) on the timeline, picked, the playhead on it."""
        if self.win.proj is None or kid not in self.win.proj["compounds"]:
            return
        win, level = self.win, self.level_of(kid)
        fit = win.proj["compounds"][level].get("fit")
        win.open_tab(level) if fit else win.open_in_tab(level)
        c = next((c for c in win.timeline.level_clips() if c["id"] == cid), None)
        if c is None:
            return
        win.timeline.set_selection({cid}, cid)
        win.seek(round(edit.abs_start(win.container(), cid) / 1_000_000 * win.fps))


class KeptDialog(QDialog):
    """沒轉正的片段: each with where it is; a double click goes there."""

    def __init__(self, control):
        super().__init__(control.win)
        self.control = control
        self.setWindowTitle(tr("沒轉正的片段"))
        self.resize(560, 320)
        lay = QVBoxLayout(self)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("片段"), tr("所在"), tr("時間")])
        self.list.setRootIsDecorated(False)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.itemDoubleClicked.connect(lambda it, _col: control.go_to(*it.data(0, Qt.UserRole)))
        self.list.itemSelectionChanged.connect(lambda: self.one.setEnabled(bool(self.list.selectedItems())))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.one = QPushButton(tr(FIX))
        self.one.clicked.connect(lambda: control.fix([it.data(0, Qt.UserRole)[1] for it in self.list.selectedItems()]))
        self.every = QPushButton(tr("全部修正"))
        self.every.clicked.connect(lambda: control.fix([c["id"] for _kid, c in upright.kept(control.win.proj)]))
        for b in (self.one, self.every):
            b.setAutoDefault(False)
            row.addWidget(b)
        lay.addLayout(row)

    def fill(self):
        proj = self.control.win.proj
        picked = {it.data(0, Qt.UserRole)[1] for it in self.list.selectedItems()}
        self.list.clear()
        rows = upright.kept(proj) if proj else []
        for kid, c in rows:
            s = c["start_us"] / 1_000_000
            it = QTreeWidgetItem([project.clip_name(c), proj["compounds"][kid].get("name") or "", f"{int(s // 60)}:{s % 60:05.2f}"])
            it.setData(0, Qt.UserRole, (kid, c["id"]))
            self.list.addTopLevelItem(it)
            it.setSelected(c["id"] in picked)
        self.list.resizeColumnToContents(0)
        self.one.setEnabled(bool(self.list.selectedItems()))
        self.every.setEnabled(bool(rows))
