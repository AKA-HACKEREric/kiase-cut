"""KiaseDesign's editing session: kiasecut.session.Session (the library's editing session layer) and what only a design
app has - pages, a page's artboards and pasteboard (the open level is one of them; the canvas shows them all), the artboard
itself picked, layers moved between them, the frame time-varying effects are frozen at.

What comes from the library (it was MainWindow's, kiasecut/ui/main_window.py, and this file had a copy of it):
the document and its undo history (Session.proj / history / run / undo / redo), the open level (path_ids =
[OPEN_PREFIX + the artboard's compound id], container(), view(); a static level is flattened by run()) and the
selection (session.Selection, shared by the canvas, the layer list and the right panel), the values being dragged
(Session.set_live / shown_view). WALLS.md #2, #3, #4.
"""
import math

from PySide6.QtCore import Signal

from kiasecut import edit
from kiasecut.session import OPEN_PREFIX, Session

from . import document


class DesignSession(Session):
    changed = Signal()                       # the document changed (an edit, an undo, a redo, another page)
    selectionChanged = Signal()              # the selection changed (ids, primary, the artboard picked)

    def __init__(self, root, kid):
        super().__init__(root, [OPEN_PREFIX + kid])
        self.selection.changed.connect(self.selectionChanged)
        self.artboard_selected = False       # the artboard itself picked (its label): the right panel shows its values
        self.more_boards = []                # other artboards of the page picked with it (Shift / Ctrl + click), in order
        self.new_fill = None                 # a new artboard's fill ("#rrggbb", "" transparent; None: document.ARTBOARD_FILL)
        self._page_id = (self.page or {}).get("id")     # the page shown (found again by it when an undo takes the open level away)
        self._moved_to = None                # (rehome: the level an edit moved the selection to)
        self.frame_us = 0                    # the time drawn (KiaseDesign is static). Only 0 works today: a static compound's
        #                                     layers last one frame from 0 (WALLS.md #7); the chosen frame is stored (frame)

    root = property(lambda self: self.proj)                                   # the document
    kid = property(lambda self: self.path_ids[0][len(OPEN_PREFIX):])          # the open level: an artboard or a pasteboard of the page shown (a compound id)
    selected_ids = property(lambda self: self.selection.ids)
    primary = property(lambda self: self.selection.primary)

    # -- pages and their levels (KiaseCut has none: document.py - each artboard is a static compound, root["pages"] lists them;
    #    WALLS.md #10). The canvas shows a whole page; the open level (kid) is the one of its artboards - or its pasteboard -
    #    being edited: the one last clicked in, the one that holds the selection --------------------------------------------
    @property
    def page(self):
        """The page shown: the open level's."""
        return document.page_of(self.root, self.kid) or next(iter(document.pages(self.root)), None)

    def pages(self):
        """[(page id, page name)] of the pages (a component's is not one)."""
        return [(pg["id"], pg["name"]) for pg in document.pages(self.root)
                if not pg.get("component") and document.first_level(self.root, pg)]

    # -- components: each on a page of its own (document.make_component); editing one opens it, done goes back -------------
    def editing(self):
        """The component being edited (its compound id: the open level), or None."""
        pg = self.page
        return pg.get("component") if document.is_component_page(pg) else None

    def edit_component(self, comp_kid):
        """Open component comp_kid to edit it; leave_component() goes back to where this was."""
        if comp_kid not in document.components(self.root) or comp_kid == self.kid:
            return False
        if not self.editing():
            self._came_from = self.kid
        return self.set_level(comp_kid)

    def leave_component(self):
        """Back from editing a component to the level it was opened from (else the first artboard)."""
        if not self.editing():
            return False
        back = getattr(self, "_came_from", None)
        if back not in self.root.get("compounds", {}) or document.is_component(self.root, back):
            back = document.first_level(self.root)
        return self.set_level(back)

    def set_page(self, page_id):
        """Show the page page_id (the id of one of its artboards will do): its first artboard open."""
        root = self.root
        pg = next((g for g in document.pages(root) if g["id"] == page_id), None) or document.page_of(root, page_id)
        if pg is not None and pg is not self.page:
            kid = document.first_level(root, pg)
            if kid is None:                                  # (a page with nothing at all yet: its pasteboard made)
                kid = self.root_edit("頁面", lambda r: document.pasteboard(r, next(g for g in document.pages(r) if g["id"] == pg["id"])))
            self.set_level(kid)

    def add_page(self):
        """A new empty page (no artboard: its pasteboard), opened."""
        def fn(root, _lvl):
            return document.add_page(root, empty=True)["pasteboard"]
        kid = self.apply_root("新增頁面", fn)
        if kid:
            self.set_level(kid)
        return kid

    def duplicate_page(self):
        """複製頁面: a copy of the page shown (document.duplicate_page) right after it, opened. None while a component is edited."""
        if self.editing():
            return None
        pid = self.page["id"]
        kid = self.root_edit("複製頁面", lambda root: document.first_level(root, document.duplicate_page(root, pid), True))
        if kid:
            self.set_level(kid)
        return kid

    def set_level(self, kid, artboard=False):
        """Level kid (an artboard, a pasteboard) open: what the canvas edits. artboard: the artboard itself picked.
        Nothing of another level stays selected. Whether it was another one."""
        if kid == self.kid or kid not in self.root.get("compounds", {}):
            if artboard and kid == self.kid:
                self.select_artboard()
            return False
        self._path_ids = [OPEN_PREFIX + kid]              # (one `changed` below, not levelChanged and it)
        self.live = None
        self.more_boards = []
        self.artboard_selected = bool(artboard) and not document.is_pasteboard(self.root, kid)
        self._page_id = (self.page or {}).get("id")
        self.selection.blockSignals(True)
        self.selection.clear()
        self.selection.blockSignals(False)
        self.levelChanged.emit()
        self.selectionChanged.emit()
        self.changed.emit()
        return True

    def levels(self):
        """The page's levels from the bottom up (document.levels)."""
        pg = self.page
        return document.levels(self.root, pg) if pg else []

    def boards(self):
        """The page's artboards from the bottom up."""
        pg = self.page
        return document.artboard_ids(self.root, pg) if pg else []

    def on_pasteboard(self):
        return document.is_pasteboard(self.root, self.kid)

    def origin(self, kid=None):
        """Where level kid (the open one) is on the page: its top left corner, px."""
        return document.origin(self.root, self.kid if kid is None else kid)

    # -- artboards (one undo step each) ---------------------------------------------------------------
    def root_edit(self, label, fn, merge=None):
        """fn(root) as one undo step (Session.run: the open level flattened after it); None when the edit is refused."""
        self._moved_to = None
        try:
            out = self.run(label, fn, merge=merge)
        except edit.EditError:
            return None
        self._after_edit()
        return out

    def _after_edit(self):
        """What follows an edit: the level it moved the selected layers to (rehome) is open, they are still selected; what
        went away leaves the selection; the views are told."""
        kid, self._moved_to = self._moved_to, None
        if kid and kid != self.kid and kid in self.root.get("compounds", {}):
            self._path_ids = [OPEN_PREFIX + kid]
            self.artboard_selected = False
            self.levelChanged.emit()
        self._page_gone()
        self.prune_selection()
        self.changed.emit()

    def add_artboard(self, size, at=None):
        """A new artboard on the page shown (at: its top left corner; None: where it covers no other), open and picked. None
        while a component is edited (its page holds it alone)."""
        if self.editing():
            return None
        pid, beside = self.page["id"], self.kid
        fill = self.new_fill

        def fn(root):
            kid = document.new_artboard(root, next(g for g in document.pages(root) if g["id"] == pid), size, at,
                                        beside=beside if beside in document.artboard_ids(root) else None)
            if fill is not None:
                root["compounds"][kid]["design_fill_on"] = bool(fill)
                if fill:
                    root["compounds"][kid]["design_fill"] = fill[:7]
            return kid
        kid = self.root_edit("新增畫板", fn)
        if kid:
            self.set_level(kid, artboard=True)
        return kid

    def delete_artboard(self, kid=None):
        """Artboard kid (the open one) with its layers; the one under it is open then (the last one: the pasteboard). Whether
        it went."""
        kid = self.kid if kid is None else kid
        return kid in self.boards() and self.delete_artboards([kid])

    def duplicate_artboard(self, kid=None):
        kid = self.kid if kid is None else kid
        if kid not in self.boards() or self.editing():
            return None
        new = self.root_edit("複製畫板", lambda root: document.duplicate_artboard(root, kid))
        if new:
            self.set_level(new, artboard=True)
        return new

    def move_artboard(self, kid, x, y, merge=None):
        return self.root_edit("移動畫板", lambda root: document.move_artboard(root, kid, x, y) or True, merge) is not None

    def move_artboards(self, places):
        """Several artboards moved in one edit: places [(kid, x, y)]."""
        def fn(root):
            for kid, x, y in places:
                document.move_artboard(root, kid, x, y)
            return True
        return self.root_edit("移動畫板", fn) is not None

    def delete_artboards(self, kids):
        """The artboards kids (one edit) - all of them too: the page's pasteboard is open then. Whether any went."""
        boards = self.boards()
        kids = [k for k in kids if k in boards]
        if not kids:
            return False
        left = [k for k in boards if k not in kids]
        pid = self.page["id"]
        self.artboard_selected = False
        self.more_boards = []
        self.selection.clear()

        def fn(root):
            pg = next(g for g in document.pages(root) if g["id"] == pid)
            self._path_ids = [OPEN_PREFIX + (left[-1] if left else document.pasteboard(root, pg))]
            for kid in kids:
                document.delete_artboard(root, kid)
            return True
        return self.root_edit("刪除畫板", fn) is not None

    def duplicate_artboards(self, kids):
        """Copies of the artboards kids (one edit), picked."""
        if self.editing():
            return []
        boards = self.boards()
        kids = [k for k in kids if k in boards]
        made = self.root_edit("複製畫板", lambda root: [document.duplicate_artboard(root, k) for k in kids] or None)
        if made:
            self.pick_boards(made, made[0])
        return made or []

    def resize_artboard(self, kid, size, at=None, merge=None):
        return self.root_edit("畫板", lambda root: document.resize_artboard(root, kid, size, at) and True, merge) is not None

    def rename_artboard(self, kid, name):
        name = str(name).strip()
        if not name or name == self.root["compounds"][kid].get("name"):
            return False
        return self.root_edit("重新命名", lambda root: root["compounds"][kid].update(name=name) or True) is not None

    def order_artboards(self, kids_top_first):
        pid = self.page["id"]
        return self.root_edit("畫板順序", lambda root: document.order_artboards(
            root, next(g for g in document.pages(root) if g["id"] == pid), kids_top_first) or True) is not None

    def home_of(self, ids):
        """The level the layers ids of the open level belong on, by where the middle of them all is on the page: the
        artboard it is on, else the pasteboard (None when the page has none yet)."""
        ext = document.extents([b for b in document.boxes(self.level(), self.frame_us, only=ids) if b.clip["id"] in ids])
        if ext is None:
            return self.kid
        ox, oy = self.origin()
        at = document.artboard_at(self.root, self.page, ox + (ext[0] + ext[2]) / 2, oy + (ext[1] + ext[3]) / 2)
        return at if at is not None else document.pasteboard(self.root, self.page, make=False)

    def rehome(self, root, ids):
        """(inside an edit) The layers ids of the open level - its own, not those in its groups - moved to the level they
        now lie on (home_of), in place on the page. The level they are on after it, or None when they stay."""
        lvl = self.container(root)
        own = [c for c in edit.layers(lvl) if c["id"] in set(ids)]
        if not own or len(own) != len(set(ids)) or self.editing():
            return None                                  # (a component's layers stay in it wherever they are put)
        pg = document.page_of(root, self.kid)
        home = self.home_of({c["id"] for c in own})
        if home == self.kid:
            return None
        dst = document.move_layers(root, pg, self.kid, [c["id"] for c in own], home)
        self._moved_to = dst
        return dst

    def move_selection_to(self, dst):
        """The selected layers of the open level put on level dst (None: the pasteboard), one undo step; dst is open then,
        the layers still selected."""
        ids = [c["id"] for c in edit.layers(self.level()) if c["id"] in self.selection.ids]
        if not ids:
            return None
        src, pid = self.kid, self.page["id"]
        def fn(root):
            self._moved_to = document.move_layers(root, next(g for g in document.pages(root) if g["id"] == pid), src, ids, dst)
            return self._moved_to
        return self.root_edit("移動圖層", fn)

    @property
    def frame(self):
        """The frame time-varying effects are frozen at, as the file stores it (document.frame)."""
        return document.frame(self.root)

    # -- the open level (Session.container / view) ---------------------------------------------------
    def level(self, root=None):
        """The artboard: the static compound being edited."""
        return self.container(root)

    def view(self):
        """Session.view() of the artboard, drawn on a clear background (the canvas puts the artboard's fill under it)."""
        return dict(super().view(), clear_under=True)

    def clip(self, cid):
        try:
            return edit.find(self.level(), cid)[1]
        except (edit.EditError, KeyError):
            return None

    # -- edits (Session.run: the history, a static level flattened) ---------------------------------
    def apply(self, label, fn, *args, merge=None, rehome=None):
        """fn(level, *args) as one undo step. rehome: ids of layers of the open level the edit moves - in the same step
        they go to the artboard (or the pasteboard) they then lie on, which is open after it."""
        self._moved_to = None

        def run(root, *a):
            out = fn(self.container(root), *a)
            if rehome:
                self.rehome(root, rehome)
            return out
        try:
            out = self.run(label, run, args, merge)
        except edit.EditError:
            return None
        self._after_edit()
        return out

    def apply_root(self, label, fn, *args):
        """fn(root, level, *args): an edit that needs the whole project (make_group looks compounds up in it)."""
        return self.apply(label, lambda lvl, *a: fn(self.root, lvl, *a), *args)

    def _page_gone(self):
        """An undo (or a delete) took the open level away: the first artboard of the page it was on, else of the document."""
        if self.kid not in self.root.get("compounds", {}):
            pg = next((g for g in document.pages(self.root) if g["id"] == self._page_id), None)
            kid = (document.first_level(self.root, pg) if pg else None) or document.first_level(self.root)
            self._path_ids = [OPEN_PREFIX + kid]
            self.artboard_selected = False
            self.levelChanged.emit()
        self._page_id = (self.page or {}).get("id")

    def undo(self):
        label = super().undo()
        self._page_gone()
        if label is not None:
            self.prune_selection()
            self.changed.emit()
        return label

    def redo(self):
        label = super().redo()
        self._page_gone()
        if label is not None:
            self.prune_selection()
            self.changed.emit()
        return label

    def run(self, label, fn, args=(), merge=None):
        """Session.run, and every 自動排版 of the open level laid out again in the same step (what is stored is what is
        drawn and picked: autolayout.relayout)."""
        from kiasecut import autolayout

        def laid(root, *a):
            out = fn(root, *a)
            try:
                lvl = self.container(root)
            except (edit.EditError, KeyError):
                return out
            fps = root.get("fps", 30)
            autolayout.relayout(lvl, self.frame_us, fps)
            size = autolayout.frame_of(lvl)                # (a component that hugs: its canvas as big as its frame)
            if size is not None and (abs(size[0] - lvl["width"]) > 0.5 or abs(size[1] - lvl["height"]) > 0.5):
                kid = next(k for k, v in root["compounds"].items() if v is lvl)
                w0, h0 = lvl["width"], lvl["height"]
                w1, h1 = max(1, math.ceil(size[0])), max(1, math.ceil(size[1]))
                edit.resize_compound(root, kid, (w1, h1), scale=1.0)
                autolayout.relayout(lvl, self.frame_us, fps)
                for home, c in document.instances(root, kid):     # (each instance as big per px of it as it was)
                    L = root["compounds"][home]
                    k = min(L["width"] / w0, L["height"] / h0) / min(L["width"] / w1, L["height"] / h1)
                    tf = c.get("transform") or {}
                    for key in ("scale", "scale_y"):
                        if key in tf and isinstance(tf[key], (int, float)):
                            tf[key] = tf[key] * k
            return out
        return super().run(label, laid, args, merge)

    # -- selection (Session.selection; the artboard itself is KiaseDesign's own) -------------------------
    def select(self, ids, primary=None):
        was = self.artboard_selected
        self.artboard_selected = False
        self.more_boards = []
        if not self.selection.set(ids, primary) and was:
            self.selectionChanged.emit()

    def select_artboard(self, kid=None, add=False):
        """The artboard itself (Lunacy: a click on its name above it): the open one, or artboard kid, opened. add (Shift or
        Ctrl + click): kid picked with the artboards picked already - or, picked already, not any more."""
        if add and self.artboard_selected and kid is not None:
            picked = self.picked_boards()
            if kid in picked:
                if len(picked) < 2:
                    return
                picked.remove(kid)
            else:
                picked.append(kid)
            return self.pick_boards(picked, kid if kid in picked else (self.kid if self.kid in picked else picked[-1]))
        self.more_boards = []
        if kid is not None and kid != self.kid:
            self.set_level(kid, artboard=True)
            return
        if self.on_pasteboard():
            return
        self.artboard_selected = True
        if not self.selection.clear():
            self.selectionChanged.emit()

    def picked_boards(self):
        """The artboards picked: the open one first, then the others picked with it; [] when no artboard is."""
        if not self.artboard_selected or self.on_pasteboard():
            return []
        boards = self.boards()
        return [self.kid] + [k for k in self.more_boards if k in boards and k != self.kid]

    def pick_boards(self, kids, primary=None):
        """These artboards of the page picked (primary: the one open, whose values the panel shows)."""
        boards = self.boards()
        kids = [k for k in dict.fromkeys(kids) if k in boards]
        if not kids:
            return
        primary = primary if primary in kids else kids[0]
        self.select_artboard(primary)
        self.more_boards = [k for k in kids if k != primary]
        self.selectionChanged.emit()

    def shown_view(self, t_us=None):
        """Session.shown_view at the frozen frame."""
        return super().shown_view(self.frame_us if t_us is None else t_us)
