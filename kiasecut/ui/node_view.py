"""Node editor: the graph view (mouse, drag, zoom, link drag, preview backdrop) (split from node_editor.py)."""
import functools
import json
import math
import sys
import time
import shiboken6
from PySide6.QtCore import QLineF, QEvent, QPointF, QRectF, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QMouseEvent, QPainter, QPainterPath, QPainterPathStroker, QPen, QTransform
from PySide6.QtWidgets import QApplication, QScrollBar, QGraphicsItem, QGraphicsProxyWidget, QGraphicsPathItem, QGraphicsScene, QGraphicsView, QPushButton

from .. import gizmos, nodegraph as ng, shortcuts
from .. import theme
from . import node_style
from . import mousebind, touch, viewglide
from .wheel import pinch as wheel_pinch
from .wrapdrag import WrapDrag
from .zoomglide import ZoomGlide
from . import node_items
from .node_items import FrameItem, Link, NodeItem, RerouteItem
from .node_style import FAR, CANVAS, DRAG_W, GHOST, GHOST_ITEM, GLIDE_SCALE, GRID, HEAD, HIT_R, NODE_KEYS, PORT_IN, PORT_OUT, SELECT, SNAP_R, SOCKET_COLORS, SOCKET_R, ZOOM_MAX, ZOOM_MIN

theme.bind(__name__, CANVAS="ne_canvas", SELECT="text")
FINGER_PX, FINGER_MOST = 22.0, 60.0                        # how far from a socket a finger beside the nodes still takes it: screen px, at most so far in the graph


def guarded(handler):
    """An event handler of the graph view whose failure is told: Qt drops an exception raised inside an override, so a drag that
    went wrong just did nothing. The traceback goes where every uncaught one goes (sys.excepthook: the crash report), and the
    editor says what failed (NodeEditor.failed: the window shows it)."""
    @functools.wraps(handler)
    def run(self, *args, **kw):
        try:
            return handler(self, *args, **kw)
        except Exception as exc:
            sys.excepthook(type(exc), exc, exc.__traceback__)
            try:
                self.editor.failed.emit(f"{type(exc).__name__}: {exc}")
            except Exception:
                pass
            return None
    return run


