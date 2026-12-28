"""The static compound editor (靜態複合片段 = a picture made in the editor): a layer list, as in
Photoshop, takes the timeline's place while a static compound is open.

Each picture clip is a layer, the top one first (edit.layers), with a small picture of it (at
the picture's moment). A group's ▸ opens it in the list: its layers show indented under it,
selected, hidden, locked and restacked inside it like the others. Click a layer to select it
(Ctrl / Shift for several: they are the timeline's selection, so the preview, the inspector
and every edit work on them as usual), drag layers up and down to restack them (one per
track: edit.set_layer_order), the eye hides a layer and the padlock locks it (its track's
switches), double-click its name to rename it. The buttons add a text or a shape at the top,
copy, delete, group and restack the selection; right-click a layer for the same. A layer that
does not cover the picture's moment (time 0 - a static compound shows only that) is listed
dimmed.

A copy of a group made here (複製, Ctrl+V, 建立副本, Alt-drag) has content of its own; Ctrl+Shift+V (關聯貼上) pastes one that
goes on sharing the original's, and 設為獨立 in the right-click menu parts a shared one.

Layers dragged in under an open group's row, among its layers, or onto a group's row go into
that group (移入群組, as the menu's 移入群組 does), the same on the canvas. Media dropped on
the list (from the media library, the Library tab, 內建素材, the compound list or the file
manager) become new layers where they are dropped (inside an open group there, or on a
group's row: in that group); an effect from the VFX
tab dropped on a layer goes onto it (between layers or below them: a filter layer there).
With Alt held, media dropped on a picture layer replace its source (替換素材); dropped on one of
several selected layers, every selected picture layer gets them (批量替換), one undo step.

A static component (靜態元件, components.py) is edited the same way, with its parameters listed
beside the layers (params.ParamList): right-click layers > 設為參數 makes a new parameter of one
of their properties (文字內容, 文字顏色, a shape's colours, 圖片, 顯示), or hands it to a
parameter that is there (one parameter can set several layers), 解除參數 lets it go; a layer a
parameter sets is marked ❖. A plain static compound has 轉為元件 at the top (offers_component); only a component shows 參數.
"""
import bisect
import io
import math
import pickle

from PySide6.QtCore import QEvent, QItemSelectionModel, QModelIndex, QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QSplitter, QVBoxLayout, QWidget)

from .. import theme
from .. import assets, components, edit, fonts, project, shortcuts
from ..i18n import tr
from ..importers import svg as svgfile
from .params import ParamList, bound_tip, clip_name, param_menu
from .timeline import FX_MIME, MEDIA_MIME, group_menu
from . import inplace
from .dupkey import DuplicateKey
from .menukeys import Menu
from .flowlayout import FlowLayout
from . import pentool

ROLE = Qt.UserRole
TRACK = Qt.UserRole + 1          # (track id, {"hidden", "locked"}) of a layer
PARENT = Qt.UserRole + 2         # the group it is in ("": the level itself)
MATTE = Qt.UserRole + 3          # a group's 遮罩: {on, invert}
KIND = Qt.UserRole + 4           # the clip's type
NAME = Qt.UserRole + 5           # the name its row shows (a row not made yet - LAZY_ROWS - has it too)
LAZY_ROWS = 200                  # more layers than this: a row (its widgets, its thumbnail) is made once it comes in sight
ROWS_NOW = 3                     # ... at once: those in sight and this many round them; the others of ROWS_AROUND when idle,
ROWS_STEP = 6                    # ... this many a turn
ROWS_AROUND = 30                 # ... with this many round what is in sight (2000 rows took 2.4 s to open)
THUMB_H = 26                     # px: the height of a layer's picture
KINDS = {"image": "▧", "video": "▶", "text": "T", "compound": "▣", "group": "▾", "filter": "✦"}


