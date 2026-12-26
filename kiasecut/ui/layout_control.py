"""自動排版 in the main window: the section of a group (or a component) in the inspector - add it, its settings, take it away - the
one of a layer in a layout, and 加入自動排版 of the right-click menus. The layout itself is layoutrun.py's; the fields are
layoutfields.py's, KiaseDesign's too."""
import math

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from .. import edit, grouppivot, layoutrun, layoutslide, project
from ..i18n import N_, tr
from .layoutfields import LayerFields, LayoutFields

US = 1_000_000
ADD, REMOVE, CHANGE = N_("加入自動排版"), N_("移除自動排版"), N_("自動排版")
ORDER = N_("圖層順序")


class LayoutControl(QObject):
    def __init__(self, win, inspector):
        super().__init__(win)
        self.win, self.inspector = win, inspector
        self.cid = None
        inspector.layout_control = self
        win.preview.layoutDropped.connect(self.dropped)

    # -- the fields: the inspector keeps the forms it made and changes between them, so they are asked of the one it shows --------
    def _fields(self, start, keys):
        held = self.inspector.widgets
        return {k: held[start + k] for k in keys if start + k in held}

    @property
    def own(self):
        """The settings of its own layout (LayoutFields), or None."""
        return self.inspector.widgets.get("layout_own")

    @property
    def layer(self):
        """Those of a layer in a layout (LayerFields), or None."""
        return self.inspector.widgets.get("layout_layer")

    @property
    def room(self):
        """"w" / "h": how big the layer counts (not a shape's: its own size is above)."""
        return self._fields("layout_room_", ("w", "h"))

    @property
    def slide(self):
        """The 補位動畫 rows."""
        return self._fields("layout_", ("slide_us", "slide_curve", "early"))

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
        held = self.inspector.widgets
        got = self.shape(self.win.timeline.selected_clips())
        if got is None:
            return
        can, has, child = got
        if can:
            form.addRow(section(tr("自動排版")))
            b = QPushButton(tr("移除自動排版") if has else tr("加入自動排版"))
            b.clicked.connect(lambda: self.remove() if has else self.add([self.cid]))
            if has:
                own = held["layout_own"] = LayoutFields(self._spin(self.change), combo=ComboBox)
                own.changed.connect(self.change)
                form.addRow(own)
                self._build_slide(form, ComboBox)
            form.addRow("", b)
            held["layout_button"] = b
        if child:
            form.addRow(section(tr("在自動排版裡")))
            layer = held["layout_layer"] = LayerFields(combo=ComboBox)
            layer.changed.connect(self.change_layer)
            form.addRow(layer)
            if child != "asset":
                row = QWidget()
                lay = QHBoxLayout(row)
                lay.setContentsMargins(0, 0, 0, 0)
                make = self._spin(lambda axis, v: self.change_layer("room:" + axis, v))
                for axis in ("w", "h"):
                    box, held["layout_room_" + axis] = make(axis, axis.upper(), 0.1, 100000, " px")
                    lay.addWidget(box, 1)
                form.addRow(tr("佔的大小"), row)

    def _build_slide(self, form, combo):
        """補位動畫: how long what moves takes to its new place, along which curve, and when the others make room for a layer that comes."""
        from .curvefield import CurveField
        box, sp = self._spin(lambda key, v: self.change(key, round(v * US)))("slide_us", "", 0.0, 10.0, tr(" 秒"))
        sp.setDecimals(2)
        sp.setSingleStep(0.05)
        form.addRow(tr("動畫長度"), box)
        curve = CurveField(compact=True)
        curve.changed.connect(lambda keys: self.change("slide_curve", keys))
        form.addRow(QLabel(tr("緩動曲線")))
        form.addRow(curve)
        early = combo()
        early.addItem(tr("提早讓位"), True)
        early.addItem(tr("出現時才讓"), False)
        early.activated.connect(lambda i: self.change("early", early.itemData(i)))
        form.addRow(tr("新圖層進場"), early)
        self.inspector.widgets.update(layout_slide_us=sp, layout_slide_curve=curve, layout_early=early)

    def show(self, clips):
        """Fill the rows in from the selected clip."""
        self.cid = clips[0]["id"] if len(clips) == 1 else None
        if self.cid is None:
            return
        c, slide, room = clips[0], self.slide, self.room
        if self.own is not None:
            comp = c.get("compound") or {}
            s = comp.get("auto_layout") or {}
            self.own.fill(s, project.is_group(c))
            if not slide["slide_us"].hasFocus():
                slide["slide_us"].show_value(layoutslide.length(s) / US)
            slide["slide_curve"].set_value(s.get("slide_curve") or layoutslide.EASE)
            slide["early"].setCurrentIndex(0 if s.get("early") else 1)
        if self.layer is not None:
            own = c.get("layout") or {}
            self.layer.fill(own)
            for field in room.values():
                field.setEnabled(not own.get("absolute"))
            if room:
                try:
                    home = self._home()
                    size = layoutrun.own_size(home.clip, home.W, home.H, home.time_of(home.clip), home.fps)
                except edit.EditError:
                    return
                for axis, v in zip(("w", "h"), size):
                    if not room[axis].hasFocus():
                        room[axis].show_value(round(v, 1))

    def _home(self):
        return layoutrun.Home(self.win.proj, self.win.container(), self.cid, self.win.playhead_us())

    # -- the canvas ----------------------------------------------------------------------------------------------------------
    def own_numbers(self, level, cid, vals):
        """What to set on layer cid, which a layout places, for it to be seen with vals (what was dragged on the canvas): its 相對位置
        for a position - none when it was turned, sized or its pivot moved: it does that where it is."""
        if not ("x" in vals or "y" in vals):
            return vals
        out = {k: v for k, v in vals.items() if k not in ("x", "y")}
        if out:
            return out
        place = layoutrun.Home(self.win.proj, level, cid, self.win.playhead_us()).solve(slide=True)[0].get(cid)
        if place is None:                                    # (not there at the playhead)
            return {}
        return {"lay_" + k: round(vals[k] - at, 6) for k, at in zip(("x", "y"), place) if k in vals and at is not None}

    def dropped(self, cid, at):
        """Layer cid was dragged and let go at `at` (px of its group's canvas): it goes to the place of the layer there, or back to its own."""
        win = self.win
        try:
            other = layoutrun.layer_at(win.proj, win.container(), cid, at.x(), at.y(), win.playhead_us())
        except edit.EditError:                               # (gone meanwhile)
            other = None
        win.cancel_live("preview")
        if other is not None:
            win.apply_root(ORDER, lambda root: layoutrun.put_at(root, win.container(root), cid, other))

    # -- the edits ---------------------------------------------------------------------------------------------------------
    def _apply(self, label, fn, merge=None, select=None):
        win, t = self.win, self.win.playhead_us()
        return win.apply_root(label, lambda root: fn(root, win.container(root), t), merge=merge, select=select)

    def add(self, ids):
        """加入自動排版: to the one group or component picked, else to a new group of the clips picked."""
        ids, told = list(ids), {}

        def fn(root, level, t):
            picked = [edit.find(level, cid)[1] for cid in ids]
            if len(picked) == 1 and layoutrun.can_have(picked[0]):
                return layoutrun.add(root, level, picked[0]["id"], t)
            c = layoutrun.add(root, level, edit.make_group(root, level, ids, told=told)["id"], t)
            return grouppivot.place(root, level, c["id"], t)         # (its layers have gone to their places in the layout)
        got = self._apply(ADD, fn, select=lambda c: c["id"])
        if got is not None:
            self.win.group_sound.say(told)
        return got

    def remove(self):
        cid = self.cid
        self._apply(REMOVE, lambda root, level, t: layoutrun.remove(root, level, cid, t))

    def convert(self, label, kids, fn, leave=True):
        """apply_root(label, fn), an edit that makes compounds kids something no layout goes with: theirs are taken away first (leave),
        the layers staying where they are seen. In the layout they are in themselves they take the room they took."""
        win, t = self.win, self.win.playhead_us()
        had = [k for k in kids if layoutrun.on(win.proj["compounds"].get(k))]
        seen = lambda: layoutrun.spots(win.proj, win.container(), t)
        was = seen() if had else {}
        there = [c for tr in project.all_tracks(win.container()["tracks"]) for c in tr["clips"] if c.get("compound_id") in had]
        runs = any(self._runs(win.proj["compounds"][k]) for k in had) or any(layoutrun.component_varies(c) for c in there)

        def do(root):
            level = win.container(root)
            held = layoutrun.rooms(root, kids, level, t)
            for k in kids if leave else ():
                layoutrun.leave(root, k, level, t)
            got = fn(root)
            layoutrun.keep_rooms(root, held)
            return got
        got = win.apply_root(label, do)
        if had and not any(layoutrun.on(win.proj["compounds"].get(k)) for k in had):
            now = seen()
            if set(now) != set(was) or any(math.dist(a, b) > 0.5 for k in was for a, b in zip(was[k], now[k])):
                self.say_removed("moved")
            else:
                self.say_removed("" if not runs else "playhead" if there else "begins")
        return got

    @staticmethod
    def _runs(comp):
        """Whether the layout of compound comp is not the same all along."""
        return not comp.get("static") and layoutrun.varies(comp["tracks"], comp.get("duration_us") or 0, comp.get("matte"))

    def from_library(self, pack, placed):
        """A compound of the Library was put in (placed; None: it was not). A group comes as a compound clip, its layout taken away."""
        comp = pack["compounds"][pack["root"]]
        if placed is not None and layoutrun.on(comp) and not comp.get("component"):
            self.say_removed("begins" if self._runs(comp) else "")

    def say_removed(self, how=""):
        """how: "" - nothing moved; "playhead" / "begins" - its layers are as they were at the playhead, or as each first shows, all along
        now; "moved"."""
        self.win.statusBar().showMessage({
            "": tr("自動排版已移除，圖層留在原來的位置（可以復原）"),
            "playhead": tr("自動排版已移除，圖層留在播放頭這一格的位置（可以復原）"),
            "begins": tr("自動排版已移除，圖層留在剛出現時的位置（可以復原）"),
            "moved": tr("自動排版已移除，圖層的位置有改變（可以復原）")}[how], 6000)

    def change(self, key, v):
        cid = self.cid
        self._apply(CHANGE, lambda root, level, t: layoutrun.change(root, level, cid, key, v, t), merge=f"layout:{cid}:{key}")

    def change_layer(self, key, v):
        cid = self.cid
        self._apply(CHANGE, lambda root, level, t: layoutrun.change_layer(root, level, cid, key, v, t), merge=f"layer:{cid}:{key}")