class DragButton(QPushButton):
    """A button that is held down and dragged (for those who cannot do a middle-button drag or a key + wheel): while it is down,
    every move of the pointer calls moved(dx, dy) in px."""

    def __init__(self, text, moved, tip=""):
        super().__init__(text)
        self.moved = moved
        self.last = None
        self.setToolTip(tip)
        self.setCursor(Qt.SizeAllCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.last = e.globalPosition()
            self.setDown(True)

    def mouseMoveEvent(self, e):
        if self.last is not None:
            now = e.globalPosition()
            d = now - self.last
            self.last = now
            if d.x() or d.y():
                self.moved(d.x(), d.y())

    def mouseReleaseEvent(self, e):
        if self.last is not None:
            self.last = None
            self.setDown(False)


class Keeper:
    """The nodes' kept pictures (NodeItem._paint_kept) seen from the view: while the zoom changes every picture is out of date
    at once, and drawing them all afresh in one frame is what made zooming a big graph stutter. So a frame draws afresh only
    for SHARE_MS; the nodes left over show their old picture stretched and get their turn in the next frames (the view is
    drawn again until none is left). And the pictures of nodes not on screen go when all of them take more than LIMIT."""
    SHARE_MS = 6.0
    LIMIT = 256 << 20

    def __init__(self, view):
        self.view = view
        self.sizes = {}                          # node item -> bytes of its picture
        self.seen = set()                        # the items put down in the frame being drawn
        self.k = self.was_k = None               # the zoom of this frame's out-of-date nodes, and of the frame before
        self.start = 0                           # which of the out-of-date nodes (in the order they are drawn) is first to be drawn afresh
        self.stamp, self.stamp_no = None, 0      # what every node's values come from, as last seen; a number that goes up when it changed
        self.reset_frame()

    def reset_frame(self):
        self.asked, self.spent, self.since, self.left, self.next = 0, 0.0, None, False, None

    def clear(self):
        """The scene was built again: its items are gone."""
        self.sizes, self.seen, self.start = {}, set(), 0

    def forget(self, stay):
        """The scene was built again keeping the items whose id() is in stay: the others are gone."""
        self.sizes = {it: n for it, n in self.sizes.items() if id(it) in stay}
        self.seen, self.start = set(), 0

    def drawn_from(self):
        """What every node's values come from, as they are now (stamp: as they were when the nodes were drawn last)."""
        ed = self.view.editor
        return (self.view.look, ed.t, repr(ed.params), repr(ed.sources), id(ed.media), id(ed.sounds), repr(ed.vfx_users),
                id(ed.thumbs), ed.show_thumbs, getattr(ed, "viewed", None), ed.eid, id(ed.graph))

    def begin(self):
        self.seen = set()
        ed = self.view.editor
        stamp = self.drawn_from()
        if stamp != self.stamp:
            self.stamp, self.stamp_no = stamp, self.stamp_no + 1
            self.held = (ed.media, ed.sounds, ed.thumbs, ed.graph)       # (kept alive: an id() in the stamp is never given to another object meanwhile)
        self.was_k, self.k = self.k, None
        self.reset_frame()

    def may_draw(self, k):
        """A node whose picture is of another zoom asks whether it is drawn afresh in this frame."""
        if self.k is None:
            self.k = k
            if k == self.was_k:                  # (the zoom has stopped: whoever is left, in order)
                self.start = 0
        i, self.asked = self.asked, self.asked + 1
        if i < self.start or self.spent >= self.SHARE_MS:
            self.left = True
            if i >= self.start and self.next is None:
                self.next = i
            return False
        self.since = time.perf_counter()
        return True

    def drew(self, item, size):
        if self.since is not None:
            self.spent += (time.perf_counter() - self.since) * 1000
            self.since = None
        self.sizes[item] = size

    def used(self, item):
        self.seen.add(item)

    def end(self):
        if self.left:                            # (the zoom still changing: the turn goes round, so no node waits for ever)
            self.start = self.next or 0
            QTimer.singleShot(0, self.view.viewport().update)
        else:
            self.start = 0
        if sum(self.sizes.values()) > self.LIMIT:
            for it in [it for it in self.sizes if it not in self.seen]:
                del self.sizes[it]
                if shiboken6.isValid(it):
                    it.drop_kept()


class GraphView(QGraphicsView):
    mouse_area = "node"                          # (按鍵行為: mousemap.py)
    own_middle_drag = True                       # (the middle button moves this view here, as in the preview - not middledrag.py's scroll-area drag, where the wheel scrolls)
    backdropToggled = Signal()                   # the preview picture behind the nodes was shown or hidden
    backdropWidth = Signal(int)                  # px the preview picture is wide on screen (0: not seen)
    gizmoLive = Signal(str, str, dict)           # clip id, group, {key: value}: a handle of the preview picture is dragged
    gizmoCommitted = Signal(str, str, dict)      # the same when it is let go

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)       # (zoom_by keeps the point under the pointer itself)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setBackgroundBrush(QColor(CANVAS))
        theme.on_change(self._theme_changed)
        self.setFocusPolicy(Qt.StrongFocus)
        self.gl = self._gl_viewport() if node_style.GL_VIEW else False
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)       # (the bars take no room: the view's own stay hidden and keep the ranges,
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)         # the ones drawn over its edges follow them)
        self.overlay = {}
        for orient, own in ((Qt.Horizontal, self.horizontalScrollBar()), (Qt.Vertical, self.verticalScrollBar())):
            self.overlay[orient] = self._overlay_bar(orient, own)
        self.keeper = Keeper(self)
        self.look = 0                            # goes up when what every node is drawn from changed (the sockets' colours, the theme): their kept pictures are drawn again
        self.items_by_id = {}
        self.link_items = []                     # [(Link, from node, to node, socket, output name)]
        self.links_of = {}                       # node id -> its link_items (index_links)
        self.moved_ids = None                    # while a move is gathered (gathering_moves): the nodes that moved, their links drawn once at its end
        self.pseudo_links = []                   # [(from, to, socket, output)] the links to and from a group's own sockets, inside it
        self.lifted = []                         # the placed link a dragged one picked up, hidden meanwhile
        self.cancelled = False                   # Esc ended a drag: the button's release is not one
        self.snapped = None                      # the socket a dragged link has jumped onto: (kind, node id, socket, point)
        self.snap_ring = None
        self.link_fit = None                          # while a link is dragged: ("in" / "out", fits(node, socket)) - the sockets it could go to without being red
        self.rubber = None                       # a link being dragged: (Link, source node, old (dst, socket) or None, output name)
        self.reverse = None                      # a link dragged from an input towards an output: (Link, node, socket)
        self.cut = None                          # a Ctrl + right button cut: (the line, its points)
        self.over = None                         # the link a dragged node is over (it will go through the node)
        self.over_off = False                    # Alt is held over it: lit faintly, the node will not go into it
        self.fits = {}                           # (node, link) -> whether the node could go into the link, for the drag going on
        self.press_at = {}
        self.panning = None                      # the point of a middle-button drag moving the view
        self.pan_rest = QPointF(0, 0)            # (the part of a pixel the view did not move yet)
        self.pan_wraps = False                   # (this pan started the endless drag, and ends it)
        self.zooming = None                      # a Ctrl + middle-button drag zooming it (按鍵行為): (the point, the press)
        self.nav_button = Qt.MiddleButton        # the button of that drag
        self.backdrop = None                      # preview image shown behind the nodes
        self.backdrop_visible = False
        self.backdrop_w = 0
        self.backdrop_zoom = 1.0
        self.backdrop_offset = QPointF()
        self.backdrop_panning = None
        self.gizmo_source = None                  # callable -> (clip id, effect, box) whose handles (gizmos.py) the backdrop shows, or None
        self.gizmo_drag = None
        self.source_source = None                 # callable -> (preview, box) whose 編輯位置 frame the backdrop shows (and edits through the preview), or None
        self.source_drag = None
        self.glide = viewglide.ViewGlide(self, self._glide_pan, scale=GLIDE_SCALE)    # (it goes on a little after the button is let go)
        self.snap = True                         # 吸附: dragged nodes land on the grid (Ctrl while dragging: the other way)
        self.grabbed = None                      # the id of the node the left button went down on
        self.swallow = False                     # the release after the click that put carried nodes down
        self.carrying = None                     # nodes just made, stuck to the pointer till a click: {ids, off, remove}
        self.picker_drag = False                 # the carried node is one dragged out of the 節點選擇器 (the drop puts it down)
        self.wrap = WrapDrag(self.viewport(), lambda: self.viewport().rect())    # (G and dragged nodes: endless, the pointer wraps at the view's edges as in a middle-button drag)
        self.plain_pos = None                    # where a dragged node's pointer is, wraps counted
        # (Shift / Ctrl on the tablet's bar: held first, a finger's drag is the right button's, which cuts links or bends them)
        touch.enable(self.viewport(), glide_scale=GLIDE_SCALE,
                     hold_right=lambda _p: "late" if touch.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier) else None)
        self.viewport().setMouseTracking(True)         # (carried nodes follow the pointer with no button down)
        self.setAcceptDrops(True)

    # -- media dragged in (the library's pictures / videos / compounds, or files): source nodes
    def _picked(self, md):
        """The node a drag carries as a node of its own (made at once, carried, put down where it is let go): a node of the
        節點選擇器, or an effect of the VFX tab / a VFX Node (node_of_fx); else None."""
        from .node_picker import NODE_MIME
        from .timeline import MEDIA_MIME
        from .vfx_panel import FX_MIME
        try:
            if md.hasFormat(MEDIA_MIME):                   # (one 粒子 of 基礎物件 > 內建: a 粒子系統 node that starts with it)
                ids = [i for i in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(",") if i]
                return ng.particle_node(ids[0]) if len(ids) == 1 and not ng.is_path_graph(self.editor.graph) else None
            if md.hasFormat(NODE_MIME):
                return json.loads(bytes(md.data(NODE_MIME)).decode("utf-8"))
            if md.hasFormat(FX_MIME):
                payload = bytes(md.data(FX_MIME)).decode("utf-8")
                seen = getattr(self, "_fx_seen", None)
                if seen is None or seen[0] != (payload, self.editor.eid):   # (asked again on every move of the drag: once is enough)
                    seen = self._fx_seen = ((payload, self.editor.eid), self.editor.node_of_fx(payload))
                return dict(seen[1]) if seen[1] is not None else None
        except (ValueError, UnicodeDecodeError):
            return None
        return None

    def _takes(self, md):
        from .timeline import MEDIA_MIME
        return md.hasFormat(MEDIA_MIME) or md.hasUrls() or self._picked(md) is not None

    @guarded
    def dragEnterEvent(self, e):
        if self.editor.eid and self._takes(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()
            node = self._picked(e.mimeData())
            if node is not None and not self.carrying:      # (a node of the 節點選擇器 or an effect: made now and carried, see add_dragged)
                self.picker_drag = True
                self.editor.add_dragged(node, self.mapToScene(e.position().toPoint()))
                if not self.carrying:                              # (not made: the drop tries again)
                    self.picker_drag = False
        else:
            super().dragEnterEvent(e)

    @guarded
    def dragMoveEvent(self, e):
        if self.editor.eid and self._takes(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()
            if self.picker_drag and self.carrying:
                self._carry_to(self.mapToScene(e.position().toPoint()), bool(e.modifiers() & Qt.ControlModifier))
        else:
            super().dragMoveEvent(e)

    @guarded
    def dragLeaveEvent(self, e):
        if self.picker_drag:                                       # (taken out again: a node that was only passing over)
            self.picker_drag = False
            if self.carrying:
                self._put_down(True)
        super().dragLeaveEvent(e)

    @guarded
    def dropEvent(self, e):
        from .timeline import MEDIA_MIME
        md = e.mimeData()
        if not (self.editor.eid and self._takes(md)):
            return super().dropEvent(e)
        at = self.mapToScene(e.position().toPoint())
        node = self._picked(md)
        if node is not None:                               # (a node of the 節點選擇器 or an effect: put down where it is let go)
            e.setDropAction(Qt.CopyAction)
            e.accept()
            if self.picker_drag and self.carrying:         # (it is here already: where it is let go, into the link it is over)
                self.picker_drag = False
                self._carry_to(at, bool(e.modifiers() & Qt.ControlModifier))
                self._put_down(False)
                return
            self.picker_drag = False
            self.editor.add_dropped(node, at)
            return
        if md.hasFormat(MEDIA_MIME):
            ids = [i for i in bytes(md.data(MEDIA_MIME)).decode("utf-8").split(",") if i]
            paths = []
        else:
            ids, paths = [], [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        e.setDropAction(Qt.CopyAction)
        e.accept()
        if ids or paths:
            self.editor.mediaDropped.emit(self.editor.eid, ids, paths, at.x(), at.y())

    # -- finding sockets -----------------------------------------------------------------------------
    def socket_at(self, pos):
        """("out", node id, output name) / ("in", node id, socket) near scene point pos - the nearest: a finger's reach is wider than the
        rows are apart - else None. Outside the nodes a finger reaches as far on the screen however far the view is zoomed out."""
        reach = HIT_R * 1.5 * touch.scale()
        if touch.scale() > 1 and not any(it.sceneBoundingRect().contains(pos) for it in self.items_by_id.values() if isinstance(it, NodeItem)):
            reach = max(reach, min(FINGER_PX / (self.transform().m11() or 1.0), FINGER_MOST))
        best = None
        for nid, it in self.items_by_id.items():
            for kind, spots in (("out", it.outputs()), ("in", it.sockets())):
                for sock, at in spots:
                    d = (at - pos).manhattanLength()
                    if d <= reach and (best is None or d < best[0]):
                        best = (d, kind, nid, sock)
        return best[1:] if best else None

    # -- mouse ---------------------------------------------------------------------------------------
    def carry(self, ids, remove, grab=False):
        """Blender's grab: nodes just made (added, pasted, duplicated) follow the pointer till a click puts them down (Esc or the
        right button: pasted / added ones are taken back, duplicates stay where they were made). grab (the G key): the nodes
        already there are moved by how far the pointer goes, not hung on it; Esc puts them back."""
        ids = [i for i in ids if i in self.items_by_id]
        if not ids:
            return
        for i, it in self.items_by_id.items():
            it.setSelected(i in ids)
        first = self.items_by_id[ids[0]]
        off = QPointF(first.boundingRect().width() / 2 - SOCKET_R, HEAD / 2)
        if grab:
            off = self.mapToScene(self.mapFromGlobal(QCursor.pos())) - first.pos()
        self.carrying = {"ids": ids, "remove": remove, "grab": grab, "start": {i: self.items_by_id[i].pos() for i in ids},
                         "off": off}
        self.press_at = {i: (p.x(), p.y()) for i, p in self.carrying["start"].items()}
        if grab and not self.wrap.on:
            self.wrap.start()
        self.setFocus()
        self._carry_to(self.mapToScene(self.mapFromGlobal(QCursor.pos())), False)

    def _carry_to(self, pos, ctrl):
        c = self.carrying
        first = self.items_by_id.get(c["ids"][0])
        if first is None:
            return
        want = pos - c["off"]
        if self.snap != ctrl:
            want = QPointF(round(want.x() / GRID) * GRID, round(want.y() / GRID) * GRID)
        d = want - first.pos()
        mine = self.gather_moves()
        try:
            for i in c["ids"]:
                it = self.items_by_id.get(i)
                if it is not None:
                    it.setPos(it.pos() + d)
        finally:
            if mine:
                self.moves_done()
        self._hover_link()

    def _put_down(self, cancel):
        c, self.carrying = self.carrying, None
        if self.wrap.on:
            self.wrap.stop(c.get("pos"))                     # (the pointer where the grab ended up)
        for ln, *_ in self.link_items:
            ln.normal()
        if cancel and c["remove"]:
            self.press_at = {}
            self.over = None
            self.editor.removeRequested.emit(self.editor.eid, c["ids"])
            return
        over = self._drop_over()
        lone = self._lone_node() if over and not cancel else None
        moved = {i: (self.items_by_id[i].pos().x(), self.items_by_id[i].pos().y()) for i in c["ids"] if i in self.items_by_id
                 and self.press_at.get(i) not in (None, (self.items_by_id[i].pos().x(), self.items_by_id[i].pos().y()))}
        self.press_at = {}
        if cancel:
            for i, p in c["start"].items():
                if i in self.items_by_id:
                    self.items_by_id[i].setPos(p)
        elif over and lone and list(moved) == [lone[0]]:
            _ln, a, b, sock, out = over
            x, y = moved[lone[0]]
            pushed = self._pushed_by(lone[0], x, y, b)           # (worked out before the graph is drawn again)
            self.editor.insertRequested.emit(self.editor.eid, lone[0], x, y, a, b, sock, out)
            if pushed:                                           # (Blender's: the nodes after it make room - a step of its own, so one undo takes it back)
                self.editor.moveRequested.emit(self.editor.eid, pushed)
        elif moved:
            self.editor.moveRequested.emit(self.editor.eid, moved)
        self.editor.selection_changed()

    def _held_items(self):
        """{item: position} of the selected items while one is being dragged by the left button, else {}."""
        if self.grabbed is None or self.scene().mouseGrabberItem() is None:
            return {}
        return {it: QPointF(it.pos()) for it in self.items_by_id.values() if it.isSelected()}

    def _glide_pan(self, dx, dy):
        """The view goes on after a middle-button drag by the pixels the pointer would have moved it."""
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - dx)
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - dy)

    @guarded
    def mousePressEvent(self, e):
        if self.carrying:                                  # (the click that puts the nodes down; the release after it is not a drag)
            self._put_down(e.button() != Qt.LeftButton)
            self.swallow = True
            e.accept()
            return
        pos = self.mapToScene(e.position().toPoint())
        box = self.editor.edit_proxy                    # (a number being typed: pressing anywhere else keeps it and closes the box)
        if box is not None and not box.sceneBoundingRect().contains(pos) and self.editor.edit_finish is not None:
            self.editor.edit_finish(True)
            self.setFocus()
        self.glide.stop()
        nav = mousebind.pick(self.mouse_area, e, ("backdrop", "pan", "zoom"))     # (按鍵行為: the middle button by default)
        if nav is not None:
            self.nav_button = e.button()
        if nav == "backdrop":                            # (Alt: the preview picture behind)
            self.backdrop_panning = e.position()
            self.setCursor(Qt.ClosedHandCursor)
            e.accept()
            return
        if nav == "pan":                                 # (the wheel pressed and dragged moves the view)
            self.panning = e.position()
            self.pan_rest = QPointF(0, 0)
            self.setCursor(Qt.ClosedHandCursor)
            return
        if nav == "zoom":
            self.zooming = (e.position(), e.position().toPoint())
            self.setCursor(Qt.SizeVerCursor)
            e.accept()
            return
        if e.button() == Qt.LeftButton and e.modifiers() & Qt.ControlModifier and e.modifiers() & Qt.ShiftModifier:
            # Ctrl + Shift + click: the preview shows this node; again: its next output, and after the last, the effect's
            for nid, it in self.items_by_id.items():
                if it.sceneBoundingRect().contains(pos) and not isinstance(it, FrameItem):
                    self.editor.view_node(nid)
                    return
        if e.button() == Qt.LeftButton and self._gizmo_press(e):
            e.accept()
            return
        if e.button() == Qt.LeftButton and self._source_press(e):
            e.accept()
            return
        if e.button() == Qt.LeftButton:
            hit = self.socket_at(pos)
            if hit:
                kind, nid, sock = hit
                old, out = None, sock if kind == "out" else ""
                if kind == "in":
                    link = self.editor.link_at(nid, sock)
                    if link is not None:                # a linked input is picked up: the link comes with the pointer
                        old, nid, out, kind = (nid, sock), link["from"], link.get("out") or "", "out"
                if kind == "out":
                    ln = Link(DRAG_W)
                    self.scene().addItem(ln)
                    self.rubber = (ln, nid, old, out)
                    self._fit_start("in", nid, out, old)
                    if old:                              # (picked up: the link itself is what is dragged, not a second one beside it)
                        self.lifted = [l for l, _a, b, sk, _o in self.link_items if (b, sk) == old]
                        for l in self.lifted:
                            l.setVisible(False)
                    self._route_temp(pos)
                    return
                if kind == "in" and nid != PORT_OUT:           # a free input dragged the other way: it is let go on an output
                    ln = Link(DRAG_W)
                    self.scene().addItem(ln)
                    self.reverse = (ln, nid, sock)
                    self._fit_start("out", nid, sock)
                    ln.style(*[self.items_by_id[nid].in_colour(sock)] * 2)
                    ln.route(pos, self.items_by_id[nid].input_pos(sock))
                    return
            self.press_at = {i: (it.pos().x(), it.pos().y()) for i, it in self.items_by_id.items()}
            self.press_scene = pos
            self.frame_chosen = any(isinstance(x, FrameItem) and x.isSelected() for x in self.items_by_id.values())
            self.grabbed = next((i for i, it in self.items_by_id.items() if it.sceneBoundingRect().contains(pos)), None)
        elif e.button() == Qt.RightButton:
            if e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
                # Ctrl + right button: drag across links to cut them; Shift + right button: to put a bend (繞線) in the links (those from one output share one)
                line = QGraphicsPathItem()
                reroute = bool(e.modifiers() & Qt.ShiftModifier) and not e.modifiers() & Qt.ControlModifier
                line.setPen(QPen(QColor("#5fbf6a" if reroute else "#e0605a"), 2, Qt.DashLine))
                line.setZValue(20)
                self.scene().addItem(line)
                self.cut = (line, [pos], reroute)
                return
            row = self.option_at(pos)
            if row is not None:
                self.editor.option_menu(row[0], row[1], e.globalPosition().toPoint())
                return
            hit = self.socket_at(pos)
            if hit and hit[0] == "out" and hit[2] not in ("", GHOST) and self.editor.node_of(hit[1])["type"] in (ng.PARAMS, ng.INPUT):
                self.editor.parameter_menu(hit[1], hit[2], e.globalPosition().toPoint())
                return
            on = next((it for it in self.scene().items(pos) if isinstance(it, NodeItem) and it.nid in self.items_by_id
                       and it.node["type"] not in ("groupin", "groupout")), None)
            if on is not None:                           # (a node: its own menu; the empty canvas: the nodes to add)
                self.editor.node_menu(on.nid, e.globalPosition().toPoint())
                return
            self.editor.add_menu(pos, e.globalPosition().toPoint(), canvas=True)
            return
        super().mousePressEvent(e)

    def option_at(self, pos):
        """(node id, option socket) when pos is over an option row of a node with options (Menu Switch), else None."""
        for nid, it in self.items_by_id.items():
            if isinstance(it, NodeItem) and ng.is_dynamic(it.node) and it.sceneBoundingRect().contains(pos):
                y = it.mapFromScene(pos).y()
                r = next((r for r in it.rows if r["y"] <= y < r["y"] + r["h"] and r["kind"] == "image"
                          and r["socket"] and r["socket"] != GHOST_ITEM), None)
                if r is not None:
                    return nid, r["socket"]
        return None

    def colour_up(self, nid, out="", depth=0):
        """The colour of what comes out of node nid at `out`: a reroute's is that of what feeds it."""
        it = self.items_by_id[nid]
        if not isinstance(it, RerouteItem):
            return it.out_colour(out)
        up = next(((a, o) for _l, a, b, _s, o in self.link_items if b == nid), None)
        return self.colour_up(up[0], up[1], depth + 1) if up and depth < 64 else SOCKET_COLORS["image"]

    def shape_up(self, nid, out="", depth=0):
        """The shape of what comes out of node nid at `out` ("single" or "field"): a reroute's is that of what feeds it."""
        it = self.items_by_id[nid]
        if not isinstance(it, RerouteItem):
            return it.out_shape(out)
        up = next(((a, o) for _l, a, b, _s, o in self.link_items if b == nid), None)
        return self.shape_up(up[0], up[1], depth + 1) if up and depth < 64 else "field"

    def colour_links(self):
        """Colour the reroutes and the links by their sockets' types, and dash the links where a value for every pixel goes
        into a socket that holds one (it is read once, at the middle of the picture: Blender's implicit conversion)."""
        graph = self.editor.graph
        self.reader = ng.validate.reader(graph) if graph else None       # (what every output gives - one value or a picture - by what is linked in)
        bad_links, bad_nodes = ng.validate.bad_links(graph) if graph else ({}, {})
        for nid, it in self.items_by_id.items():
            if isinstance(it, RerouteItem):
                it.colour = self.colour_up(nid)
                it.sock_shape = self.shape_up(nid)
                it.update()
            elif isinstance(it, NodeItem):
                it.set_error(bad_nodes.get(nid))                     # (a red head, the reason on hover)
                it.sock_look = None                                  # (its sockets' colours and shapes may be others now: looked up again when it is next drawn)
        for ln, a, b, sock, out in self.link_items:
            ln.style(self.colour_up(a, out), self.items_by_id[b].in_colour(sock))
            ln.dashed(self.shape_up(a, out) == "field" and self.items_by_id[b].in_shape(sock) == "single")
            why = bad_links.get((a, out, b, ng.canonical(graph, b, sock))) if graph else None
            if why is None and bad_links and PORT_IN in (a,) or why is None and bad_links and PORT_OUT in (b,):
                # (inside a group: the line from / to the group's own socket is wrong when the link outside the group at that socket is)
                level = getattr(self.editor, "level", "")
                why = next((m for (fa, fo, tb, ts), m in bad_links.items()
                            if (a == PORT_IN and (tb, ts) == (level, out)) or (b == PORT_OUT and (fa, fo) == (level, sock))), None)
            ln.wrong(why)                                           # (a red outline, the reason at its middle)

    def index_links(self):
        """Which links touch each node (reroute draws only those of the node that moved: a graph of hundreds of nodes
        dragged together stays O(links), not O(nodes x links))."""
        self.links_of = {}
        for l in self.link_items:
            self.links_of.setdefault(l[1], []).append(l)
            if l[2] != l[1]:
                self.links_of.setdefault(l[2], []).append(l)

    def reroute(self, nid=None):
        """Draw the links again (a node moved: nid; None: every one)."""
        if nid is not None and self.moved_ids is not None:
            self.moved_ids.add(nid)
            return
        links = self.link_items if nid is None or nid not in self.links_of else self.links_of[nid]
        if nid is not None and nid not in self.links_of:
            return
        for ln, a, b, sock, out in links:
            ln.route(self.items_by_id[a].output_pos(out), self.items_by_id[b].input_pos(sock))

    def gather_moves(self):
        """From now till moves_done, a node moving only notes it: dragging a thousand nodes, a link between two of them is drawn
        once a pointer move instead of once for each end, and no link is drawn for a node the snapping moves again."""
        if self.moved_ids is None:
            self.moved_ids = set()
            return True
        return False

    def moves_done(self):
        ids, self.moved_ids = self.moved_ids, None
        if not ids:
            return
        seen = set()
        for nid in ids:
            for ln, a, b, sock, out in self.links_of.get(nid, ()):
                if id(ln) not in seen:
                    seen.add(id(ln))
                    ln.route(self.items_by_id[a].output_pos(out), self.items_by_id[b].input_pos(sock))

    def _route_temp(self, pos):
        ln, src, _old, out = self.rubber
        hit = self.snap_to(pos, "in", src)
        c = self.colour_up(src, out)
        ln.style(c, self.items_by_id[hit[1]].in_colour(hit[2]) if hit else c)
        ln.route(self.items_by_id[src].output_pos(out), hit[3] if hit else pos)

    def snap_to(self, pos, kind, own):
        """The socket a link being dragged (from node `own`) goes onto when let go at scene point pos: the nearest input
        ("in") or output ("out") of another node within SNAP_R screen px - ("in" / "out", node id, socket, its point) - and
        the ring that shows it; None when none is near."""
        k = self.transform().m11() or 1.0
        best = None
        for nid, it in self.items_by_id.items():
            if nid == own:
                continue
            for sock, at in (it.sockets() if kind == "in" else it.outputs()):
                d = math.hypot(at.x() - pos.x(), at.y() - pos.y())
                if d * k <= SNAP_R and (best is None or d < best[0]):
                    best = (d, (kind, nid, sock, at))
        self.snapped = best[1] if best else None
        ring = getattr(self, "snap_ring", None)
        if best is None:
            if ring is not None:
                self.scene().removeItem(ring)
                self.snap_ring = None
        else:
            if ring is None:
                ring = self.snap_ring = self.scene().addEllipse(QRectF(), QPen(QColor(SELECT), 2))
                ring.setZValue(5)
            r = SOCKET_R + 3
            ring.setRect(QRectF(best[1][3].x() - r, best[1][3].y() - r, 2 * r, 2 * r))
        return self.snapped

    def cancel_drag(self):
        """Esc while a link is dragged (from an output, from an input, or a cut across links): it is let go of, nothing changes, and the
        release that ends the drag does nothing. Whether there was a drag."""
        if not (self.rubber or self.reverse or self.cut):
            return False
        if self.link_fit is not None:
            self.link_fit = None
            self.viewport().update()
        if self.rubber:
            self.scene().removeItem(self.rubber[0])
            self.rubber = None
        if self.reverse:
            self.scene().removeItem(self.reverse[0])
            self.reverse = None
        if self.cut:
            self.scene().removeItem(self.cut[0])
            self.cut = None
        for l in self.lifted:                            # (a link picked up stays where it was)
            l.setVisible(True)
        self.lifted = []
        self.end_snap()
        self.cancelled = True
        return True

    def _fit_start(self, kind, nid, sock, lifted=None):
        """A link starts being dragged from output `sock` of nid (kind "in": it goes to an input; lifted: where it was picked up
        from) or from input `sock` of nid (kind "out"): the sockets it would be red at are drawn dim until it is let go."""
        self.link_fit = None
        graph = self.editor.graph
        try:
            if nid in (PORT_IN, PORT_OUT) or sock in (GHOST, GHOST_ITEM) or not graph or nid not in graph["nodes"]:
                return
            if lifted and lifted[0] in (PORT_IN, PORT_OUT):
                lifted = None
            fn = ng.validate.fits_into(graph, nid, sock, lifted) if kind == "in" else ng.validate.fits_from(graph, nid, sock)
        except Exception:                                # (a hint only: never in the way of the drag)
            return
        self.link_fit = (kind, fn)
        self.viewport().update()

    def _unfit(self):
        """[scene point] of the sockets the link being dragged would be red at."""
        if self.link_fit is None or not (self.rubber or self.reverse):
            self.link_fit = None
            return []
        kind, fn = self.link_fit[:2]
        if len(self.link_fit) > 2:                            # (worked out once a drag: the nodes do not move under it)
            return self.link_fit[2]
        got = []
        for nid, it in self.items_by_id.items():
            if nid in (PORT_IN, PORT_OUT) or nid.startswith("\0") or not isinstance(it, NodeItem):
                continue
            try:
                for sock, at in (it.sockets() if kind == "in" else it.outputs()):
                    if sock not in (GHOST, GHOST_ITEM) and not fn(nid, sock):
                        got.append(at)
            except Exception:
                continue
        self.link_fit = (kind, fn, got)
        return got

    def _paint_unfit(self, painter):
        spots = self._unfit()
        if not spots:
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(110, 110, 110, 200), 1))
        painter.setBrush(QColor(28, 28, 28, 235))
        r = SOCKET_R + 0.5
        for at in spots:
            painter.drawEllipse(at, r, r)
        painter.restore()

    def end_snap(self):
        """The socket the link was snapped to as it is let go (None: not snapped); the ring goes."""
        if self.link_fit is not None:
            self.link_fit = None
            self.viewport().update()
        hit, self.snapped = self.snapped, None
        ring = getattr(self, "snap_ring", None)
        if ring is not None:
            self.scene().removeItem(ring)
            self.snap_ring = None
        return hit

    @guarded
    def mouseMoveEvent(self, e):
        if self.source_drag is not None:
            self._source_forward(e, QEvent.MouseMove)
            e.accept()
            return
        if self.gizmo_drag is not None:
            self._gizmo_move(e)
            e.accept()
            return
        if self.carrying:
            at = self.wrap.pos(e) if self.wrap.on else e.position()
            self.carrying["pos"] = at
            self._carry_to(self.mapToScene(at.toPoint()), bool(e.modifiers() & Qt.ControlModifier))
            return
        if self.backdrop_panning is not None:
            self.backdrop_offset += e.position() - self.backdrop_panning
            self.backdrop_panning = e.position()
            self.viewport().update()
            return
        if self.zooming is not None:                     # up: nearer
            dy = e.position().y() - self.zooming[0].y()
            self.zooming = (e.position(), self.zooming[1])
            self.zoom_by(1.005 ** -dy, self.zooming[1])
            return
        if self.panning is not None:
            if not self.wrap.on:                                         # (endless as the preview's: the pointer wraps at the view's edges)
                self.wrap.start()
                self.pan_wraps = True
            at = self.wrap.pos(e)
            d = at - self.panning + self.pan_rest                        # (what a whole pixel left over before is not lost: no creep from the rounding)
            self.panning = at
            dx, dy = round(d.x()), round(d.y())
            self.pan_rest = QPointF(d.x() - dx, d.y() - dy)
            held = self._held_items() if e.buttons() & Qt.LeftButton else {}
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - dx)
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - dy)
            for it, was in held.items():                                 # (a node dragged by the left button meanwhile: the scroll made the scene replay the
                it.setPos(was)                                           # pointer's last move on it, and it slid away; it stays where it is in the graph)
            self.glide.sample(at.x(), at.y())
            return
        pos = self.mapToScene(e.position().toPoint())
        if self.rubber:
            self._route_temp(pos)
            return
        if self.reverse:
            ln, nid, sock = self.reverse
            hit = self.snap_to(pos, "out", nid)
            c = self.items_by_id[nid].in_colour(sock)
            ln.style(self.colour_up(hit[1], hit[2]) if hit else c, c)
            ln.route(hit[3] if hit else pos, self.items_by_id[nid].input_pos(sock))
            return
        if self.cut:
            self.cut[1].append(pos)
            path = QPainterPath(self.cut[1][0])
            for q in self.cut[1][1:]:
                path.lineTo(q)
            self.cut[0].setPath(path)
            return
        if e.buttons() & Qt.LeftButton and self.grabbed is not None:
            e = self._wrapped(e)
        mine = self.gather_moves()
        node_items.MOVE_SHIFT = self._snap_shift(e)
        try:
            super().mouseMoveEvent(e)
            node_items.MOVE_SHIFT = None
            if e.buttons() & Qt.LeftButton:
                self._snap_grabbed(bool(e.modifiers() & Qt.ControlModifier))
        finally:
            node_items.MOVE_SHIFT = None
            if mine:
                self.moves_done()
        if e.buttons() & Qt.LeftButton:
            self._hover_link()

    def _wrapped(self, e):
        """A move while a node is dragged by its body: endless (wrapdrag.py) - the pointer jumps across the view's edge and the node
        goes on, so the event the scene gets is at where the drag is, not where the pointer is."""
        if not self.wrap.on:
            g = self.scene().mouseGrabberItem()
            if g is None or not g.flags() & QGraphicsItem.ItemIsMovable or any(
                    getattr(g, a, None) for a in ("drag", "sizing", "grip", "size")):
                return e                                   # (a field, a width or a frame being resized has its own drag)
            self.wrap.start()
        self.plain_pos = self.wrap.pos(e)
        return QMouseEvent(e.type(), self.plain_pos, e.globalPosition(), e.button(), e.buttons(), e.modifiers())

    def snapping(self, mods):
        """Whether a move or resize with these modifiers lands on the grid (the snap button, Ctrl does the opposite)."""
        return self.snap != bool(mods & Qt.ControlModifier)

    def _snap_shift(self, e):
        """What the selection Qt is about to drag by the pointer goes on by so that the grabbed node lands on the grid (the items
        take it as they are moved: node_items.MOVE_SHIFT), None when the move is not snapped. _snap_grabbed after it still
        puts right what this did not foresee (a frame carrying its nodes: left to it)."""
        if self.grabbed is None or not e.buttons() & Qt.LeftButton or not self.snapping(e.modifiers()) or \
                getattr(self, "frame_chosen", True) or getattr(self, "press_scene", None) is None:
            return None
        it, start = self.items_by_id.get(self.grabbed), self.press_at.get(self.grabbed)
        if it is None or start is None or not it.isSelected():
            return None
        d = self.mapToScene(e.position().toPoint()) - self.press_scene
        x, y = start[0] + d.x(), start[1] + d.y()
        return QPointF(round(x / GRID) * GRID - x, round(y / GRID) * GRID - y)

    def _snap_grabbed(self, ctrl):
        """Blender's grid snapping: the node being dragged lands on the grid, the rest of the selection moving with it (the
        snap button decides, Ctrl held does the opposite)."""
        if self.grabbed is None or self.snap == ctrl:
            return
        nid = self.grabbed
        it = self.items_by_id.get(nid)                    # (the id, not the item: a rebuilt scene deletes the items under a held reference)
        if it is None or not it.isSelected() or self.press_at.get(nid) in (None, (it.pos().x(), it.pos().y())):     # (not dragged: a click on a field)
            return
        want = QPointF(round(it.pos().x() / GRID) * GRID, round(it.pos().y() / GRID) * GRID)
        d = want - it.pos()
        if d.isNull():
            return
        chosen = [x for x in self.items_by_id.values() if x.isSelected()]
        carried = {id(o) for x in chosen for o in (getattr(x, "carry", None) or (None, ()))[1]}     # (a frame takes its nodes along)
        for x in chosen:
            if id(x) not in carried:
                x.setPos(x.pos() + d)

    def _theme_changed(self):
        self.setBackgroundBrush(QColor(CANVAS))
        self.look += 1
        self.viewport().update()

    def paintEvent(self, e):
        self.keeper.begin()
        super().paintEvent(e)
        self.keeper.end()

    def drawBackground(self, painter, rect):
        """The grid the nodes snap to: fine lines every GRID, stronger every five, fading out as the view zooms away."""
        super().drawBackground(painter, rect)
        self._draw_grid(painter, rect)
        size = self.backdrop_size()                      # (the picture over the grid, opaque, the nodes over it)
        if size is not None:
            z = max(self.transform().m11(), 1e-6)
            center = self.mapToScene(self.viewport().rect().center()) + self.backdrop_offset / z
            painter.drawImage(QRectF(center.x() - size.width() / 2 / z, center.y() - size.height() / 2 / z,
                                     size.width() / z, size.height() / z), self.backdrop)
        self._draw_zones(painter)                        # (over the preview picture, under the nodes)

    def drawForeground(self, painter, rect):
        """The handles of the selected node (編輯控制點) over the preview picture behind the nodes."""
        super().drawForeground(painter, rect)
        if self.link_fit is not None:                         # (a link being dragged: the sockets it would be red at, dim)
            self._paint_unfit(painter)
        if self.transform().m11() >= FAR:                # (why a link is wrong, at its middle - over the nodes, so it can be read)
            for ln, *_ in self.link_items:
                if ln.problem and ln.isVisible():
                    ln.paint_reason(painter)
        src = self._source_frame()
        if src is not None:                              # (a shape, picture... node: the frame of its object, as the preview shows it)
            preview, box = src
            to_view = self._canvas_to_view(box)
            painter.save()
            painter.resetTransform()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setTransform(to_view)
            preview._paint_mask(painter, box, 1.0 / to_view.m11())
            painter.restore()
        g = self._gizmo_frame()
        if g is None:
            return
        from .preview import paint_gizmo
        _cid, e, box, _nid = g
        to_view = self._canvas_to_view(box)
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setTransform(to_view)
        paint_gizmo(painter, e, box, 1.0 / to_view.m11())
        painter.restore()

    def _canvas_to_view(self, box):
        """Canvas px -> viewport px for the preview picture behind the nodes."""
        size = self.backdrop_size()
        c = self.viewport().rect().center() + self.backdrop_offset.toPoint()
        s = size.width() / box.W
        return QTransform().translate(c.x() - size.width() / 2, c.y() - size.height() / 2).scale(s, s)

    def _gizmo_frame(self):
        """(clip id, effect with the values being dragged, box, node id or None) of the handles, or None: they are there only
        while the picture is."""
        if self.gizmo_source is None or self.backdrop_size() is None:
            return None
        src = self.gizmo_source()
        if src is None:
            return None
        cid, e, box, nid = src
        if self.gizmo_drag is not None and self.gizmo_drag["cid"] == cid:
            e = dict(e, params=dict(e["params"], **self.gizmo_drag["vals"]))
        return cid, e, box, nid

    def _gizmo_hit(self, pos):
        """(clip id, effect, box, node id, handle with its viewport point as "view") under viewport point pos, the last drawn first."""
        from .preview import PICK_PX
        g = self._gizmo_frame()
        if g is None:
            return None
        cid, e, box, nid = g
        to_view, xf = self._canvas_to_view(box), box.xf()
        for h in reversed(gizmos.handles(e, box.t, box.bw, box.bh)):
            pt = to_view.map(xf.map(QPointF(*h["local"])))
            if math.hypot(pt.x() - pos.x(), pt.y() - pos.y()) <= PICK_PX * touch.scale():
                return cid, e, box, nid, dict(h, view=pt)
        return None

    def _gizmo_press(self, ev):
        hit = self._gizmo_hit(ev.position())
        if hit is None:
            return False
        cid, e, box, nid, h = hit
        self.gizmo_drag = {"cid": cid, "eid": e["id"], "nid": nid, "box": box, "handle": h, "grab": h["view"] - ev.position(),
                           "turn": {}, "vals": {}, "moved": False}
        return True

    def _gizmo_move(self, ev):
        from ..canvasgeo import snap_angle
        d = self.gizmo_drag
        box = d["box"]
        canvas = self._canvas_to_view(box).inverted()[0].map(ev.position() + d["grab"])
        pt = box.xf().inverted()[0].map(canvas)
        free = bool(ev.modifiers() & Qt.ShiftModifier)
        d["vals"] = gizmos.dragged(d["handle"], (pt.x(), pt.y()), box.bw, box.bh, d["turn"],
                                   snap=not ev.modifiers() & Qt.AltModifier, turn_snap=lambda v: snap_angle(v, free))
        d["moved"] = True
        self.gizmoLive.emit(d["cid"], "fx:" + d["eid"], self._gizmo_keys(d))
        self.viewport().update()

    @staticmethod
    def _gizmo_keys(d):
        return {f"{d['nid']}.{k}": v for k, v in d["vals"].items()} if d["nid"] else dict(d["vals"])

    def _source_frame(self):
        """(preview, box) of the frame of a source node's object over the backdrop, or None: it is there only while the picture is."""
        if self.source_source is None or self.backdrop_size() is None:
            return None
        return self.source_source()

    def _source_press(self, ev):
        """A press on the frame of the selected source node (shape, picture...) over the backdrop: the preview's own editing takes it,
        as if the press were made there. Its handles always; its body only where no node is over it."""
        got = self._source_frame()
        if got is None:
            return False
        preview, box = got
        canvas = self._canvas_to_view(box).inverted()[0].map(ev.position())
        hit = preview.source_hit(box, canvas, 1.0 / max(self._canvas_to_view(box).m11(), 1e-6))
        if hit is None or (hit == "inside" and (self.itemAt(ev.position().toPoint()) is not None or self.socket_at(self.mapToScene(ev.position().toPoint())))):
            return False
        self.source_drag = (preview, box)
        self._source_forward(ev, QEvent.MouseButtonPress)
        return True

    def _source_forward(self, ev, kind):
        preview, box = self.source_drag if self.source_drag is not None else self._source_frame()
        canvas = self._canvas_to_view(box).inverted()[0].map(ev.position())
        pos = preview.canvas_to_widget(canvas.x(), canvas.y())
        fake = QMouseEvent(kind, pos, preview.mapToGlobal(pos.toPoint()), ev.button(), ev.buttons(), ev.modifiers())
        {QEvent.MouseButtonPress: preview.mousePressEvent, QEvent.MouseMove: preview.mouseMoveEvent,
         QEvent.MouseButtonRelease: preview.mouseReleaseEvent}[kind](fake)
        self.viewport().update()

    def _gizmo_end(self):
        d, self.gizmo_drag = self.gizmo_drag, None
        if d["moved"]:
            self.gizmoCommitted.emit(d["cid"], "fx:" + d["eid"], self._gizmo_keys(d))
        self.viewport().update()

    ZONE_COLORS = {"loop": QColor(150, 86, 86), "repeat": QColor(150, 86, 86)}     # (Blender's theme: a Repeat Zone is reddish)
    ZONE_PAD = 24.0
    zones = ()                                   # [(kind, [node ids])] set by the editor's rebuild

    def _draw_zones(self, painter):
        """Blender's zones: a tinted shape round the two ends of each zone and the nodes between (the hull of their boxes, padded)."""
        if not self.zones:
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        for kind, ids in self.zones:
            pts = []
            for i in ids:
                it = self.items_by_id.get(i)
                if it is None:
                    continue
                r = it.sceneBoundingRect().adjusted(-self.ZONE_PAD, -self.ZONE_PAD, self.ZONE_PAD, self.ZONE_PAD)
                pts += [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]
            hull = _hull(pts)
            if len(hull) < 3:
                continue
            path = QPainterPath(hull[0])
            for q in hull[1:]:
                path.lineTo(q)
            path.closeSubpath()
            col = self.ZONE_COLORS.get(kind, self.ZONE_COLORS["repeat"])
            fill = QColor(col)
            fill.setAlpha(60)
            painter.setBrush(fill)
            painter.setPen(QPen(col.lighter(125), 0))
            painter.drawPath(path)
        painter.restore()

    def _draw_grid(self, painter, rect):
        z = self.transform().m11()
        if z * GRID < 6:
            return
        fine = min(1.0, (z * GRID - 6) / 10)
        x0, y0 = math.floor(rect.left() / GRID) * GRID, math.floor(rect.top() / GRID) * GRID
        smooth = bool(painter.renderHints() & QPainter.Antialiasing)
        painter.setRenderHint(QPainter.Antialiasing, False)    # (straight hairlines: smoothing them cost more than all the nodes)
        for n, (step, alpha) in enumerate(((GRID, 9 * fine), (GRID * 5, 16))):
            painter.setPen(QPen(QColor(255, 255, 255, int(alpha)), 0))
            lines = []                       # (in one call: the whole view is drawn again for every spectrum a node shows)
            x = math.floor(rect.left() / step) * step
            while x <= rect.right():
                lines.append(QLineF(x, rect.top(), x, rect.bottom()))
                x += step
            y = math.floor(rect.top() / step) * step
            while y <= rect.bottom():
                lines.append(QLineF(rect.left(), y, rect.right(), y))
                y += step
            painter.drawLines(lines)
        painter.setRenderHint(QPainter.Antialiasing, smooth)

    PUSH_GAP = 40.0

    def _pushed_by(self, nid, x, y, dst):
        """{node: (x, y)} the nodes from `dst` on (everything its outputs lead to) moved right so that node nid, dropped at (x, y) on the
        link into dst, does not sit on them: empty when there is room."""
        it, goal = self.items_by_id.get(nid), self.items_by_id.get(dst)
        if it is None or goal is None:
            return {}
        shift = x + it.w + self.PUSH_GAP - goal.pos().x()
        if shift <= 0:
            return {}
        links = self.editor.graph["links"]
        seen, todo = {dst}, [dst]
        while todo:
            n = todo.pop()
            for l in links:
                if l["from"] == n and l["to"] not in seen and l["to"] != nid:
                    seen.add(l["to"])
                    todo.append(l["to"])
        return {i: (self.items_by_id[i].pos().x() + shift, self.items_by_id[i].pos().y()) for i in seen if i in self.items_by_id and not i.startswith("\0")}

    def _lone_node(self):
        """The one node being dragged if it has no links yet and could go in the middle of one: (id, item)."""
        sel = [(i, it) for i, it in self.items_by_id.items() if it.isSelected()]
        if len(sel) != 1:
            return None
        nid, it = sel[0]
        if any(nid in (l["from"], l["to"]) for l in self.editor.graph["links"]) or not it.has_out or it.node["type"] in ng.WORDS:
            return None
        if not ng.sockets(it.node) or it.node["type"] == ng.PARAMS or ng.is_fixed_value(it.node):    # (any node with an input: a value node's are parameters)
            return None
        if self.press_at.get(nid) in (None, (it.pos().x(), it.pos().y())):
            return None
        return nid, it

    def _hover_link(self, alt=None):
        """Light the link under the node being dragged (dropped there, the link goes through the node; faintly with Alt held:
        dropped there, the node is only moved). alt: whether Alt is held, None to ask the keyboard."""
        if alt is None:
            alt = bool(QApplication.keyboardModifiers() & Qt.AltModifier)
        lone = self._lone_node()
        over = None
        if lone:
            box = lone[1].sceneBoundingRect().adjusted(8, 8, -8, -8)
            near = {id(x) for x in self.scene().items(box) if isinstance(x, Link)}     # (the scene's index: not every link's path is asked)
            for ln, a, b, sock, out in self.link_items:
                if id(ln) in near and ln.path().intersects(box) and a not in (PORT_IN, PORT_OUT) and b not in (PORT_IN, PORT_OUT) and self._fits(lone[0], a, b, sock, out):
                    over = (ln, a, b, sock, out)
                    break
        off = bool(over) and alt
        if over != self.over or off != self.over_off:
            for ln, *_ in self.link_items:
                if ln.lit:
                    ln.normal()
            if over:
                over[0].light(DRAG_W, faint=off)
            self.over, self.over_off = over, off

    def _fits(self, nid, a, b, sock, out):
        """Whether the dragged node nid could go in the middle of the link a -> b (asked once for each link of a drag)."""
        key = (nid, a, b, sock, out)
        if key not in self.fits:
            self.fits[key] = ng.insert_socket(self.editor.graph, nid, a, b, sock, out or None) is not None
        return self.fits[key]

    def _drop_over(self, alt=None):
        """The link the dragged node was let go over, None with Alt held (the node is only moved). The drag's notes are cleared."""
        over, self.over, self.fits, self.over_off = self.over, None, {}, False
        if alt is None:
            alt = bool(QApplication.keyboardModifiers() & Qt.AltModifier)
        return None if alt else over

    @guarded
    def mouseReleaseEvent(self, e):
        if self.source_drag is not None and e.button() == Qt.LeftButton:
            self._source_forward(e, QEvent.MouseButtonRelease)
            self.source_drag = None
            self.viewport().update()
            e.accept()
            return
        if self.gizmo_drag is not None and e.button() == Qt.LeftButton:
            self._gizmo_end()
            e.accept()
            return
        if self.swallow:
            self.swallow = False
            e.accept()
            return
        if self.backdrop_panning is not None and e.button() == self.nav_button:
            self.backdrop_panning = None
            self.unsetCursor()
            e.accept()
            return
        if self.zooming is not None and e.button() == self.nav_button:
            self.zooming = None
            self.unsetCursor()
            e.accept()
            return
        if self.panning is not None and e.button() == self.nav_button:
            back, self.panning = self.panning, None
            if self.pan_wraps:                                           # (the pointer comes back where the pan ended up)
                self.pan_wraps = False
                self.wrap.stop(back)
            self.unsetCursor()
            self.glide.release()
            return
        if self.cancelled:
            self.cancelled = False
            return
        pos = self.mapToScene(e.position().toPoint())
        if self.reverse:
            ln, nid, sock = self.reverse
            self.reverse = None
            self.scene().removeItem(ln)
            snapped = self.end_snap()
            hit = snapped[:3] if snapped else self.socket_at(pos)
            if hit and hit[0] == "out" and hit[1] != nid:     # (as if dragged from that output to this input)
                self.editor.drop_link(hit[1], hit[2], None, ("in", nid, sock), pos, e.globalPosition().toPoint())
            elif hit is None:                                 # let go in the empty (Blender's link drag search): a node to feed it
                self.editor.feed_menu(nid, sock, pos, e.globalPosition().toPoint())
            return
        if self.rubber:
            ln, src, old, out = self.rubber
            self.rubber = None
            self.scene().removeItem(ln)
            for l in self.lifted:                        # (shown again: let go on the same socket it stays; else the graph is redrawn)
                l.setVisible(True)
            self.lifted = []
            snapped = self.end_snap()
            self.editor.drop_link(src, out, old, snapped[:3] if snapped else self.socket_at(pos), pos, e.globalPosition().toPoint())
            return
        if self.cut:
            line, pts, reroute = self.cut
            self.cut = None
            self.scene().removeItem(line)
            path = QPainterPath(pts[0])
            for q in pts[1:]:
                path.lineTo(q)
            stroke = QPainterPathStroker()
            stroke.setWidth(3)
            hit = stroke.createStroke(path)
            if reroute:
                spots = []
                for ln, a, b, sock, out in self.link_items:
                    if not ln.path().intersects(hit):
                        continue
                    steps = max(80, int(ln.path().length() / 2))          # (a point every 2 px: a long link is not stepped over by the stroke)
                    near = [ln.path().pointAtPercent(i / steps) for i in range(steps + 1)]
                    near = [q for q in near if hit.contains(q)]
                    if near:
                        x = sum(q.x() for q in near) / len(near) - RerouteItem.W / 2
                        y = sum(q.y() for q in near) / len(near) - RerouteItem.H / 2
                        spots.append((x, y, a, b, sock, out))
                if spots:
                    self.editor.rerouteRequested.emit(self.editor.eid, spots)
                return
            cut = [(b, sock) for ln, a, b, sock, out in self.link_items if ln.path().intersects(hit) and a != PORT_IN and b != PORT_OUT]
            for ln, a, b, sock, out in self.link_items:         # (the links to and from the group's own sockets)
                if ln.path().intersects(hit) and a == PORT_IN:
                    self.editor.unplug(b, sock, None)
                elif ln.path().intersects(hit) and b == PORT_OUT:
                    self.editor.unplug("", "", sock)
            if cut:
                self.editor.disconnectManyRequested.emit(self.editor.eid, cut)
            return
        self.grabbed = None
        over = self._drop_over(bool(e.modifiers() & Qt.AltModifier))
        lone = self._lone_node() if over else None
        if self.wrap.on:                                   # (the node's drag ends where it got to; the pointer comes back there)
            back, self.plain_pos = self.plain_pos, None
            if back is not None:
                e = QMouseEvent(e.type(), back, e.globalPosition(), e.button(), e.buttons(), e.modifiers())
            self.wrap.stop(back)
        super().mouseReleaseEvent(e)
        moved = {i: (it.pos().x(), it.pos().y()) for i, it in self.items_by_id.items()
                 if self.press_at.get(i) not in (None, (it.pos().x(), it.pos().y()))}
        self.press_at = {}
        for ln, *_ in self.link_items:
            if ln.lit:
                ln.normal()
        if over and lone and list(moved) == [lone[0]]:
            _ln, a, b, sock, out = over
            x, y = moved[lone[0]]
            pushed = self._pushed_by(lone[0], x, y, b)           # (worked out before the graph is drawn again)
            self.editor.insertRequested.emit(self.editor.eid, lone[0], x, y, a, b, sock, out)
            if pushed:                                           # (Blender's: the nodes after it make room - a step of its own, so one undo takes it back)
                self.editor.moveRequested.emit(self.editor.eid, pushed)
        elif moved:
            self.editor.moveRequested.emit(self.editor.eid, moved)
        self.editor.selection_changed()

    def zoom_by(self, k, at=None):
        """Zoom by k (limited), keeping the scene point under `at` (a viewport point) where it is."""
        now = self.transform().m11()
        s = now * k
        # (the view can be outside the limits - a saved one, or 全部顯示 of a wide graph - and must still zoom back in:
        #  a step is allowed when it ends inside them or moves towards them)
        if ZOOM_MIN <= s <= ZOOM_MAX or (s < ZOOM_MIN and k > 1.0) or (s > ZOOM_MAX and k < 1.0):
            if at is None:
                at = self.viewport().mapFromGlobal(QCursor.pos())
            before = self.mapToScene(at)
            self.scale(k, k)
            d = self.mapToScene(at) - before
            self.translate(d.x(), d.y())

    def set_backdrop(self, image):
        """Set the preview image drawn behind nodes without changing the graph view (a frame that holds what lies
        round the canvas too - its text "margin" - is cut to the canvas, as the other previews that do not edit)."""
        try:
            margin = max(0.0, float(image.text("margin") or 0.0)) if image is not None else 0.0
        except ValueError:
            margin = 0.0
        if margin and image is not None and not image.isNull():
            mx, my = (round(image.width() * margin / (1 + 2 * margin)), round(image.height() * margin / (1 + 2 * margin)))
            image = image.copy(mx, my, image.width() - 2 * mx, image.height() - 2 * my)
        self.backdrop = image
        self.viewport().update()
        self._report_backdrop()

    def set_backdrop_visible(self, on):
        self.backdrop_visible = bool(on)
        self.viewport().update()
        self._report_backdrop()
        self.backdropToggled.emit()

    def zoom_backdrop(self, k):
        """Scale only the preview backdrop, keeping the node graph's zoom unchanged."""
        self.backdrop_zoom = min(8.0, max(0.125, self.backdrop_zoom * k))
        self.viewport().update()
        self._report_backdrop()

    def pan_backdrop(self, dx, dy):
        """Move only the preview backdrop (what Alt + middle-drag does) by (dx, dy) px."""
        self.backdrop_offset += QPointF(dx, dy)
        self.viewport().update()

    def backdrop_size(self):
        """(w, h) px the preview picture is drawn at on the viewport (it fits the view, then its own zoom), or None."""
        img = self.backdrop
        if not self.backdrop_visible or img is None or img.isNull():
            return None
        view = self.viewport().rect()
        fit = min(view.width() / img.width(), view.height() / img.height()) * self.backdrop_zoom
        return QSizeF(img.width() * fit, img.height() * fit)

    def _report_backdrop(self):
        """The width the preview picture has on screen, for the player to draw its frames that size (0: it is not seen)."""
        size = self.backdrop_size() if self.isVisible() else None
        w = round(size.width() * self.devicePixelRatioF()) if size is not None else 0
        if w != self.backdrop_w:
            self.backdrop_w = w
            self.backdropWidth.emit(w)

    def _gl_viewport(self):
        """Draw the graph with OpenGL (Qt composes it on the GPU, so many nodes and zooming cost the CPU less); False
        when this computer cannot (the ordinary viewport stays)."""
        try:
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
            from .. import sharedgl
            if not sharedgl.widgets_supported():
                return False
            w = QOpenGLWidget()
            w.setFormat(sharedgl.widget_format())            # (4 samples: smooth edges, as the antialiasing of the software viewport)
            w.setUpdateBehavior(QOpenGLWidget.NoPartialUpdate)
            self.setViewport(w)
            self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
            return True
        except Exception:
            return False

    def _overlay_bar(self, orient, own):
        bar = QScrollBar(orient, self)
        bar.hide()

        def from_own(*_):
            bar.setRange(own.minimum(), own.maximum())
            bar.setPageStep(own.pageStep())
            bar.setSingleStep(own.singleStep())
            bar.setValue(own.value())
            bar.setVisible(False)                           # (the canvas is huge: a bar would say nothing)
            self._place_bars()
        own.rangeChanged.connect(from_own)
        own.valueChanged.connect(lambda v: bar.setValue(v))
        bar.valueChanged.connect(lambda v: own.setValue(v))
        return bar

    def _place_bars(self):
        h, v = self.overlay[Qt.Horizontal], self.overlay[Qt.Vertical]
        w, ht, t = self.width(), self.height(), h.sizeHint().height()
        h.setGeometry(0, ht - t, w - (t if v.isVisible() else 0), t)
        v.setGeometry(w - t, 0, t, ht - (t if h.isVisible() else 0))
        h.raise_()
        v.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_bars()
        self._report_backdrop()

    def showEvent(self, e):
        super().showEvent(e)
        self._report_backdrop()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._report_backdrop()

    @guarded
    def wheelEvent(self, e):
        """The wheel zooms (towards the pointer), as Blender's 2D views; Shift+wheel scrolls sideways, as on the timeline and in
        the curve editor, and Ctrl+wheel up / down; a touchpad's two fingers scroll both ways (Ctrl zooms them)."""
        from . import wheel
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        if mousebind.value_wheel(e.modifiers()) and self.editor.ctrl_wheel(self, e):
            return                                         # (Ctrl + the wheel over a field changes its value, as in the panels)
        if e.modifiers() & Qt.AltModifier and isinstance(self.itemAt(e.position().toPoint()), QGraphicsProxyWidget):
            return super().wheelEvent(e)                   # (Alt over a curve in a node: the curve's own zoom)
        act = mousebind.pick(self.mouse_area, e, ("zoom", "scroll", "hscroll"))     # (按鍵行為: zoom, Shift / Ctrl scroll)
        if wheel.touchpad(e) and not ctrl:
            dx, dy = wheel.pixels(e, 60, 60)
        elif act in ("scroll", "hscroll"):
            n = wheel.notch(e) * 60                        # (Shift: the picture moves with the wheel's top going left)
            dx, dy = (n, 0.0) if act == "hscroll" else (0.0, n)
        elif act is None:
            return
        else:
            if wheel.touchpad(e):
                self.zoom_by(1.15 ** wheel.notch(e), e.position().toPoint())
                return
            if not hasattr(self, "_zoom_glide"):
                self._zoom_glide = ZoomGlide(self, lambda k, at: self.zoom_by(1.15 ** k, at), "node_zoom")
            self._zoom_glide.add(wheel.notch(e), e.position().toPoint())
            return
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - round(dx))
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - round(dy))

    def viewportEvent(self, e):
        k = wheel_pinch(e)
        if k is not None:
            self.zoom_by(k)
            return True
        return super().viewportEvent(e)

    def focusNextPrevChild(self, forward):
        return False                                       # (Tab goes into a group, not to the next widget)

    def event(self, e):
        # the keys this editor uses are its own while it has the focus: the window's clip shortcuts (Ctrl+X cut,
        # Delete, M, Home...) would take them first otherwise
        if e.type() == QEvent.ShortcutOverride and self.claims(e.key(), e.modifiers()):
            e.accept()
            return True
        return super().event(e)

    @staticmethod
    def claims(key, mods):
        """The keys the view takes before a menu shortcut of the window can: the node commands' (快速鍵), Esc, and
        Backspace (which the window would take for 刪除)."""
        mods &= ~Qt.KeypadModifier
        if key in (Qt.Key_Escape, Qt.Key_Backspace):
            return mods == Qt.NoModifier
        return any(shortcuts.matches(cid, key, mods) for cid in NODE_KEYS)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Alt and (self.carrying or self.over):    # (Alt let go: the link under the node is lit again)
            self._hover_link(False)
        super().keyReleaseEvent(e)

    @guarded
    def keyPressEvent(self, e):
        key, mods = e.key(), e.modifiers()
        if isinstance(self.scene().focusItem(), QGraphicsProxyWidget):
            return super().keyPressEvent(e)                # (a curve in a node has the focus: its keys, Delete removes a key)
        if key == Qt.Key_Alt and (self.carrying or self.over):    # (Alt taken up while a node is dragged over a link: it will not go in)
            self._hover_link(True)
        if self.carrying:
            if key in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
                self._put_down(key == Qt.Key_Escape)
            return
        if key == Qt.Key_Escape:                           # (it cancels a dragged link, else the selection goes, else out of the group looked into; the window's Esc - 返回上一層 - is not for here)
            if not self.cancel_drag():
                if self.scene().selectedItems():
                    self.scene().clearSelection()
                    self.editor.selection_changed()
                else:
                    self.editor.leave()
            return
        ed = self.editor
        for cid, fn in (("node.select_all", self._select_all), ("node.deselect", self._deselect),
                        ("node.dissolve", ed.dissolve_selected), ("node.delete", ed.remove_selected),
                        ("node.mute", ed.mute_selected), ("node.collapse", ed.collapse_selected), ("node.duplicate", ed.duplicate_selected),
                        ("node.copy", ed.copy_selected), ("node.paste", ed.paste_here), ("node.grab", ed.grab_selected),
                        ("node.group", ed.group_selected), ("node.ungroup", ed.ungroup_selected),
                        ("node.rename", ed.rename_selected), ("node.tab", ed.tab),
                        ("node.panel", lambda: ed.set_panel(not ed.panel_btn.isChecked())),
                        ("node.frame", ed.frame_selected), ("node.fit", self.link_fit),
                        ("node.backdrop_out", lambda: self.zoom_backdrop(1 / 1.2)),
                        ("node.backdrop_in", lambda: self.zoom_backdrop(1.2)), ("node.add_menu", self._add_menu_here)):
            if shortcuts.matches(cid, key, mods):
                fn()
                return
        super().keyPressEvent(e)

    def _select_all(self):
        for it in self.items_by_id.values():
            it.setSelected(True)
        self.editor.selection_changed()

    def _deselect(self):                                   # (as the timeline's: nothing selected)
        self.scene().clearSelection()
        self.editor.selection_changed()

    def _add_menu_here(self):
        pos = self.mapFromGlobal(self.cursor().pos())
        self.editor.add_menu(self.mapToScene(pos), self.cursor().pos())

    def fit(self):
        r = self.scene().itemsBoundingRect()
        if not r.isEmpty():
            self.fitInView(r.adjusted(-40, -40, 40, 40), Qt.KeepAspectRatio)
            if self.transform().m11() > 1.2:
                self.resetTransform()
                self.centerOn(r.center())


def drop_proxy(proxy):
    """Take a field's proxy out of its scene a turn after it was let go (the scene may have been rebuilt, and the proxy with it)."""
    if shiboken6.isValid(proxy) and proxy.scene() is not None:
        proxy.scene().removeItem(proxy)


def _hull(pts):
    """The convex hull of points pts (QPointF), going round (Andrew's monotone chain)."""
    p = sorted({(q.x(), q.y()) for q in pts})
    if len(p) < 3:
        return [QPointF(*q) for q in p]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for q in p:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(p):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    return [QPointF(*q) for q in lower[:-1] + upper[:-1]]