class LayerList(QListWidget):
    """The layers; dropping one in a new place reports the new order (top first). Drops from
    elsewhere report where they land."""
    reordered = Signal(dict)                     # {group id or "": its layers' ids, top first}
    movedInto = Signal(list, str, list)          # layer ids, the group they go into, its layers' ids then (top first)
    movedOut = Signal(list, list)                # layer ids taken out of their groups, the level's layers' ids then (top first)
    mediaDropped = Signal(list, list, int, str)  # idents, file paths, layers above, group id or ""
    fxDropped = Signal(str, str, int)            # effect ref, the layer it was dropped on ("": between), layers above
    menuRequested = Signal(object)               # global position of a right-click on the selection
    replaceDropped = Signal(str, str)            # media ident, layer it was Alt-dropped on: 替換素材
    refused = Signal()                           # (read_only) a drag of layers, or of something over the list
    dropped = Signal(list, str, list)            # (nested) layer ids, the group they go into ("": the level), its layers' ids then

    # nested: KiaseDesign's drop, as Lunacy's / Figma's list has it - rows dragged within the list go where a line (or a box
    # round a group's row) drawn while dragging shows: the upper / lower half of a row, before / after it; the middle half
    # of a group's row, into it; below the last layer of a group, how far left the pointer is picks the group or one round
    # it (an outer level). One signal (dropped) for every move. Off: KiaseCut's list as it always was.
    nested = False
    top_only = staticmethod(lambda cid: False)  # (nested) rows that stay at the top level (KiaseDesign's artboards)
    INDENT = 18                                  # px a row's content goes in per level (LayerRow's spacing)
    INDENT_AT = 56                               # px from a row's left where its depth-0 content starts (the eye, the lock)

    def __init__(self):
        super().__init__()
        self.replacing = []             # rows an Alt-drag would give its media to (lit while dragging)
        self.read_only = False          # nothing is dragged in it or dropped on it
        self.hint = None                # (nested) where a drag in the list would go: ("line", y, x) or ("box", rect)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSpacing(1)

    deselect = "edit.deselect"                   # (its keys clear this list's selection while it has the focus - the window's
    #                                              would clear the clips; None: the window's keys reach the window)

    def _deselects(self, e):
        return self.deselect is not None and shortcuts.matches(self.deselect, e.key(), e.modifiers())

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and self._deselects(e):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if self._deselects(e):
            self.clearSelection()
            e.accept()
        else:
            super().keyPressEvent(e)

    @staticmethod
    def _outside(e):
        md = e.mimeData()
        return not isinstance(e.source(), LayerList) and (md.hasFormat(MEDIA_MIME) or md.hasFormat(FX_MIME)
                                                          or md.hasUrls())

    def _opened(self, it):
        """Whether the row is a group open in the list (its layers follow it)."""
        gid = it.data(ROLE)
        return it.data(KIND) == "group" and any(self.item(i).data(PARENT) == gid for i in range(self.count()))

    def _parent_below(self, above):
        """The group a layer put right under row `above` (None: at the top) is in."""
        if above is None:
            return ""
        return above.data(ROLE) if self._opened(above) else (above.data(PARENT) or "")

    def _on_group(self, pos):
        """The group row in the middle of which pos is (a drop there goes into it), or None."""
        it = self.itemAt(pos.toPoint())
        if it is None or it.data(KIND) != "group":
            return None
        r = self.visualItemRect(it)
        return it if abs(pos.y() - r.center().y()) < r.height() / 4 else None

    def drop_target(self, pos):
        """(group id or "", how many of its layers are above) for a drop at pos: between two rows
        (the nearer gap), in the group whose layers are there; on a group's row: at its top."""
        if self.nested:                                 # (where the line shows, as for rows dragged in the list)
            t = self.nested_target(pos, [""])
            if t is None:
                return "", 0
            return t["parent"], sum(1 for i in range(t["at"]) if (self.item(i).data(PARENT) or "") == t["parent"])
        g = self._on_group(pos)
        if g is not None:
            return g.data(ROLE), 0
        row = self._gap_row(pos)
        parent = self._parent_below(self.item(row - 1) if row > 0 else None)
        return parent, sum(1 for i in range(row) if (self.item(i).data(PARENT) or "") == parent)

    def _gap_row(self, pos):
        """The row a drop at pos goes in front of (count(): after the last): the gap nearest to it."""
        return next((i for i in range(self.count()) if pos.y() <= self.visualItemRect(self.item(i)).center().y()), self.count())

    def drop_index(self, pos):
        """How many layers of the level (open groups' layers not counted) are above a drop at pos."""
        parent, above = self.drop_target(pos)
        return above if not parent else 0

    def orders(self):
        """{group id or "": its layers' ids in the order the list shows them}."""
        out = {}
        for i in range(self.count()):
            it = self.item(i)
            out.setdefault(it.data(PARENT) or "", []).append(it.data(ROLE))
        return out

    def startDrag(self, actions):
        if self.read_only:
            self.refused.emit()
            return
        super().startDrag(actions)

    def dragEnterEvent(self, e):
        if self.read_only:
            e.ignore()
            self.refused.emit()
        elif self._outside(e):
            e.setDropAction(Qt.CopyAction)
            e.accept()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if self.nested and not self._outside(e):
            super().dragMoveEvent(e)                              # (Qt's: the list scrolls near its edges)
            t = self.nested_target(e.position())
            hint = t and t["hint"]
            if hint != self.hint:
                self.hint = hint
                self.viewport().update()
            if t is None:
                e.ignore()
            else:
                e.setDropAction(Qt.MoveAction)
                e.accept()
            return
        if self._outside(e):
            e.setDropAction(Qt.CopyAction)
            e.accept()
            lit = self._replace_rows(e)
            hint = None
            if self.nested and not lit:
                t = self.nested_target(e.position(), [""])
                hint = t and t["hint"]
            if lit != self.replacing or hint != self.hint:
                self.replacing, self.hint = lit, hint
                self.viewport().update()
        else:
            super().dragMoveEvent(e)

    def dragLeaveEvent(self, e):
        self.replacing = []
        self.hint = None
        self.viewport().update()
        super().dragLeaveEvent(e)

    def _replace_rows(self, e):
        """With Alt held, media over a picture layer replaces its source: that row, and the
        other selected picture layers when it is selected (批量替換)."""
        alt = (e.modifiers() | QApplication.queryKeyboardModifiers()) & Qt.AltModifier
        it = self.itemAt(e.position().toPoint())
        if not alt or it is None or not e.mimeData().hasFormat(MEDIA_MIME) or it.data(KIND) not in edit.REPLACEABLE:
            return []
        if not it.isSelected():
            return [it]
        return [it] + [x for x in self.selectedItems() if x is not it and x.data(KIND) in edit.REPLACEABLE]

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.hint is not None:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing)
            pen = QPen(theme.q("accent"), 2)
            p.setPen(pen)
            if self.hint[0] == "box":
                p.drawRect(self.hint[1].adjusted(1, 1, -2, -2))
            else:
                _k, y, x = self.hint
                p.setBrush(theme.q("accent"))
                p.drawEllipse(QPointF(x + 3, y), 3, 3)
                p.drawLine(QPointF(x + 6, y), QPointF(self.viewport().width() - 4, y))
            p.end()
        if not self.replacing:
            return
        p = QPainter(self.viewport())
        for i, it in enumerate(self.replacing):
            r = self.visualItemRect(it).adjusted(1, 1, -2, -2)
            p.setPen(QPen(theme.q("warning"), 2))
            p.fillRect(r, QColor(255, 176, 32, 40))
            p.drawRect(r)
            if i == 0:
                p.setPen(theme.q("marker"))
                n = len(self.replacing)
                p.drawText(r.adjusted(0, 0, -8, 0), Qt.AlignVCenter | Qt.AlignRight,
                           tr("替換素材") + (tr("（{n} 個）").format(n=n) if n > 1 else ""))
    def dropEvent(self, e):
        if self.nested and not self._outside(e):
            self.hint = None
            self.viewport().update()
            self._drop_nested(e)
            return
        if not self._outside(e):
            self._drop_inside(e)
            return
        md, pos = e.mimeData(), e.position()
        group, at = self.drop_target(pos)
        lit, self.replacing, self.hint = self._replace_rows(e), [], None
        self.viewport().update()
        if lit:                                         # Alt: the layer's (layers') source
            ident = bytes(md.data(MEDIA_MIME)).decode("utf-8").split(",")[0]
            self.replaceDropped.emit(ident, lit[0].data(ROLE))
        elif md.hasFormat(FX_MIME):
            it = self.itemAt(pos.toPoint())
            if it is None and (not self.count() or pos.y() > self.visualItemRect(self.item(self.count() - 1)).bottom()):
                at = 0                                  # the empty part under the list: a filter layer on top (at the bottom
                                                        # it would work on nothing), as an adjustment layer
            self.fxDropped.emit(bytes(md.data(FX_MIME)).decode("utf-8"), it.data(ROLE) if it else "", at)
        elif md.hasFormat(MEDIA_MIME):
            ids = [i for i in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(",") if i]
            self.mediaDropped.emit(ids, [], at, group)
        else:
            self.mediaDropped.emit([], [u.toLocalFile() for u in md.urls() if u.isLocalFile()], at, group)
        e.setDropAction(Qt.CopyAction)
        e.accept()

    def _drop_inside(self, e):
        """Layers dragged within the list: restacked in their own groups, or into another group
        (under an open group's row or among its layers, or on a group's row). The rows are not
        moved here, and the drop is refused to Qt: the list is filled anew from the project, and
        after a drop Qt takes for a move it removes the selected rows - the ones just put back."""
        e.ignore()
        rows = [self.item(i) for i in range(self.count())]
        moving = [it for it in rows if it.isSelected()]
        if not moving:
            return
        ids = [it.data(ROLE) for it in moving]
        onto = self._on_group(e.position())
        if onto is not None and onto.data(ROLE) not in ids:          # on a group's row: into it, on top
            gid = onto.data(ROLE)
            inner = [it.data(ROLE) for it in rows if it.data(PARENT) == gid and it.data(ROLE) not in ids]
            self.movedInto.emit(ids, gid, ids + inner)
            return
        rest = [it for it in rows if not it.isSelected()]
        at = sum(1 for it in rows[:self._gap_row(e.position())] if not it.isSelected())
        after = rest[:at] + moving + rest[at:]                       # the list as the drop leaves it
        parent = self._parent_below(rest[at - 1] if at else None)
        into = [it for it in moving if (it.data(PARENT) or "") != parent]
        if not parent and into and not any(it.data(ROLE) in {x.data(PARENT) for x in into} for it in moving):
            order = [it.data(ROLE) for it in after if (it.data(PARENT) or "") == "" or it in into]
            self.movedOut.emit([it.data(ROLE) for it in into], order)
            return
        if parent and into and parent not in ids:
            order = [it.data(ROLE) for it in after if (it.data(PARENT) or "") == parent or it in into]
            self.movedInto.emit([it.data(ROLE) for it in into], parent, order)
            return
        orders = {}                                                  # (a layer stays in its own group)
        for it in after:
            orders.setdefault(it.data(PARENT) or "", []).append(it.data(ROLE))
        self.reordered.emit(orders)

    # -- nested (KiaseDesign) ------------------------------------------------------------------------------------------
    def _depths(self):
        """{row's id: how deep it is (0: the level's own)}."""
        out = {}
        for i in range(self.count()):
            it = self.item(i)
            p = it.data(PARENT) or ""
            out[it.data(ROLE)] = out[p] + 1 if p in out else 0
        return out

    def _moving(self):
        """The selected rows that move: not the ones inside a selected group (they go with it)."""
        sel = {it.data(ROLE) for it in self.selectedItems()}
        parents = {self.item(i).data(ROLE): self.item(i).data(PARENT) or "" for i in range(self.count())}

        def inside(cid):
            p = parents.get(cid, "")
            while p:
                if p in sel:
                    return True
                p = parents.get(p, "")
            return False
        return [self.item(i).data(ROLE) for i in range(self.count())
                if self.item(i).isSelected() and not inside(self.item(i).data(ROLE))]

    def nested_target(self, pos, moving=None):
        """Where rows dragged to pos go (nested): {"parent": the group's id or "" (the level), "at": the list row they go
        in front of (count(): the end), "hint": what is drawn}, or None (nowhere: into what moves, for one)."""
        moving = self._moving() if moving is None else moving
        if not moving:
            return None
        rows = [self.item(i) for i in range(self.count())]
        index = {it.data(ROLE): i for i, it in enumerate(rows)}
        parent_of = {it.data(ROLE): it.data(PARENT) or "" for it in rows}
        depth = self._depths()
        top = any(self.top_only(cid) for cid in moving)
        movers = set(moving)

        def inside_moving(gid):
            while gid:
                if gid in movers:
                    return True
                gid = parent_of.get(gid, "")
            return False
        vis = [it for it in rows if not it.isHidden()]
        x, y = pos.x(), pos.y()
        it = self.itemAt(pos.toPoint())
        if it is not None and not it.isHidden() and it.data(KIND) == "group" and not top and not inside_moving(it.data(ROLE)):
            r = self.visualItemRect(it)
            if abs(y - r.center().y()) < r.height() / 4:            # the middle half of a group's row: into it, on top
                return {"parent": it.data(ROLE), "at": index[it.data(ROLE)] + 1, "hint": ("box", r)}
        g = next((k for k, v in enumerate(vis) if y <= self.visualItemRect(v).center().y()), len(vis))
        a = vis[g - 1] if g else None
        b = vis[g] if g < len(vis) else None
        lo = depth[b.data(ROLE)] if b is not None else 0
        hi = 0 if a is None else depth[a.data(ROLE)] + (1 if self._opened(a) else 0)
        left = (self.visualItemRect(vis[0]).left() if vis else 0) + self.INDENT_AT
        if b is not None and (a is None or 2 * y >= self.visualItemRect(a).bottom() + self.visualItemRect(b).top()):
            want = lo                                               # the upper half of a row: before it, beside it
        else:                                                       # the lower half: after it, beside it or (left) round it
            want = int((x - left) // self.INDENT)
        d = 0 if top else max(lo, min(hi, want))
        while d < lo and b is not None:                             # (a top-level row put inside a block: after the block)
            g += 1
            a, b = b, vis[g] if g < len(vis) else None
            lo = depth[b.data(ROLE)] if b is not None else 0
        if a is not None and self._opened(a) and d == depth[a.data(ROLE)] + 1:
            parent = a.data(ROLE)
        elif a is None:
            parent = ""
        else:
            anc = a.data(ROLE)
            while depth[anc] > d:
                anc = parent_of[anc]
            parent = parent_of[anc]
        if parent and inside_moving(parent):
            return None
        if a is not None:
            ly = self.visualItemRect(a).bottom() + 1 + self.spacing() / 2
        else:
            ly = self.visualItemRect(b).top() - self.spacing() / 2 if b is not None else 1
        at = index[b.data(ROLE)] if b is not None else len(rows)
        return {"parent": parent, "at": at, "hint": ("line", max(1.0, ly), left + self.INDENT * d)}

    def nested_order(self, t, moving):
        """The ids of target t's group's layers (the list's rows of it), top first, as the drop leaves them."""
        rows = [self.item(i) for i in range(self.count())]
        mine = lambda it: (it.data(PARENT) or "") == t["parent"] and it.data(ROLE) not in moving
        return ([it.data(ROLE) for it in rows[:t["at"]] if mine(it)] + list(moving)
                + [it.data(ROLE) for it in rows[t["at"]:] if mine(it)])

    def _drop_nested(self, e):
        """Rows dropped within the list (nested): one dropped signal; the rows are not moved here and Qt is told the drop
        was not taken (the list is filled anew from the document - see _drop_inside)."""
        e.ignore()
        moving = self._moving()
        t = self.nested_target(e.position(), moving)
        if t is None:
            return
        self.dropped.emit(moving, t["parent"], self.nested_order(t, moving))

    def contextMenuEvent(self, e):
        it = self.itemAt(e.pos())
        if it is not None and not it.isSelected():
            self.setCurrentItem(it)                 # (a right-click on another layer picks it)
        if not self.selectedItems():
            return
        self.menuRequested.emit(e.globalPos())


class Thumb(QLabel):
    """A row's small picture in its frame, painted here (a style sheet of its own - a background, a border - took a row
    longer to make and to put in the list: 50 rows come in sight when a layer far off is picked)."""
    BACK, EDGE = QColor("#1b1b1f"), QColor("#2c2c32")

    def __init__(self, pixmap=None):
        super().__init__()
        self.setFixedSize(round(THUMB_H * 16 / 9) + 2, THUMB_H + 2)
        if pixmap is not None:
            self.setPixmap(pixmap)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.fillRect(r, self.BACK)
        p.setPen(self.EDGE)
        p.drawRect(r)
        pm = self.pixmap()
        if pm is not None and not pm.isNull():
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            p.drawPixmap(QPointF((self.width() - w) / 2, (self.height() - h) / 2), pm)


class LayerRow(QWidget):
    def __init__(self, c, track, shown, depth=0, thumb=None, opened=None, mask=None, params=()):
        """opened: for a group, whether it is open in the list (None: not a group); mask: when it
        is its group's mask (the bottom track of a group whose bottom object is a mask), that
        group's matte; params: [(param, prop)] of a component that set this layer."""
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 1, 4, 1)
        lay.setSpacing(4)
        self.eye = QPushButton("●" if not track.get("hidden") else "○")
        self.eye.setObjectName("tool")
        self.eye.setFixedSize(22, 22)
        self.eye.setToolTip(tr("顯示 / 隱藏這個圖層"))
        self.lock = QPushButton("🔒" if track.get("locked") else "·")
        self.lock.setObjectName("tool")
        self.lock.setFixedSize(22, 22)
        self.lock.setToolTip(tr("鎖定這個圖層（不能被選取或移動）"))
        kind = "static" if project.is_static(c) else c["type"]
        tag = QLabel("◧" if kind == "static" else KINDS.get(c["type"], "·"))
        tag.setFixedWidth(16)
        tag.setAlignment(Qt.AlignCenter)
        self.name = QLabel(clip_name(c))
        self.hidden, self.plain = bool(track.get("hidden")), True
        self.show_there(shown)
        lay.addWidget(self.eye)
        lay.addWidget(self.lock)
        lay.addSpacing(18 * depth)
        self.arrow = None
        if opened is not None:
            self.arrow = QPushButton("▾" if opened else "▸")
            self.arrow.setObjectName("tool")
            self.arrow.setFixedSize(18, 22)
            self.arrow.setToolTip(tr("收合群組") if opened else tr("展開群組：在清單裡顯示它的圖層"))
            lay.addWidget(self.arrow)
        else:
            lay.addSpacing(18)
        self.pic = pic = Thumb(thumb)
        lay.addWidget(pic)
        lay.addWidget(tag)
        lay.addWidget(self.name)
        if mask:
            m = QLabel(tr("反轉遮罩") if mask.get("invert") else tr("遮罩"))
            m.setToolTip(tr("群組的遮罩：在它上面的圖層挖掉它的形狀") if mask.get("invert")
                         else tr("群組的遮罩：裁切它上面的圖層"))
            m.setStyleSheet("color: #c9a0ff; border: 1px solid #6a5090; border-radius: 0; padding: 0 3px;")
            lay.addWidget(m)
        elif opened is not None and project.group_matte(c).get("on"):
            m = QLabel("◐")
            m.setToolTip(tr("最下面的物件當遮罩"))
            m.setStyleSheet("color: #c9a0ff;")
            lay.addWidget(m)
        if c.get("effects"):
            lay.addWidget(QLabel("✦"))
        if params:
            m = QLabel(components.ICON)
            m.setToolTip(bound_tip(c, params))
            m.setStyleSheet("color: #8fa8ff;")
            lay.addWidget(m)
        lay.addStretch(1)


    def show_there(self, shown, at_playhead=False):
        """The name dimmed when the layer is hidden or not there (at_playhead: at the playhead, else at a picture's one frame)."""
        plain = shown and not self.hidden
        if plain != self.plain:                         # (a style sheet of its own costs a row some 0.5 ms: only where it says something)
            self.plain = plain
            self.name.setStyleSheet("" if plain else "color: #6a6a70;")
        self.name.setToolTip("" if shown else tr("這個圖層不在播放頭的位置，所以看不到") if at_playhead
                             else tr("這個圖層不在畫面的那一格（時間 0），所以看不到"))


