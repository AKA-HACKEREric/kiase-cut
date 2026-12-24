"""自動排版 in the main window: the section of a group (or a component) in the inspector - add it, its settings, take it away - the
one of a layer in a layout, and 加入自動排版 of the right-click menus. The layout itself is layoutrun.py's; the fields are
layoutfields.py's, KiaseDesign's too."""
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from .. import edit, layoutrun, project
from ..i18n import N_, tr
from .layoutfields import LayerFields, LayoutFields

ADD, REMOVE, CHANGE = N_("加入自動排版"), N_("移除自動排版"), N_("自動排版")


class LayoutControl(QObject):
    def __init__(self, win, inspector):
        super().__init__(win)
        self.win, self.inspector = win, inspector
        self.own = self.layer = None           # the fields of the form that is shown (LayoutFields, LayerFields), or None
        self.room = {}                         # "w" / "h": how big the layer counts (not a shape's: its own size is above)
        self.cid = None
        inspector.layout_control = self

    # -- what is picked ----------------------------------------------------------------------------------------------------
    def _parent(self, cid):
        """The compound whose layout clip cid is in (its group's, the open component's), or None."""
        level = self.win.container()
        try:
            gid = edit.layer_parent(level, cid)
            comp = edit.find(level, gid)[1].get("compound") if gid else level
        except edit.EditError:
            return None
        return comp if (comp or {}).get("auto_layout") and (gid or comp.get("component")) else None

    def shape(self, clips):
        """What the inspector's form depends on here: (the clip can have a layout, it has one, it is a layer in one and takes no size of its
        own there)."""
        if len(clips) != 1 or self.win.proj is None:
            return None
        c = clips[0]
        can = layoutrun.can_have(c)
        return can, can and bool((c.get("compound") or {}).get("auto_layout")), \
            self._parent(c["id"]) is not None and c["type"] not in ("audio", "filter") and ("asset" if c.get("asset") else "layer")

    # -- the form ----------------------------------------------------------------------------------------------------------
    def _spin(self, slot):
        from .inspector import SpinBox

        def make(key, label, lo, hi, suffix):
            box, sp = QWidget(), SpinBox()
            lay = QHBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(4)
            if label:
                lay.addWidget(QLabel(label))
            sp.set_limits(lo, hi, lo, hi)
            sp.setDecimals(1)
            sp.setSingleStep(1.0)
            sp.setSuffix(suffix)
            sp.edited.connect(lambda v: slot(key, float(v)))
            lay.addWidget(sp, 1)
            return box, sp
        return make

    def build(self, form, section):
        """The rows of what is picked, into the inspector's form. section(title): a heading."""
        from .inspector import ComboBox
        self.own = self.layer = None
        self.room = {}
        got = self.shape(self.win.timeline.selected_clips())
        if got is None:
            return
        can, has, child = got
        if can:
            form.addRow(section(tr("自動排版")))
            b = QPushButton(tr("移除自動排版") if has else tr("加入自動排版"))
            b.clicked.connect(lambda: self.remove() if has else self.add([self.cid]))
            if has:
                self.own = LayoutFields(self._spin(self.change), combo=ComboBox)
                self.own.changed.connect(self.change)
                form.addRow(self.own)
            form.addRow("", b)
            self.inspector.widgets["layout_button"] = b
        if child:
            form.addRow(section(tr("在自動排版裡")))
            self.layer = LayerFields(combo=ComboBox)
            self.layer.changed.connect(self.change_layer)
            form.addRow(self.layer)
            if child != "asset":
                row = QWidget()
                lay = QHBoxLayout(row)
                lay.setContentsMargins(0, 0, 0, 0)
                make = self._spin(lambda axis, v: self.change_layer("room:" + axis, v))
                for axis in ("w", "h"):
                    box, self.room[axis] = make(axis, axis.upper(), 0.1, 100000, " px")
                    lay.addWidget(box, 1)
                form.addRow(tr("佔的大小"), row)

    def show(self, clips):
        """Fill the rows in from the selected clip."""
        self.cid = clips[0]["id"] if len(clips) == 1 else None
        if self.cid is None:
            return
        c = clips[0]
        if self.own is not None:
            comp = c.get("compound") or {}
            self.own.fill(comp.get("auto_layout") or {}, project.is_group(c))
        if self.layer is not None:
            own = c.get("layout") or {}
            self.layer.fill(own)
            for field in self.room.values():
                field.setEnabled(not own.get("absolute"))
            if self.room:
                try:
                    home = self._home()
                    size = layoutrun.own_size(home.clip, home.W, home.H, home.time_of(home.clip), home.fps)
                except edit.EditError:
                    return
                for axis, v in zip(("w", "h"), size):
                    if not self.room[axis].hasFocus():
                        self.room[axis].show_value(round(v, 1))

    def _home(self):
        return layoutrun.Home(self.win.proj, self.win.container(), self.cid, self.win.playhead_us())

    # -- the edits ---------------------------------------------------------------------------------------------------------
    def _apply(self, label, fn, merge=None, select=None):
        win, t = self.win, self.win.playhead_us()
        return win.apply_root(label, lambda root: fn(root, win.container(root), t), merge=merge, select=select)

    def add(self, ids):
        """加入自動排版: to the one group or component picked, else to a new group of the clips picked."""
        ids = list(ids)

        def fn(root, level, t):
            picked = [edit.find(level, cid)[1] for cid in ids]
            c = picked[0] if len(picked) == 1 and layoutrun.can_have(picked[0]) else edit.make_group(root, level, ids)
            return layoutrun.add(root, level, c["id"], t)
        return self._apply(ADD, fn, select=lambda c: c["id"])

    def remove(self):
        cid = self.cid
        self._apply(REMOVE, lambda root, level, t: layoutrun.remove(root, level, cid, t))

    def change(self, key, v):
        cid = self.cid
        self._apply(CHANGE, lambda root, level, t: layoutrun.change(root, level, cid, key, v, t), merge=f"layout:{cid}:{key}")

    def change_layer(self, key, v):
        cid = self.cid
        self._apply(CHANGE, lambda root, level, t: layoutrun.change_layer(root, level, cid, key, v, t), merge=f"layer:{cid}:{key}")