class LayerPanel(QWidget):
    selectionPicked = Signal(object, object)       # {clip ids}, the primary one
    orderChanged = Signal(dict)                    # {group id or "": its layers' ids, top first}
    flagToggled = Signal(str, str, bool)           # track id, "hidden" / "locked", on
    flagsToggled = Signal(list, str, bool)         # the same for several layers' tracks
    renameRequested = Signal(str)                  # clip id
    actionRequested = Signal(str)                  # "text", "copy", "delete", "group", "up", "down"
    shapeRequested = Signal(str)                   # an asset ident (assets.ident): a shape at the top
    mediaDropped = Signal(list, list, int, str)    # idents, file paths, layers above the drop, group id or ""
    movedInto = Signal(list, str, list)            # layer ids, group id, that group's layers then (top first)
    movedOut = Signal(list, list)                  # layer ids taken out of their groups, the level's layers then (top first)
    dropped = Signal(list, str, list)              # (list.nested) layer ids, the group they go into or "", its layers then
    fxDropped = Signal(str, str, int)              # effect ref, layer it landed on or "", layers above
    replaceDropped = Signal(str, str)              # media ident, layer it was Alt-dropped on (替換素材)
    paramBind = Signal(str, str, list)             # parameter id ("": a new one), prop, layer ids
    paramUnbind = Signal(list)                     # [(layer id, prop)] no parameter sets any more
    paramAction = Signal(str, str)                 # "default" / "rename" / "up" / "down" / "delete", parameter id
    defaultDropped = Signal(str, str)              # parameter id, a picture dropped on it
    paramExpr = Signal(str, str, str)              # parameter id, layer id, prop: edit the expression it sets that through
    paramAdd = Signal(str)                         # kind: a parameter made by hand
    componentRequested = Signal()                  # 轉為元件: the open static compound becomes a component
    refused = Signal()                             # (read_only) what was begun would change a layer
    rowsMade = Signal()                            # rows that were not made yet were made (LAZY_ROWS): as set_layers makes them

    def __init__(self, parent=None):
        super().__init__(parent)
        self._filling = False
        self.thumb = None               # thumb(clip, level) -> QPixmap or None: a layer's small picture
        self.opened = set()             # groups open in the list
        self.read_only = False          # the layers can be looked at and picked, not changed (set_read_only)
        self._shown = None              # (level, selected ids, primary): what the list shows
        self._stamp = None              # (what set_layers was told the level is, by its caller)
        self._row_sigs = {}             # row -> what it was made from: set_layers makes again only the rows that changed
        self._items = []                # (what each item of the list was filled with: the same)
        self._common = None             # what every row depends on (in its sig)
        self._at = 0                    # the time the layers are dimmed for (set_time; a picture's is 0)
        self._spans = []                # when each row's layer is there: (from, to)
        self._there = []                # whether it is, at _at
        self._edges = []                # (read_only) [(a time one comes or goes, its row)] in order
        self._todo = {}                 # row -> what it is made from, for the rows not made yet (LAZY_ROWS)
        self._around = []               # ... those of them round what is in sight, made when idle (_rows_around)
        self._around_timer = QTimer(self, singleShot=True, interval=30)
        self._around_timer.timeout.connect(self._rows_around)
        self._todo_of = None            # (level, bound) they are made with
        self._entries = []              # what each row is made from (set_layers)
        box = QHBoxLayout(self)
        box.setContentsMargins(6, 4, 6, 4)
        self.split = QSplitter(Qt.Horizontal)       # the layers | a component's parameters: drag the line between
        self.split.setChildrenCollapsible(False)
        box.addWidget(self.split)
        left = QWidget()
        self.split.addWidget(left)
        lay = QVBoxLayout(left)
        lay.setContentsMargins(0, 0, 6, 0)
        head = QHBoxLayout()
        title = QLabel(tr("圖層"))
        title.setObjectName("title")
        head.addWidget(title)
        head.addStretch(1)
        self.to_component = QPushButton(tr("轉為元件"))
        self.to_component.setToolTip(tr("變成元件：圖層的文字、顏色、圖片和顯示開關可以設成參數，"
                                     "每個使用它的片段在屬性裡設定自己的"))
        self.to_component.clicked.connect(self.componentRequested)
        head.addWidget(self.to_component)
        lay.addLayout(head)
        self.list = LayerList()
        self.list.itemSelectionChanged.connect(self._selected)
        self.list.reordered.connect(self.orderChanged)
        self.list.itemDoubleClicked.connect(self._rename)
        self.list.mediaDropped.connect(self.mediaDropped)
        self.list.movedInto.connect(self.movedInto)
        self.list.movedOut.connect(self.movedOut)
        self.list.dropped.connect(self.dropped)
        self.list.fxDropped.connect(self.fxDropped)
        self.list.replaceDropped.connect(self.replaceDropped)
        self.list.menuRequested.connect(self._menu)
        self.list.refused.connect(self.refused)
        DuplicateKey(self.list, lambda: self.list.selectedItems() and self.actionRequested.emit("copy"))
        self.list.verticalScrollBar().valueChanged.connect(lambda _v: self._make_rows())
        self.list.verticalScrollBar().rangeChanged.connect(lambda _a, _b: self._make_rows())
        lay.addWidget(self.list, 1)
        bar_box = QWidget()                          # (the buttons wrap in a narrow panel)
        bar = FlowLayout(bar_box)

        def button(text, tip, action):
            b = QPushButton(text, bar_box)
            b.setToolTip(tip)
            b.clicked.connect(lambda: self.actionRequested.emit(action))
            bar.addWidget(b)
            return b
        button(tr("文字", "layers"), tr("在最上面加一個文字圖層"), "text")
        shapes = QPushButton(tr("形狀 ▾"), bar_box)
        shapes.setToolTip(tr("在最上面加一個形狀（顏色用「內建素材」分頁的兩個顏色）"))
        menu = QMenu(shapes)
        for a in assets.ASSETS:
            if a.cat == "shape":
                menu.addAction(tr(a.name, "asset"), lambda k=a.key: self.shapeRequested.emit(k))
        shapes.setMenu(menu)
        bar.addWidget(shapes)
        button(tr("上移"), tr("選取的圖層往上一層"), "up")
        button(tr("下移"), tr("選取的圖層往下一層"), "down")
        button(tr("群組", "layers"), tr("把選取的圖層放進一個群組（Ctrl+G）"), "group")
        button(tr("複製", "layers"), tr("複製選取的圖層"), "copy")
        button(tr("刪除"), tr("刪除選取的圖層"), "delete")
        lay.addWidget(bar_box)
        self.params_box = ParamList()               # a component's parameters (to the right)
        self.params_box.layout().setContentsMargins(0, 0, 0, 0)      # its title level with 圖層
        self.params_box.selectionPicked.connect(self.selectionPicked)
        self.params_box.paramUnbind.connect(self.paramUnbind)
        self.params_box.paramAction.connect(self.paramAction)
        self.params_box.defaultDropped.connect(self.defaultDropped)
        self.params_box.paramExpr.connect(self.paramExpr)
        self.params_box.paramAdd.connect(self.paramAdd)
        self.params = self.params_box.list
        self.split.addWidget(self.params_box)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        want = Qt.Horizontal if e.size().width() >= 640 else Qt.Vertical        # (a narrow panel: the parameters go under the layers)
        if self.split.orientation() != want:
            self._fit_params(want)
            self.split.setOrientation(want)

    def _fit_params(self, orientation=None):
        """Folded 參數 under the layers: no taller than its title row, the layers get the rest."""
        low = self.params_box.collapsed() and (orientation or self.split.orientation()) == Qt.Vertical
        self.params_box.setMaximumHeight(self.params_box.layout().sizeHint().height() if low else 16777215)

    def set_read_only(self, on):
        """Layers of something that cannot be changed here (page_rules.py). The list looks and is picked in as ever; what the window
        would refuse once it is done - a drag, a name typed, a menu's item - is refused as it begins (refused)."""
        self.read_only = self.list.read_only = on

    def rename_current(self):
        """F2: rename the one selected layer; False otherwise."""
        items = self.list.selectedItems()
        if len(items) != 1:
            return False
        self._rename(items[0])
        return True

    def _rename(self, it):
        """Rename a layer, the name field over its name in the row."""
        if self.read_only:
            self.refused.emit()
            return
        row = self.row_of(it)
        if isinstance(row, LayerRow):
            inplace.hint(row.name)
        self.renameRequested.emit(it.data(ROLE))

    # the menu's items a key does too (shortcuts.hint). 上移 / 下移 and 複製 have none: Ctrl+↑ / ↓ and 建立副本 do something else here
    menu_keys = {"rename": "edit.rename", "group": "edit.group", "delete": "edit.delete", "hidden": "play.hide_track",
                 "locked": "play.lock_track"}
    offers_component = True                      # the 轉為元件 button over a plain static compound (off in KiaseCut's own window)
    lays_out = False                             # 加入自動排版 is in the menu (the window does it: "auto_layout")
    expands_svg = False                          # 展開 SVG is in the menu (the window does it: "expand_svg")
    inner_flags = False                          # the keys of hidden / locked work on a layer inside a group too (else: on the group's row)

    def _menu(self, where):
        """Right-click on the selected layers: what the buttons do, and rename / hide / lock."""
        if self.read_only:
            self.refused.emit()
            return
        items = self.list.selectedItems()
        menu = Menu(self)
        keys = self.menu_keys
        if items:                                          # (several: all get the one name)
            a = menu.addAction(tr("重新命名") if len(items) == 1 else tr("全部重新命名（{n} 個）").format(n=len(items)),
                               lambda it=items[0]: self._rename(it))
            shortcuts.hint(a, keys.get("rename"))
        for text, action in ((tr("上移"), "up"), (tr("下移"), "down"), (tr("建立群組"), "group"), (tr("複製", "layers"), "copy"),
                             (tr("刪除"), "delete")):
            shortcuts.hint(menu.addAction(text, lambda a=action: self.actionRequested.emit(a)), keys.get(action))
        level = self._shown[0] if self._shown else None
        picked = [edit.find(level, it.data(ROLE))[1] for it in items] if level is not None else []
        if self.lays_out and picked and all(c["type"] not in ("audio", "filter") for c in picked) \
                and not (len(picked) == 1 and (picked[0].get("compound") or {}).get("auto_layout")):
            menu.addAction(tr("加入自動排版"), lambda: self.actionRequested.emit("auto_layout"))
        booleans = [c for c in picked if project.is_group(c) and (c.get("matte") or {}).get("boolean")]
        if booleans or sum(1 for c in picked if project.boolean_operand(c)) >= 2:     # 路徑運算 (非破壞性): a boolean group of them
            sub = menu.addMenu(tr("路徑運算"))
            now = {(c.get("matte") or {}).get("boolean") for c in booleans} if len(picked) == 1 else set()   # (more: a new one)
            for name, op in pentool.OPS:
                act = shortcuts.hint(sub.addAction(tr(name), lambda op=op: self.actionRequested.emit("bool:" + op)), keys.get("bool:" + op))
                act.setCheckable(True)
                act.setChecked(now == {op})
        if booleans:
            shortcuts.hint(menu.addAction(tr("轉成路徑"), lambda: self.actionRequested.emit("flatten")), keys.get("flatten"))
        if self.expands_svg and any(svgfile.can_expand(c) for c in picked):
            menu.addAction(tr("展開 SVG"), lambda: self.actionRequested.emit("expand_svg"))
        if level is not None:                               # 移入群組: one of the picture's groups
            ids = {it.data(ROLE) for it in items}
            skip = set(ids)
            for cid in ids:
                c = edit.find(level, cid)[1]
                if project.is_group(c):
                    skip |= {k["id"] for k in project.walk_clips(c["tracks"])}
            group_menu(menu, level, skip, lambda g: self.actionRequested.emit("into:" + g), (0, 1))
        if level is not None and components.is_component(level):
            menu.addSeparator()
            param_menu(menu, level, [edit.find(level, it.data(ROLE))[1] for it in items],
                       self.paramBind.emit, self.paramUnbind.emit)
            menu.addSeparator()
        mattes = [it.data(MATTE) for it in items if it.data(MATTE) is not None]
        if mattes:                                         # groups: their bottom object cuts the rest
            menu.addAction(tr("設為獨立（不再共用）"), lambda: self.actionRequested.emit("unique"))
            act = menu.addAction(tr("最下面的物件當遮罩"), lambda: self.actionRequested.emit("group_matte"))
            act.setCheckable(True)
            act.setChecked(all(m["on"] for m in mattes))
            if all(m["on"] for m in mattes):
                act = menu.addAction(tr("反轉遮罩"), lambda: self.actionRequested.emit("group_invert"))
                act.setCheckable(True)
                act.setChecked(all(m["invert"] for m in mattes))
        menu.addSeparator()
        tracks = [it.data(TRACK) for it in items]               # (track id, its switches)
        here = self.inner_flags or not any(it.data(PARENT) for it in items)
        for text, flag in ((tr("隱藏 / 顯示"), "hidden"), (tr("鎖定 / 解鎖"), "locked")):
            on = not all(t[1].get(flag) for t in tracks)         # all on: off, else on
            a = menu.addAction(text, lambda f=flag, on=on: self.flagsToggled.emit([t[0] for t in tracks], f, on))
            shortcuts.hint(a, keys.get(flag) if here else None)
        menu.exec(where)

    @staticmethod
    def _sig_of(obj):
        """Bytes that are the same for the same content (whichever dicts are one object: an undo makes new ones), or None."""
        out = io.BytesIO()
        pickler = pickle.Pickler(out, pickle.HIGHEST_PROTOCOL)
        pickler.fast = True
        try:
            pickler.dump(obj)
        except (ValueError, RecursionError, pickle.PicklingError, TypeError):
            return None
        return out.getvalue()

    def set_layers(self, level, selected_ids, primary, stamp=None, at_us=0):
        """Show the layers of level (a static compound's content), selection included. A row (its widget, its thumbnail)
        is made again only when what it shows changed: a pick only selects other rows, a move makes one row again. Every
        row was made anew each time - a thousand layers took 2 s for a pick, and as long for a move.
        stamp: the same as last time when level has not changed (a timeline can hold thousands of clips: they are not all looked
        through again for a pick). at_us: the time whose layers are not dimmed."""
        self._shown = (level, set(selected_ids), primary)
        was, self._stamp = self._stamp, None if stamp is None else (stamp, self.read_only, fonts.map_key(), frozenset(self.opened))
        if stamp is not None and was == self._stamp:
            self._filling = True
            try:
                self._pick(selected_ids, primary)
            finally:
                self._filling = False
            self.set_time(at_us)
            return
        comp = components.is_component(level)
        self.to_component.setVisible(self.offers_component and bool(level.get("static")) and not comp)
        self.params_box.setVisible(comp)                  # (only a component takes parameters: a plain compound, a timeline have no 參數)
        self.params_box.set_collapsed(False)
        self._fit_params()
        bound = components.bound(level) if comp else {}
        self.params_box.set_component(level)
        tracks = {c["id"]: t for t in project.all_tracks(level["tracks"]) for c in t["clips"]}
        entries = []                                      # [(clip, track, depth, parent, locked, opened, shown, mask)] in list order

        spans = []

        def walk(holder, depth, parent, base, inside, locked):
            masked = parent and project.group_matte(holder).get("on")
            bottom = next(iter(project.matte_tracks(holder["tracks"])), None) if masked else None
            for c in edit.layers(holder):
                t = tracks[c["id"]]
                lock = locked or project.locked(t)
                opened = c["id"] in self.opened if project.is_group(c) else None
                start = base + c["start_us"]
                span = max(start, inside[0]), min(start + c["duration_us"], inside[1])
                spans.append(span)
                entries.append((c, t, depth, parent, lock, opened, span[0] <= at_us < span[1],
                                project.group_matte(holder) if t is bottom else None))
                if opened:                                  # (its clips' times are its own)
                    walk(c, depth + 1, c["id"], start - c.get("source_start_us", 0), span, lock)
        walk(level, 0, "", 0, (-math.inf, math.inf), False)
        self._common = (level["width"], level["height"], fonts.map_key(), id(self.thumb))
        items = [self._item_of(*e) for e in entries]
        self._filling = True
        self._entries = entries
        self._at, self._spans, self._there = at_us, spans, [e[6] for e in entries]
        self._edges = sorted((t, i) for i, span in enumerate(spans) for t in span) if self.read_only else []
        try:
            same_rows = len(entries) == self.list.count() and \
                all(self.list.item(i).data(ROLE) == e[0]["id"] for i, e in enumerate(entries))
            lazy = len(entries) > LAZY_ROWS
            if same_rows:
                if not lazy:
                    self._todo = {}
                self._todo_of = (level, bound)
                for i, e in enumerate(entries):
                    it = self.list.item(i)
                    if items[i] != self._items[i]:
                        self._fill_item(it, items[i])
                    if i in self._todo:                     # (not made: nothing to compare, it is made from what is there now)
                        self._todo[i] = e
                        continue
                    sig = self._row_sig(bound, *e)
                    if sig is None or sig != self._row_sigs.get(i):
                        self._row_sigs[i] = sig
                        self.list.setItemWidget(it, self._row(it, level, bound, *e))
                    elif self.read_only:
                        self.list.itemWidget(it).show_there(self._there[i], True)
                self._items = items
                self._make_rows(now=True)
                self._pick(selected_ids, primary)
                return
            bar = self.list.verticalScrollBar().value()
            self._todo, self._todo_of = {}, (level, bound)
            self._row_sigs, self._items = {}, items
            self.list.clear()
            rows = []
            for i, e in enumerate(entries):
                it = QListWidgetItem()
                self._fill_item(it, items[i])
                it.setSizeHint(QSize(200, THUMB_H + 6))
                self.list.addItem(it)
                if lazy:
                    self._todo[i] = e
                else:
                    self._row_sigs[i] = self._row_sig(bound, *e)
                    rows.append((it, self._row(it, level, bound, *e)))
                it.setSelected(e[0]["id"] in selected_ids)
                if e[0]["id"] == primary:
                    self.list.setCurrentItem(it, QItemSelectionModel.NoUpdate)
            for it, row in rows:                            # (once all the rows are in: put in between, each widget laid
                self.list.setItemWidget(it, row)            # all the ones before it out again - 540 ms for a thousand, now 25)
            self.list.verticalScrollBar().setValue(bar)
            self._make_rows(now=True)
        finally:
            self._filling = False

    def set_time(self, at_us):
        """(read_only) The playhead is at at_us: the layers that came or went since the last time are lit or dimmed, no other is
        looked at (asked at every frame that is played)."""
        lo, hi = sorted((self._at, at_us))
        self._at = at_us
        a, b = (bisect.bisect_right(self._edges, (t, math.inf)) for t in (lo, hi))
        for i in {i for _t, i in self._edges[a:b]}:
            there = self._spans[i][0] <= at_us < self._spans[i][1]
            if there == self._there[i]:
                continue
            self._there[i] = there
            row = None if i in self._todo else self.list.itemWidget(self.list.item(i))
            if isinstance(row, LayerRow):
                row.show_there(there, True)

    def _row_sig(self, bound, c, t, depth, parent, lock, opened, shown, mask):
        shown = None if self.read_only else shown            # (read_only: it changes with the playhead, show_there)
        return self._sig_of((self._common, c, {k: v for k, v in t.items() if k != "clips"}, depth, parent, lock, opened, shown, mask, bound.get(c["id"], ())))

    def _pick(self, selected_ids, primary):
        """Select these rows of the list as it is."""
        current = None
        for i, e in enumerate(self._entries):
            it = self.list.item(i)
            on = e[0]["id"] in selected_ids
            if it.isSelected() != on:
                it.setSelected(on)
            if e[0]["id"] == primary:
                current = it
        if current is not None:
            self.list.setCurrentItem(current, QItemSelectionModel.NoUpdate)
        else:
            self.list.selectionModel().setCurrentIndex(QModelIndex(), QItemSelectionModel.NoUpdate)

    def _make_rows(self, also=(), now=False):
        """Make the rows not made yet that are in sight (and ROWS_AROUND round them), and rows also. (While set_layers fills
        the list - the scroll bar moving as it does - only when it asks: now.)"""
        if not self._todo or (self._filling and not now and not also):
            return
        lst = self.list
        n = lst.count()
        top = lst.indexAt(lst.viewport().rect().topLeft()).row()
        top = max(0, top if top >= 0 else lst.verticalScrollBar().value() * n // max(1, lst.verticalScrollBar().maximum() + 1))
        seen = lst.viewport().height() // (THUMB_H + 6 + 2 * lst.spacing()) + 1
        # The rows in sight now (and a few round them); the ROWS_AROUND further ones a few at a time once the program is
        # idle (_rows_around): a layer far off picked on the canvas made 50 rows at once, 260 ms before anything else went on.
        near = set(range(max(0, top - ROWS_NOW), min(n, top + seen + ROWS_NOW))) | set(also)
        around = set(range(max(0, top - ROWS_AROUND), min(n, top + seen + ROWS_AROUND))) - near
        made = False
        level, bound = self._todo_of
        for i in sorted(near & self._todo.keys()):
            e = self._todo.pop(i)
            self._row_sigs[i] = self._row_sig(bound, *e)
            it = lst.item(i)
            lst.setItemWidget(it, self._row(it, level, bound, *e))
            made = True
        self._around = sorted(around & self._todo.keys())
        if self._around:
            self._around_timer.start()
        if made:
            self.rowsMade.emit()

    def _rows_around(self):
        """A few more of the rows round what is in sight (see _make_rows), and the rest on the next turn."""
        if self._filling or self._todo_of is None:
            return
        lst = self.list
        level, bound = self._todo_of
        todo, self._around = self._around[:ROWS_STEP], self._around[ROWS_STEP:]
        made = False
        for i in todo:
            if i in self._todo and i < lst.count():
                e = self._todo.pop(i)
                self._row_sigs[i] = self._row_sig(bound, *e)
                it = lst.item(i)
                lst.setItemWidget(it, self._row(it, level, bound, *e))
                made = True
        if self._around:
            self._around_timer.start()
        if made:
            self.rowsMade.emit()

    def remake_row(self, cid):
        """Make the row of layer cid again, as it is (what it shows changed without the layer changing: its thumbnail)."""
        i = next((i for i, e in enumerate(self._entries) if e[0]["id"] == cid), None)
        if i is None or i in self._todo or i >= self.list.count() or self._todo_of is None:
            return
        it = self.list.item(i)
        level, bound = self._todo_of
        row = self.list.itemWidget(it)
        if isinstance(row, LayerRow) and self.thumb:        # (only its picture: the row stays, 4 ms less at every edit)
            thumb = self.thumb(self._entries[i][0], level)
            if thumb is not None:
                row.pic.setPixmap(thumb)
                return
        was = it.isSelected()
        self.list.setItemWidget(it, self._row(it, level, bound, *self._entries[i]))
        if it.isSelected() != was:
            it.setSelected(was)
        self.rowsMade.emit()

    def row_of(self, it):
        """The row of list item it (made now if it was not yet)."""
        i = self.list.row(it)
        if i in self._todo:
            self._make_rows(also=(i,), now=True)
        return self.list.itemWidget(it)

    @staticmethod
    def _item_of(c, t, _depth, parent, lock, _opened, _shown, _mask):
        """What the list's item of a layer holds: {role: value}, whether it is locked."""
        return {ROLE: c["id"], NAME: clip_name(c), TRACK: (t["id"], {"hidden": bool(t.get("hidden")), "locked": bool(t.get("locked"))}),
                PARENT: parent, KIND: c["type"],
                MATTE: {k: bool(project.group_matte(c).get(k)) for k in ("on", "invert")} if project.is_group(c) else None}, lock

    @staticmethod
    def _fill_item(it, item):
        data, lock = item
        for role, value in data.items():
            it.setData(role, value)
        flags = it.flags()
        it.setFlags(flags & ~Qt.ItemIsSelectable if lock else flags | Qt.ItemIsSelectable)

    def _row(self, it, level, bound, c, t, depth, parent, lock, opened, shown, mask):
        row = LayerRow(c, t, shown, depth, self.thumb(c, level) if self.thumb else None, opened, mask, bound.get(c["id"], ()))
        if self.read_only:
            row.show_there(self._there[self.list.row(it)], True)
        row.eye.clicked.connect(lambda _=False, t=t: self.flagToggled.emit(t["id"], "hidden", not t.get("hidden")))
        row.lock.clicked.connect(lambda _=False, t=t: self.flagToggled.emit(t["id"], "locked", not t.get("locked")))
        if row.arrow is not None:
            row.arrow.clicked.connect(lambda _=False, g=c["id"]: self.toggle_group(g))
        return row

    def toggle_group(self, gid):
        """Open or close a group in the list."""
        self.opened ^= {gid}
        if self._shown:
            cur = self.list.currentItem()
            self.set_layers(self._shown[0], {it.data(ROLE) for it in self.list.selectedItems()},
                            cur.data(ROLE) if cur is not None else None)
            self.rowsMade.emit()                 # (its own filling of the list: whoever dresses the rows - KiaseDesign's icons -
            #                                      is told, as when they are made coming in sight)

    def _selected(self):
        if self._filling:
            return
        ids = {it.data(ROLE) for it in self.list.selectedItems()}
        cur = self.list.currentItem()
        primary = cur.data(ROLE) if cur is not None and cur.data(ROLE) in ids else next(iter(ids), None)
        self.selectionPicked.emit(ids, primary)
