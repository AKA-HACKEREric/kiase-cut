"""Node editor: the boxes, reroutes, frames and links drawn on the graph (split from node_editor.py)."""
import shiboken6
import math
import os
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionButton, QGraphicsItem, QGraphicsProxyWidget, QGraphicsPathItem

from .. import fx, nodegraph as ng, soundmeter, textnodes
from .. import theme
from ..i18n import N_, tr
from . import habits, icons, motion, touch, touchsize
from .wrapdrag import WrapDrag
from .node_style import GRIP, DASH, EDGE, FAR, FIELD_BG, FIELD_HOT, FIELD_LINE, GHOST, GHOST_IN, GHOST_ITEM, GRID, HEAD, INK, LABEL, LABEL_W, LINK_BORDER, LINK_COLOR, LINK_W, MAX_LINES, MIN_WIDTH, NODE_BODY, NODE_HEAD, PAD, PLOT_H, RAMP_INTERP, ROW, SELECT, SOCKET_COLORS, SOCKET_R, THUMB_H, WIDTH, WRONG, WRONG_FONT_PX, head_colour, number_text, type_color

theme.bind(__name__, DASH="handle", FIELD_BG="ne_field", FIELD_HOT="handle", FIELD_LINE="groove", INK="text", LABEL="text", LINK_COLOR="ne_link", NODE_BODY="ne_body", NODE_HEAD="ne_head", SELECT="text")


POS_CHANGE, POS_CHANGED = QGraphicsItem.ItemPositionChange, QGraphicsItem.ItemPositionHasChanged
MOVE_SHIFT = None          # while the view lets Qt drag the selection: what each moved item goes on by (the grid snap, node_view._snap_shift)


class _ScreenMove:
    """A node's mouse event as wrapdrag.py reads one (where the pointer is on the screen)."""

    def __init__(self, e):
        self.e = e

    def globalPosition(self):
        return QPointF(self.e.screenPos())


KEEP = os.environ.get("KIASECUT_NODE_KEEP", "1") != "0"         # a node's picture is kept between frames (NodeItem._paint_kept); 0: drawn afresh every frame
KEEP_MAX_PX = 3_000_000                                        # (a node bigger than this on screen is drawn straight: zoomed far in, few are seen)
SOUND_NODES = (ng.SOUND_SOURCE, ng.SOUND_LEVEL)
SOUND_FIELDS = {"sndlevel": "level", "sndchannel": "channel"}     # (the rows of a 聲音來源 node)
LFO_H = 56.0                                                    # (an LFO node: its wave over two seconds, drawn under its rows)
LEVEL_WIDTH, SPECTRUM_H = 300.0, 130.0                             # (電平 → 數值: wide enough to drag its box in)


def meter_params(*names):
    """The number boxes of a 電平 → 數值 node (soundmeter.py's keys), as parameters its fields can drag."""
    labels = {"attack": N_("啟音（秒）"), "release": N_("釋音（秒）"), "lo_hz": N_("低頻（Hz）"), "hi_hz": N_("高頻（Hz）"),
              "floor_db": N_("0 的音量（dB）"), "top_db": N_("1 的音量（dB）")}
    return [fx.Param(k, "float", soundmeter.DEFAULTS[k], *soundmeter.RANGES[k], labels[k]) for k in names]


MEDIA_LABELS = {"image": N_("圖片"), "video": N_("影片"), "compound": N_("複合片段"), "track": N_("軌道")}


class NodeItem(QGraphicsItem):
    """One node: head, an output row, a row for every picture it takes and a row for every parameter with
    its field in it (a number, a tick, a menu, a colour...) - or just its socket's name when a link feeds it.
    Rows: {"y", "kind": out / image / param / panel / shape / shapecolor, "socket", "label", "p"}."""

    def __init__(self, nid, node, editor):
        super().__init__()
        self.nid, self.node, self.editor = nid, node, editor
        self.has_out = node["type"] != "groupout" and ng.has_output(node)
        self.error = None                                   # what is wrong with the node (nodegraph.validate): a red head, the reason on hover
        self.rows = []
        self.pill = None                                    # a 組成列表's item sockets with a link, in order: drawn as one long socket
        self.linked = {l["socket"] for l in editor.graph["links"] if l["to"] == nid}
        if node["type"] == ng.FILTER:                       # (a number input is fed through its parameter too)
            d = ng.node_def(node)
            self.linked |= {n for p, n in d.param_input.items() if ng.PARAM + p in self.linked}
        self.drag = None                                    # a field being dragged: {...}
        self._hover = None                                  # where the mouse is over the node (a field under it has the lighter outline)
        self.hops = {}                                      # (row y, cell) -> motion.Hop: a number that hops as it is dragged
        self.typing = None                                  # (row y, cell) of the field being typed in: its box is drawn, its words are the edit box's
        self.w = max(MIN_WIDTH, float(node.get("width", LEVEL_WIDTH if node["type"] == ng.SOUND_LEVEL else WIDTH)))
        self.sizing = None                                  # while widened: (scene x at the press, width then)
        self.grip = None                                    # while a words box is dragged taller: {scene y at the press, its lines then}
        self.setAcceptHoverEvents(True)
        self._kept = None                                   # its picture as last drawn: (pixmap, what it was drawn from, device px per px, the quick check it passed) - _paint_kept
        self._laid = 0                                      # how many times its rows were laid out
        self.sock_look = None                               # socket_look() as last worked out (None: the links changed, colour_links)
        self._layout()
        self.inline = []                                    # [(parameter, CurveField)] the curves edited inside the node
        self.proxies = []                                   # [(proxy, row, grow)] the widgets inside the node: they follow its width while it is dragged
        self._inline_curves()
        self.spectrum = None                                # (電平 → 數值: the spectrum its box is dragged on)
        self._inline_spectrum()
        if node["type"] in ("groupin", "groupout"):          # (drawn from the group, not nodes of the graph)
            self.setFlags(QGraphicsItem.ItemSendsGeometryChanges)
        else:
            self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setPos(node.get("x", 0.0), node.get("y", 0.0))
        self.setZValue(1)
        self.folding = False                                # (the triangle is pressed)
        self.title = ng.shown_title(node)
        if ng.is_words_graph(editor.graph) and node["type"] in textnodes.NAMES and not node.get("label"):
            self.title = tr(textnodes.NAMES[node["type"]])            # (a text's: 原始內容, 變數)

    def say(self, text):
        """A word of the node's own definition (a label, a choice, a panel) as the node shows it."""
        if self.node["type"] == ng.FILTER or ng.is_drawn(self.node):
            return fx.words(ng.node_def(self.node), text)
        return tr(text) if text else text

    def say_output(self, name, label):
        """An output's label as shown: a Menu Switch's outputs named after its options stay as the user wrote them."""
        if ng.is_dynamic(self.node) and name.startswith("sel_"):
            return label
        if label == "圖像" and ng.is_vecop(self.node) and not ng.is_number_node(self.node) and ng.is_path_graph(self.editor.graph):
            return tr("路徑輪廓")                          # (a 路徑效果's nodes give outlines, not pictures)
        return self.say(label)

    def say_choice(self, q, choice):
        """A choice of menu q as shown (a Menu Switch's own 選單 lists the user's names)."""
        if ng.is_dynamic(self.node) and q.name == "choice":
            return choice
        if ng.is_menu_constant(self.node) and q.name == "choice" and ng.menu_items(self.editor.graph, self.nid):      # (options borrowed from the first menu it is linked into: said as that node says them)
            graph = self.editor.graph
            link = next((l for l in graph["links"] if l["from"] == self.nid and l["socket"].startswith(ng.PARAM)
                         and (graph["nodes"].get(l["to"]) or {}).get("type") == ng.FILTER), None)
            if link is not None:
                return fx.words(ng.node_def(graph["nodes"][link["to"]]), choice)
        return self.say(choice)

    def lines(self):
        """How many lines tall a words box of the node (a string's, a text's) is drawn (dragged by its corner, as Blender's resizable boxes)."""
        if self.grip:                                      # (being dragged: the node itself changes when it is let go)
            return self.grip["now"]
        try:
            return max(1, min(MAX_LINES, int(self.node.get("lines") or 1)))
        except (TypeError, ValueError):
            return 1

    def relayout(self):
        """The rows again (a box was dragged taller or shorter)."""
        self.prepareGeometryChange()
        self.rows.clear()
        self._layout()
        self.update()
        for view in self.scene().views() if self.scene() else ():
            view.reroute(self.nid)

    def grip_row(self, pos):
        """The words row whose corner grip is under pos (item coordinates), or None."""
        for r in self.rows:
            if r["kind"] in ("string", "text") and self.has_field(r):
                box = self.field_rect(r)
                if QRectF(box.right() - GRIP, box.bottom() - GRIP, GRIP, GRIP).contains(pos):
                    return r
        return None

    def _layout(self):
        node, rows = self.node, self.rows
        self._laid += 1
        self.sock_look = None
        y = HEAD + PAD

        def add(kind, label, socket=None, p=None, panel=None, h=ROW, shown=None):
            """shown: what the row reads (label translated, unless said: a name the user gave, or a node's own words
            through self.say). label stays as written: a panel is remembered open by it."""
            nonlocal y
            rows.append({"y": y, "kind": kind, "socket": socket, "label": label, "p": p, "panel": panel, "h": h,
                         "shown": (tr(label) if label else label) if shown is None else shown})
            y += h
            if kind == "param" and p is not None and p.type in ("curve", "gradient") and socket not in self.linked:     # (its picture, under the label - gone while an effect parameter gives it)
                rows.append({"y": y, "kind": "plot", "socket": None, "label": "", "shown": "", "p": p, "panel": None, "h": PLOT_H[p.type]})
                y += PLOT_H[p.type]
        words = ng.is_words_graph(self.editor.graph)
        if words and node["type"] == ng.INPUT:
            add("out", N_("字串"), p="")
        elif words and node["type"] == ng.PARAMS:
            for x in ng.exposed(self.editor.graph):
                add("expose", x["label"], p=x, shown=x["label"])
        elif node["type"] in (ng.PARAMS, ng.INPUT):
            if node["type"] == ng.INPUT:                       # (Blender's Group Input: the picture, then the parameters)
                add("out", N_("路徑輪廓") if ng.is_path_graph(self.editor.graph) else N_("圖像"), p="")
            used = ng.params_used(self.editor.graph, self.nid) if ng.used_only(node) else None
            for x in ng.exposed(self.editor.graph):
                if used is None or x["name"] in used:              # (a 參數輸入 that lists only what it is linked from)
                    add("expose", x["label"], p=x, shown=x["label"])
            add("ghost", N_("（拉出一條線來新增參數）"))
        elif node["type"] == "groupin":
            for i in node["items"]:
                add("out", i["label"], p=i["name"], shown=i["label"])
            add("ghost", N_("（拉出一條線來新增輸入）"))
        elif node["type"] == "groupout":
            for i in node["items"]:
                add("image", i["label"], i["name"], shown=i["label"])
            add("image", N_("（拉一條線進來新增輸出）"), GHOST_IN)
        elif node["type"] == ng.GROUP:
            for name, label in ng.sockets(node):
                q = ng.group_input_param(self.editor.graph, self.nid, name)
                if q is not None:                              # (a number: a field with the value this group node gives, its socket on the left)
                    add("param", label, name, p=q, shown=label)
                else:
                    add("image", label, name, shown=label)
            for name, label in ng.outputs(node):
                add("out", label, p=name, shown=label)
        elif self.has_out:
            for name, label in self.shown_outputs():
                add("out", label, p=name, shown=self.say_output(name, label))
        if node["type"] == ng.OUTPUT:
            add("image", N_("路徑輪廓") if ng.is_path_graph(self.editor.graph) else N_("結果"), "src")
        elif node["type"] == ng.VIEWER:
            add("image", N_("字串") if words else N_("圖像"), "src")
        elif node["type"] == ng.SOUND_SOURCE:                            # (its output above, what it hears here)
            if ng.SOUND_PICK not in self.linked:                         # (an effect parameter's: each clip chooses in the 效果 panel)
                add("sndlevel", N_("時間線"))
            add("sndchannel", N_("來源"), ng.SOUND_PICK)
        elif node["type"] == ng.LFO:
            add("image", N_("時間"), ng.LFO_TIME)
            add("lfowave", "", h=LFO_H)
        elif node["type"] == ng.SOUND_LEVEL:
            add("image", N_("聲音"), ng.SOUND_SOCKET)
            add("spectrum", "", h=SPECTRUM_H)
            for p in meter_params("attack", "release"):
                add("param", p.label, p=p)
            opened = self.editor.panel_opened(self.nid, N_("框的數值"), False)
            add("panel", N_("框的數值"), panel=opened)
            if opened:
                for p in meter_params("lo_hz", "hi_hz", "floor_db", "top_db"):
                    add("param", p.label, p=p)
        elif ng.valuenodes.is_rack(node):                                # (全局參數: which parameter, picked from a menu)
            add("rackpick", N_("參數"))
        elif ng.valuenodes.is_canvas(node):                              # (畫布解析度: which canvas, picked from a menu)
            add("canvaspick", N_("畫布"))
        elif node["type"] == ng.FILTER or ng.is_drawn(node):         # (a built-in shape, a text, a vector or a sound picture node: its fields)
            d = ng.node_def(node)
            socket = lambda p: ng.PARAM + p.name if ng.has_socket(p) else None
            named = self.editor.node_values(self.nid).named
            shown = lambda name: fx.shown(d, name, named)            # (@show: only the rows the settings use)
            if ng.valuenodes.is_format(node):                        # (格式化: its template, typed here as a 字串 node's words - its {names} are the inputs below)
                add("string", "", h=ROW * self.lines())
            self.pill = [sk for sk, _a, _o in ng.list_links(self.editor.graph, self.nid)] if ng.is_list_maker(node) and self.nid in self.editor.graph["nodes"] else None
            if self.pill is not None:                                # (組成列表: one long socket, a place on it for every link and one more for the next)
                add("image", N_("項目"), GHOST_ITEM, h=ROW * (len(self.pill) + 1))
            elif node["type"] == ng.FILTER:
                pair = next((q for q in d.params if q.name == fx.pair_of(d, "src", named)), None)
                if shown("src") and not (ng.is_constant(node) and "src" not in self.linked):       # (a constant reads no picture: its input is only there while an old link uses it)
                    named_by_user = ng.is_dynamic(node)
                    counted = {"stats": N_("數值 {n}"), "str_join": N_("字串 {n}")}.get(d.dynamic)       # (inputs only numbered: said in the interface's language)
                    first = tr(counted).format(n=1) if counted else d.src_label if named_by_user else self.say(fx.label_of(d, "src", d.src_label, named))
                    add("param", d.src_label, "src", pair, shown=first) if pair is not None else add("image", d.src_label, "src", shown=first)
                counted = {"stats": N_("數值 {n}"), "str_join": N_("字串 {n}")}.get(d.dynamic)
                for k, (name, label) in enumerate(d.inputs):
                    if shown(name):
                        pair = next((q for q in d.params if q.name == fx.pair_of(d, name, named)), None)
                        said = tr(counted).format(n=k + 2) if counted else label if ng.is_dynamic(node) or ng.valuenodes.is_format(node) else self.say(fx.label_of(d, name, label, named))      # (a Menu Switch's options, a 格式化's names: the user's; @label: as the settings are)
                        if pair is not None:                       # (a number input: its box on the row, gone while a link feeds it)
                            add("param", label, name, pair, shown=said)
                        else:
                            add("image", label, name, shown=said)
                if ng.is_dynamic(node):                            # (Blender's empty socket: a link let go on it makes an option)
                    add("image", N_("（拉一條線進來新增選項）"), GHOST_ITEM)
            elif ng.is_vecop(node):                                    # (a vector node: the outlines it takes, then the empty one to drag a link into)
                for i, (sock, label) in enumerate(s for s in ng.sockets(node) if not s[0].startswith(ng.PARAM)):
                    add("image", label, sock, shown=tr(label) if node.get("op") in ng.DUAL_OPS and i < 2 or node.get("op") in ng.SINGLE_LABELS else tr("矢量 {n}").format(n=i + 1))
                if ng.is_dynamic(node):
                    add("image", N_("（拉一條線進來新增輸入）"), GHOST_ITEM)
            else:                                                      # (pictures to paint its fill and its outline with, then where it sits)
                if ng.is_soundpic(node):                               # (波形 / 頻譜: the sound it draws first)
                    add("image", N_("聲音"), ng.SOUND_SOCKET)
                elif ng.is_text(node):                                   # (a text: its words - or a string node's - and font first)
                    add("text", N_("文字"), ng.TEXT_SOCKET, h=ROW * self.lines() if ng.TEXT_SOCKET not in self.linked else ROW)
                    add("font", N_("字體"), ng.FONT_SOCKET)
                else:
                    for _part, sock, label in ng.ASSET_PAINTS:
                        add("image", label, sock)
                places = ng.node_place_params(node)                    # (頻譜資料: none)
                opened = bool(places) and self.editor.panel_opened(self.nid, N_("位置"), True)
                if places:
                    add("panel", N_("位置"), panel=opened, shown=tr("位置", "node"))
                if opened:
                    for p in places:
                        add("param", p.label, socket(p), p, shown=self.say(p.label))
            paired = set(d.param_input)
            for p in (q for q in d.params if q.panel is None and shown(q.name) and q.name not in paired):
                add("param", p.label, socket(p), ng.menu_constant_param(self.editor.graph, self.nid, p), shown=self.say(p.label))
            for name, closed in d.panels:
                opened = self.editor.panel_opened(self.nid, name, not closed)
                add("panel", name, panel=opened, shown=self.say(name))
                if opened:
                    for p in (q for q in d.params if q.panel == name and shown(q.name) and q.name not in paired):
                        add("param", p.label, socket(p), p, shown=self.say(p.label))
        elif node["type"] == ng.STRING:                                  # (Blender's String constant: its output above, the words here)
            add("image", N_("字串"), ng.WORD_VALUE)                      # (the socket an effect parameter feeds; the box goes while one does)
            if ng.WORD_VALUE not in self.linked:
                add("string", "", h=ROW * self.lines())                  # (its box as many lines tall as it was dragged to)
        elif node["type"] == ng.FONT:                                    # (Blender's Font constant: its output above, the font here)
            add("image", N_("字體"), ng.WORD_VALUE)
            if ng.WORD_VALUE not in self.linked:
                add("fontvalue", "")
        elif node["type"] == ng.SOURCE and node.get("kind") == "shape":
            add("shape", N_("形狀"))
            add("shapecolor", N_("顏色"))
        elif node["type"] == ng.SOURCE and node.get("kind") in MEDIA_LABELS:     # (which picture / video / compound / track: in the node)
            add("media", MEDIA_LABELS[node["kind"]])
            if node["kind"] == "compound":                                     # (a static one drawn afresh at the time it is read: the effects inside that read the time move)
                add("live", N_("讀取時間"))
        if self.editor.show_thumbs and node["type"] not in (ng.OUTPUT, ng.VIEWER, ng.PARAMS, ng.GROUP, "groupin", "groupout") + SOUND_NODES:
            for name, _label in self.shown_outputs():
                add("thumb", "", p=name, h=THUMB_H)
        if self.collapsed():
            rows[:] = [r for r in rows if r["kind"] == "out" or r["socket"] in self.linked or self.main_input(r, rows)]
            y = HEAD + PAD
            for r in rows:
                r["y"] = y
                y += r["h"]
        self.h = y + PAD

    def collapsed(self):
        """Whether the node is folded (H): only its outputs, its main inputs (main_input) and the inputs a link feeds are left under the head."""
        return bool(self.node.get("collapsed")) and ng.collapsible(self.node)

    def main_input(self, r, rows):
        """Whether row r (of rows, all the node has) is an input the node is nothing without, which it keeps when it is folded: pictures
        and sounds, its first input, a text's words, and of a node that works with values (數學, 混色, 組合色彩) all of them, A and B."""
        sock = r["socket"]
        if not sock or sock == GHOST_ITEM:
            return False
        if r["kind"] == "image" or sock in ("src", ng.TEXT_SOCKET):
            return True
        return r["kind"] == "param" and not sock.startswith(ng.PARAM) and any(x["socket"] == "src" and x["kind"] == "param" for x in rows)

    def _inline_curves(self):
        """A curve or gradient parameter is edited in place: the keyframe editor's plot and its buttons, the ramp's bar and
        its stop's fields, over the row of its picture."""
        from .curvefield import CurveField
        from .gradientbar import GradientEditor
        for r in self.rows:
            if r["kind"] != "plot" or r["p"] is None:
                continue
            q = r["p"]
            if q.type == "gradient":
                self._inline_gradient(r, q, GradientEditor(compact=True))
                continue
            w = CurveField(compact=True)
            box = self.field_rect(r)
            proxy = QGraphicsProxyWidget(self)
            proxy.setWidget(w)
            proxy.setCacheMode(QGraphicsItem.DeviceCoordinateCache)      # (the widget is drawn again only when it changes, not for every frame of the view)
            proxy.setGeometry(box)
            self.proxies.append((proxy, r, 0))
            w.set_value(self.editor.node_values(self.nid).get(q.name))
            w.live.connect(lambda keys, q=q: self.editor.curve_live(self.nid, q, keys))
            w.finished.connect(lambda keys, q=q: self.editor.curve_done(self.nid, q, keys))
            self.inline.append((q, w))

    def _inline_gradient(self, r, q, w):
        box = self.field_rect(r)
        proxy = QGraphicsProxyWidget(self)
        proxy.setWidget(w)
        proxy.setCacheMode(QGraphicsItem.DeviceCoordinateCache)      # (the widget is drawn again only when it changes, not for every frame of the view)
        proxy.setGeometry(box.adjusted(-4, 0, 4, 0))
        self.proxies.append((proxy, r, 4))
        w.set_stops(fx.gradient_stops(self.editor.node_values(self.nid).get(q.name)))
        w.bar.sampler = self.ramp_sampler                  # (the bar shows the node's own interpolation)
        w.bar.changed.connect(lambda stops, q=q: self.editor.curve_live(self.nid, q, stops))      # (a drag: the node and the preview follow)
        w.bar.committed.connect(lambda stops, q=q: self.editor.curve_done(self.nid, q, stops))
        self.inline.append((q, w))

    def _inline_spectrum(self):
        r = next((r for r in self.rows if r["kind"] == "spectrum"), None)
        if r is None:
            return
        from .sounddialog import BoxSpectrum
        w = BoxSpectrum()
        w.setMinimumSize(0, 0)
        proxy = QGraphicsProxyWidget(self)
        proxy.setWidget(w)
        proxy.setCacheMode(QGraphicsItem.DeviceCoordinateCache)      # (the widget is drawn again only when it changes, not for every frame of the view)
        proxy.setGeometry(QRectF(10, r["y"] + 2, self.w - 20, r["h"] - 4))
        self.proxies.append((proxy, r, 0))
        w.changed.connect(lambda box: self.editor.meter_live(self.nid, box))
        w.done.connect(lambda box: self.editor.meter_done(self.nid, box))
        self.spectrum = proxy
        self.refresh_spectrum()

    def refresh_spectrum(self):
        """The node's box, and the sound it measures at the playhead."""
        if self.spectrum is not None:
            self.editor.fill_spectrum(self.nid, self.spectrum.widget())

    def refresh_inline(self):
        """The curves again from the parameters (an undo, a keyframe, another view of the same node changed them)."""
        self.refresh_spectrum()
        if not self.inline:
            return
        vals = self.editor.node_values(self.nid)
        for q, w in self.inline:
            if q.type == "gradient":
                w.set_stops(fx.gradient_stops(vals.get(q.name)))
                w.bar.update()
            else:
                w.set_value(vals.get(q.name))

    def shown_outputs(self):
        """[(name, label)] of the outputs the node shows (@show on an @output: Blender's sockets that depend on the settings)."""
        outs = ng.outputs(self.node)
        if self.node["type"] != ng.FILTER:
            return outs
        d = ng.node_def(self.node)
        if not d.input_show and not getattr(d, "labels", None):
            return outs
        named = self.editor.node_values(self.nid).named
        return [(name, fx.label_of(d, name, label, named)) for name, label in outs if fx.shown(d, name, named)]     # (@label: 分離色彩's 色相 in HSV)

    def row_of(self, socket):
        if self.pill is not None and socket in self.pill:         # (a link of a 組成列表: on its one long socket)
            socket = GHOST_ITEM
        r = next((r for r in self.rows if r["socket"] == socket), None)
        if r is None and socket.startswith(ng.PARAM):             # (a number input's box: a link of its parameter ends on the row of the input)
            r = next((r for r in self.rows if r["kind"] == "param" and r["p"] is not None and r["socket"]
                      and not r["socket"].startswith(ng.PARAM) and ng.PARAM + r["p"].name == socket), None)
        return r

    def input_pos(self, socket):
        if self.pill is not None and (socket == GHOST_ITEM or socket in self.pill):     # (組成列表: the link's place on the long socket; a new one after the last)
            r = self.row_of(GHOST_ITEM)
            k = self.pill.index(socket) if socket in self.pill else len(self.pill)
            return self.mapToScene(QPointF(0, r["y"] + ROW * (k + 0.5) if r else HEAD))
        r = self.row_of(socket)
        return self.mapToScene(QPointF(0, r["y"] + ROW / 2 if r else HEAD))

    def slot_at(self, pos):
        """The place (from 0) on a 組成列表's long socket that scene point pos is at."""
        r = self.row_of(GHOST_ITEM)
        y = self.mapFromScene(pos).y() - (r["y"] if r else HEAD)
        return min(max(int(y // ROW), 0), len(self.pill or ()))

    def output_pos(self, out=""):
        if self.node["type"] in (ng.PARAMS, ng.INPUT):
            r = next((r for r in self.rows if (r["kind"] in ("expose", "ghost") and (r["p"]["name"] if r["p"] else GHOST) == out)
                      or (r["kind"] == "out" and out == "")), None)
        else:
            r = next((r for r in self.rows if (r["kind"] == "out" and (r["p"] or "") == out) or (r["kind"] == "ghost" and out == GHOST)), None)
        return self.mapToScene(QPointF(self.w, (r["y"] if r else HEAD + PAD) + ROW / 2))

    def outputs(self):
        """[(output name, scene point)]: one for a picture, one for each parameter (and the empty one) of a 參數輸入."""
        if self.node["type"] in (ng.PARAMS, ng.INPUT):
            return [(name, self.output_pos(name)) for name in
                    (("" if r["kind"] == "out" else r["p"]["name"] if r["p"] else GHOST) for r in self.rows if r["kind"] in ("expose", "ghost", "out"))]
        return [((r["p"] or "") if r["kind"] == "out" else GHOST, self.output_pos((r["p"] or "") if r["kind"] == "out" else GHOST))
                for r in self.rows if r["kind"] in ("out", "ghost")]

    def out_colour(self, out=""):
        """The colour of the output `out`: Blender's socket types - a picture, a string, a font, or what a parameter holds."""
        t = self.node["type"]
        zone = self._adapt_colour(out=out)
        if zone is not None:
            return zone
        held = self._list_colour(out=out)
        if held is not None:
            return held
        if t in ng.WORDS:
            return SOCKET_COLORS["string" if t == ng.STRING else "font"]
        if t in SOUND_NODES:
            return SOCKET_COLORS["sound" if t == ng.SOUND_SOURCE else "float"]
        if t in (ng.PARAMS, ng.INPUT):
            r = next((r for r in self.rows if r["kind"] == "expose" and r["p"] and r["p"]["name"] == out), None)
            if r is not None:
                return type_color(r["p"]["type"])
            if t == ng.INPUT and ng.is_words_graph(self.editor.graph):
                return SOCKET_COLORS["string"]
            if t == ng.INPUT and ng.is_path_graph(self.editor.graph):      # (a 路徑效果's: the outline of the clip)
                return SOCKET_COLORS["outline"]
        if t == ng.FILTER:
            return type_color(fx.for_node(self.node).socket_type("out", out))
        if ng.is_number_node(self.node):
            return SOCKET_COLORS["float"]
        if ng.number_output(self.node, out):                           # (a path zone input's 第幾次)
            return SOCKET_COLORS["int"]
        if ng.is_asset(self.node) or ng.is_text(self.node) or ng.is_vecop(self.node) or (t == ng.SOURCE and self.node.get("kind") == "image"):
            return SOCKET_COLORS["outline"]
        return SOCKET_COLORS["image"]

    def _list_kind(self, out=None, sock=None):
        """What output `out` / input `sock` holds when it has to do with a 列表: ("list", kind of its items) for a socket that
        carries a list, ("item", kind) for a 取第幾項's output (one item of the list linked in); None for any other socket.
        The kind is "outline" for outlines, K's name otherwise; numbers: "float"."""
        node = self.node
        if node["type"] != ng.FILTER:
            return None
        graph = self.editor.graph
        reader = getattr(self.editor.view, "reader", None)
        if reader is None or self.nid not in reader.nodes:
            reader = None
        if self.pill is not None and sock is not None:
            held = reader.items(self.nid) if reader else ("float", False)
            return "list", ("outline" if held[0] == "outline" else held[0])
        d = fx.for_node(node)
        if out is not None:
            if getattr(d, "item_of", None):
                up = reader.feed.get((self.nid, ng.PARAM + d.item_of)) if reader else None
                if up is None:                                   # (nothing linked in: an item of anything)
                    return "item", None
                got = reader.source(self.nid, out)
                return ("item", got[1].kind) if got else ("item", None)
            if d.socket_types.get(("out", out)) != "list":
                return None
            return "list", (reader.items(self.nid, out)[0] if reader else "float")
        name = sock[len(ng.PARAM):] if sock.startswith(ng.PARAM) else None
        p = next((q for q in d.params if q.name == name), None)
        if p is None or getattr(p, "kind", None) != "list":
            return None
        up = reader.feed.get((self.nid, sock)) if reader else None
        return "list", (reader.items_at(up)[0] if up else "float")

    def _list_colour(self, out=None, sock=None):
        got = self._list_kind(out, sock)
        if got is None or (got[0] == "list" and got[1] == "float"):  # (a list of numbers keeps the list's own colour)
            return None if got is None else SOCKET_COLORS["list"]
        if got[1] is None:                                          # (取第幾項 with no list linked in: takes the kind of what comes)
            return SOCKET_COLORS["other"]
        return SOCKET_COLORS["outline"] if got[1] == "outline" else type_color(got[1])

    def sock_shape_of(self, out=None, sock=None):
        """The shape the socket is drawn with: a square for one that carries a 列表, else out_shape / in_shape."""
        got = self._list_kind(out, sock)
        if got is not None and got[0] == "list":
            return "list"
        return self.out_shape(out) if out is not None else self.in_shape(sock)

    ADAPT_MATH = ("builtin:nodes/math", "builtin:nodes/stats")      # (one number or a picture: the colour of what is linked in)

    def _adapt_colour(self, out=None, sock=None):
        """The colour of output `out` / input `sock` of a node whose sockets take the kind of what is linked in (the user's
        choice, 2026-12-16): a 迴圈區域's ends, 切換 / 索引切換 / 選單切換 (each input its own, the output the one picked), 數學 and
        多輸入統計 (a picture linked in: a picture). With nothing linked: the colour of a socket that takes anything (格式化字串's).
        None for any other node or socket."""
        node = self.node
        if node["type"] != ng.FILTER or getattr(self, "_adapting", False):
            return None
        ref = node.get("ref")
        self._adapting = True                                   # (a loop of links would ask round and round)
        try:
            if ref in (ng.LOOP_IN, ng.LOOP_OUT):
                return self._zone_colour(out, sock)
            if ng.is_switch(node):
                if sock is not None:
                    return None if sock.startswith(ng.PARAM) else self._feed_colour(sock) or SOCKET_COLORS["other"]
                if out.startswith("sel_"):
                    return None
                ins = [s for s, _l in ng.sockets(node) if not s.startswith(ng.PARAM)]
                pick = self._switch_pick()
                for s_ in ([pick] if pick in ins else []) + ins:
                    got = self._feed_colour(s_)
                    if got is not None:
                        return got
                return SOCKET_COLORS["other"]
            if ref in self.ADAPT_MATH:
                if sock is not None:
                    return self._feed_colour(sock)
                return SOCKET_COLORS["image"] if self.out_shape(out) == "field" else None
        except Exception:                                       # (a colour only: never in the way of drawing)
            return None
        finally:
            self._adapting = False
        return None

    def _feed_colour(self, sock):
        """The colour of what is linked into `sock` (None: nothing is)."""
        link = self.editor.link_at(self.nid, sock)
        if link is None and sock.startswith(ng.PARAM):
            alt = ng.canonical(self.editor.graph, self.nid, sock)
            link = self.editor.link_at(self.nid, alt) if alt != sock else None
        if link is None or link["from"] not in self.editor.view.items_by_id:
            return None
        return self.editor.view.colour_up(link["from"], link.get("out") or "")

    def _switch_pick(self):
        """The input a switch passes on now, by its settings (None: not known - a setting linked in)."""
        d = fx.for_node(self.node)
        vals = self.editor.node_values(self.nid)
        return next((sock for sock, conds in d.input_use.items() if fx._holds(conds, {q.name: vals.get(q.name) for q in d.params})), None)

    def _zone_colour(self, out=None, sock=None):
        """A 迴圈區域's end carries whatever is linked in: both ends take the colour of what goes into the input's 輸入 (else of
        what goes into the output's 結果); with nothing linked, a socket that takes anything."""
        if (sock is not None and sock != "src") or out in ("index", "total"):
            return None
        reader = getattr(self.editor.view, "reader", None)
        if reader is None or self.nid not in reader.nodes:
            return SOCKET_COLORS["other"]
        graph = self.editor.graph
        zin = self.nid if self.node.get("ref") == ng.LOOP_IN else ng.zones.partner(graph, self.nid)
        zout = self.nid if self.node.get("ref") == ng.LOOP_OUT else ng.zones.partner(graph, self.nid)
        for end in (zin, zout):
            up = reader.feed.get((end, "src")) if end else None
            got = reader.source(*up) if up else None
            if got is not None and got[1].kind != "any":
                kind = got[1].kind
                return SOCKET_COLORS["outline"] if kind == "outline" or got[1].outline and ng.is_path_graph(graph) else type_color(kind)
        return SOCKET_COLORS["other"]

    def _paint_lfo(self, p, box):
        """An LFO node's wave over two seconds from the clip's start (the playhead a line on it), as the LFO dialog draws it."""
        from .. import lfo
        spec = self.node.get("lfo") or lfo.make()
        pts = lfo.points(spec, 2.0, 80)
        vals = [v for _t, v in pts]
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-9:
            lo, hi = lo - 1.0, hi + 1.0
        p.save()
        p.setPen(QPen(QColor("#2a2a2a"), 1))
        p.setBrush(QColor("#121212"))
        p.drawRect(box)
        path = QPainterPath()
        for i, (t, v) in enumerate(pts):
            at = QPointF(box.left() + box.width() * t / 2.0, box.bottom() - 3 - (box.height() - 6) * (v - lo) / (hi - lo))
            path.moveTo(at) if i == 0 else path.lineTo(at)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(SOCKET_COLORS["float"]), 1.5))
        p.drawPath(path)
        if ng.LFO_TIME not in self.linked:
            now = (self.editor.t / ng.US) % 2.0
            p.setPen(QPen(QColor("#808080"), 1))
            x = box.left() + box.width() * now / 2.0
            p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
        p.restore()

    def in_colour(self, sock):
        """The colour of input `sock`."""
        zone = self._adapt_colour(sock=sock)
        if zone is not None:
            return zone
        held = self._list_colour(sock=sock)
        if held is not None:
            return held
        if self.node["type"] == ng.LFO:
            return SOCKET_COLORS["float"]
        if self.node["type"] in SOUND_NODES or (sock == ng.SOUND_SOCKET and ng.is_soundpic(self.node)):
            return SOCKET_COLORS["sound"]
        if self.node["type"] in (ng.OUTPUT, ng.VIEWER) and ng.is_words_graph(self.editor.graph):
            return SOCKET_COLORS["string"]
        if self.node["type"] == ng.OUTPUT and ng.is_path_graph(self.editor.graph):
            return SOCKET_COLORS["outline"]
        if ng.is_vecop(self.node) and (sock == GHOST_ITEM or sock in ng.vecop_sockets(self.node)):
            return SOCKET_COLORS["outline"]
        if self.node["type"] in ng.WORDS:
            return SOCKET_COLORS["string" if self.node["type"] == ng.STRING else "font"]
        r = self.row_of(sock)
        if not r:
            return SOCKET_COLORS["image"]
        if self.node["type"] == ng.FILTER and (("in", sock) in fx.for_node(self.node).socket_types):
            return type_color(fx.for_node(self.node).socket_type("in", sock))
        kind = r["kind"]
        if kind == "text":
            return SOCKET_COLORS["string"]
        if kind == "font":
            return SOCKET_COLORS["font"]
        if kind == "param" and r["p"] is not None:
            return type_color(getattr(r["p"], "kind", None) or r["p"].type)      # (a 列表 typed in as words: the colour of what the socket carries)
        return SOCKET_COLORS["image"]

    def sockets(self):
        """[(socket name, scene point)] of the sockets a link can end at."""
        got = [(r["socket"], self.input_pos(r["socket"])) for r in self.rows
               if r["socket"] and r["kind"] in ("image", "param", "text", "font", "sndchannel")]
        if self.pill:                                               # (every link on a 組成列表's long socket can be picked up at its place)
            got = [(sk, self.input_pos(sk)) for sk in self.pill] + got
        return got

    def itemChange(self, change, value):
        if change == POS_CHANGED and self.scene() is not None:
            for view in self.scene().views():
                view.reroute(self.nid)
        elif change == POS_CHANGE and MOVE_SHIFT is not None and self.isSelected():
            value = value + MOVE_SHIFT
        return super().itemChange(change, value)

    def boundingRect(self):
        return QRectF(-SOCKET_R - 1, -1, self.w + SOCKET_R * 2 + 2, self.h + 2)

    # -- fields ---------------------------------------------------------------------------------------
    def field_rect(self, r, cell=0, cells=1):
        if r["kind"] == "plot":
            return QRectF(10, r["y"] + 2, self.w - 20, r["h"] - 4)
        if r["kind"] in ("string", "fontvalue"):                   # (the whole row: it has no label)
            return QRectF(10, r["y"] + 3, self.w - 20, r["h"] - 6)
        x0 = self.w * LABEL_W
        w = (self.w - 10 - x0) / cells
        return QRectF(x0 + cell * w + (2 if cell else 0), r["y"] + 3, w - (2 if cells > 1 and cell < cells - 1 else 0),
                      (r["h"] if r["kind"] == "text" else ROW) - 6)

    def has_field(self, r):
        if r["kind"] == "param":
            return not (r["socket"] and r["socket"] in self.linked) and r["p"].type not in ("curve", "gradient")
        if r["kind"] in ("text", "font", "sndchannel"):
            return r["socket"] not in self.linked                 # (a string / font node's value replaces the box)
        return r["kind"] in ("shape", "shapecolor", "plot", "string", "fontvalue", "media", "live", "sndlevel", "rackpick", "canvaspick")

    def field_at(self, pos):
        """(row, cell) of the field under pos (item coordinates), or the panel header row, else None."""
        for r in self.rows:
            if not (r["y"] <= pos.y() < r["y"] + r["h"]):
                continue
            if r["kind"] == "panel":
                return r, 0
            if not self.has_field(r):
                return None
            n = 3 if r["kind"] == "param" and r["p"].type == "vec3" else 2 if r["kind"] == "param" and r["p"].type == "vec2" else 1
            for i in range(n):
                if self.field_rect(r, i, n).contains(pos):
                    return r, i
            if touchsize.on():                              # (a finger: anywhere in the row's height, the nearest cell)
                rects = [self.field_rect(r, i, n) for i in range(n)]
                k = touchsize.hit(rects, pos, (r["y"], r["y"] + r["h"]))
                return None if k is None else (r, k)
        return None

    def paint(self, p, option, widget=None):
        ex = exporting(self)
        lod = (FAR * 0.75 if ex.get("simplify") else 1.0) if ex else option.levelOfDetailFromTransform(p.worldTransform())   # (匯出節點圖: every detail, or 簡化顯示 as zoomed out)
        if ex or lod < FAR or widget is None or not KEEP or not self._paint_kept(p, lod, widget):
            self._draw(p, lod, ex)

    # -- its picture, kept ---------------------------------------------------------------------------------
    # Drawing a node is a few hundred painter calls made from Python (about half a millisecond), and the whole view is drawn
    # again for every step of a drag, a pan or a zoom. So the node is drawn once into a picture at the size it has on screen
    # and that is put down until what it shows changes (_look) or the zoom does.
    def _look(self, vals):
        """What the node's picture is drawn from, as something to compare: when it is the same, so is the picture."""
        ed, node = self.editor, self.node
        t = node["type"]
        view = getattr(ed, "view", None)
        hops = tuple((k, h.off) for k, h in self.hops.items() if h.off) if self.hops else ()
        src = ed.sources.get(self.nid)
        viewed = getattr(ed, "viewed", None)
        extra = ()
        if t in SOUND_NODES or t == ng.LFO:                       # (they show a number at the playhead, the names of sounds)
            extra = (ed.t, ed.meter_number(self.nid) if t == ng.SOUND_LEVEL else None,
                     ed.lfo_number(self.nid) if t == ng.LFO and ng.LFO_TIME not in self.linked else None,
                     tuple(ed.sound_name(self.nid, SOUND_FIELDS[r["kind"]]) for r in self.rows if r["kind"] in SOUND_FIELDS))
        elif t == ng.SOURCE and node.get("kind") in MEDIA_LABELS:
            extra = ed.media_name(node["kind"], src or {})
        elif t == ng.GROUP:
            extra = ed.vfx_users.get(node.get("vfx"), 0)
        thumbs = tuple(img.cacheKey() if img is not None else None
                       for img in (ed.thumb_image(self.nid, r["p"]) for r in self.rows if r["kind"] == "thumb")) if ed.show_thumbs else ()
        if self.sock_look is None or ng.is_switch(node):           # (a switch's output: the colour of the input picked now)
            self.sock_look = self.socket_look()
        return (getattr(view, "look", 0), self.sock_look, self._laid, self.w, self.h, self.isSelected(), self.error, self.hover_key(self._hover), self.typing, hops,
                repr(vals.vals), vals.shape, repr(vals.color), repr(src) if src else None,
                viewed if viewed and viewed[0] == self.nid else None, extra, thumbs)

    def socket_look(self):
        """The colour and shape of every socket the node draws (they come from what is linked in, all over the graph)."""
        out = []
        for r in self.rows:
            if r["kind"] == "out":
                out.append((self.out_colour(r["p"] or ""), self.sock_shape_of(out=r["p"] or "")))
            elif r["socket"] == GHOST_ITEM:
                out.append(self.in_colour(GHOST_ITEM) if self.pill is not None else None)
            elif r["socket"] and r["kind"] not in ("expose", "ghost", "panel", "thumb"):
                out.append((self.in_colour(r["socket"]), self.sock_shape_of(sock=r["socket"])))
        return tuple(out)

    def hover_key(self, pos):
        """What of the node the pointer at pos (item coordinates, or None) lights: the field under it, and whether it is in the
        field's tick box."""
        hit = self.field_at(pos) if pos is not None else None
        if hit is None:
            return None
        r, cell = hit
        tick = r["kind"] == "live" or (r["kind"] == "param" and r["p"] is not None and r["p"].type == "bool")
        return r["y"], cell, tick and QRectF(self.w - 10 - ROW + 4, r["y"] + 4, ROW - 8, ROW - 8).contains(pos)

    def drop_kept(self):
        self._kept = None

    def _paint_kept(self, p, lod, widget):
        """Put the node's kept picture down, drawing it first when it is not there or no longer true. False: not kept (too big
        on screen, or turned by the painter) - the caller draws the node itself."""
        t = p.worldTransform()
        if t.m12() or t.m21() or t.m13() or t.m23() or t.m11() <= 0 or abs(t.m11() - t.m22()) > 1e-9:
            return False
        dpr = p.device().devicePixelRatioF()
        k = t.m11() * dpr                                    # (device px for one of the node's)
        box = self.boundingRect()
        w, h = math.ceil(box.width() * k) + 2, math.ceil(box.height() * k) + 2
        if w * h > KEEP_MAX_PX:
            self._kept = None
            return False
        keeper = getattr(widget.parent(), "keeper", None)        # (the view's: how much may be drawn afresh in one frame, how much is kept)
        kept = self._kept
        # (first what costs next to nothing: when the editor's values are the ones the picture was checked against (the view's
        #  keeper stamps them once a frame) and nothing of the node's own changed, its values need not even be read)
        quick = None if keeper is None or self.node["type"] in SOUND_NODES or self.node["type"] == ng.LFO else \
            (keeper.stamp_no, self._laid, self.w, self.h, self.isSelected(), self.error, self.hover_key(self._hover), self.typing,
             tuple((key, h.off) for key, h in self.hops.items() if h.off) if self.hops else ())
        if kept is not None and quick is not None and kept[3] == quick:
            vals, look = None, kept[1]
        else:
            vals = self.editor.node_values(self.nid)
            look = self._look(vals)
            if kept is not None and kept[1] == look:
                kept = self._kept = (kept[0], look, kept[2], quick)
        fresh = kept is not None and kept[1] == look and abs(kept[2] - k) < 1e-9
        if not fresh and kept is not None and kept[1] == look and keeper is not None and not keeper.may_draw(k):
            # (only the zoom changed and this frame has drawn its share: the old picture stretched, its turn comes in a frame or two)
            x, y = t.map(box.topLeft()).x(), t.map(box.topLeft()).y()
            p.save()
            p.setWorldTransform(QTransform())
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(x, y, box.width() * t.m11(), box.height() * t.m11()), kept[0],
                         QRectF(1, 1, box.width() * kept[2], box.height() * kept[2]))
            p.restore()
            return True
        if not fresh:
            pix = QPixmap(w, h)
            pix.fill(Qt.transparent)
            q = QPainter(pix)
            q.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            q.setFont(p.font())
            q.translate(1, 1)
            q.scale(k, k)
            q.translate(-box.left(), -box.top())
            self._draw(q, lod, None, vals)
            q.end()
            pix.setDevicePixelRatio(dpr)
            kept = self._kept = (pix, look, k, quick)
            if keeper is not None:
                keeper.drew(self, w * h * 4)
        if keeper is not None:
            keeper.used(self)
        at = t.map(box.topLeft())                            # (on whole device px: a picture put down between two is blurred)
        p.save()
        p.setWorldTransform(QTransform())
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawPixmap(QPointF((round(at.x() * dpr) - 1) / dpr, (round(at.y() * dpr) - 1) / dpr), kept[0])
        p.restore()
        return True

    def _draw(self, p, lod, ex, vals=None):
        selected, error = shown_selected(self), shown_error(self)
        if lod < FAR:                                       # (zoomed far out: a box in the node's colour, its rows are too small to read)
            col = QColor(WRONG) if error else head_colour(self.node)
            p.fillRect(QRectF(0, 0, self.w, self.h), QColor(NODE_BODY))
            p.fillRect(QRectF(0, 0, self.w, min(self.h, HEAD * 2 if lod < FAR / 2 else HEAD)), col.darker(160) if self.node.get("mute") else col)
            if selected:
                p.setPen(QPen(QColor(SELECT), 2 / max(lod, 0.05)))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(0, 0, self.w, self.h))
            return
        text = QColor(LABEL)
        field_bg = QColor(FIELD_BG)
        p.setRenderHint(QPainter.Antialiasing)
        body = QPainterPath()
        body.addRect(QRectF(0, 0, self.w, self.h))
        p.fillPath(body, QColor(NODE_BODY))
        head = QPainterPath()
        head.addRect(QRectF(0, 0, self.w, HEAD))
        muted = bool(self.node.get("mute"))
        col = QColor(WRONG) if error else head_colour(self.node)                # (red: something is wrong with the node)
        p.fillPath(head.intersected(body), col.darker(160) if muted else col)       # (the head is filled with the node's colour)
        p.setPen(QPen(QColor(SELECT) if selected else QColor(WRONG) if error else QColor("#000000"), 2 if selected or error else 1))
        p.drawPath(body)
        f = QFont(p.font())
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white") if not muted else QColor(255, 255, 255, 110))
        p.drawText(QRectF(8, 0, self.w - 16, HEAD), Qt.AlignVCenter | Qt.AlignLeft,
                   ("" if not ng.collapsible(self.node) else "▸ " if self.collapsed() else "▾ ") + self.title + (tr("（停用）") if muted else ""))
        users = self.editor.vfx_users.get(self.node.get("vfx"), 0) if self.node["type"] == ng.GROUP else 0
        if users > 1:                                       # (how many nodes share the VFX Node: Blender's user count)
            f.setBold(False)
            p.setFont(f)
            badge = QRectF(self.w - 26, 3, 20, HEAD - 6)
            p.setPen(QPen(QColor(255, 255, 255, 160), 1))
            p.setBrush(QColor(0, 0, 0, 70))
            p.drawRoundedRect(badge, 4, 4)
            p.setPen(QColor("white"))
            p.drawText(badge, Qt.AlignCenter, str(users))
            f.setBold(True)
            p.setFont(f)
        viewed = ng.viewed(self.editor.graph)
        if viewed and viewed[0] == self.nid:                # the node a 預覽 node shows (Ctrl + Shift + click)
            p.setPen(QColor("#ffe27a"))
            outs = {s.name: s.label for s in ng.nodetypes.outputs(self.editor.graph, self.nid)} if self.node["type"] == ng.PARAMS else dict(ng.outputs(self.node))
            tag = tr("◉ 預覽") + (tr("：{name}").format(name=self.say_output(viewed[1], outs.get(viewed[1], ""))) if len(outs) > 1 else "")
            p.drawText(QRectF(8, 0, self.w - 16, HEAD), Qt.AlignVCenter | Qt.AlignRight, tag)
        f.setBold(False)
        p.setFont(f)
        vals = vals or self.editor.node_values(self.nid)
        for r in self.rows:
            y, kind = r["y"], r["kind"]
            row = QRectF(10, y, self.w - 20, ROW)
            p.setPen(text)
            if kind == "spectrum":                              # (its own widget)
                continue
            if kind == "lfowave":
                self._paint_lfo(p, QRectF(10, y + 4, self.w - 20, r["h"] - 8))
                continue
            if kind == "out":
                label = r["shown"]
                if self.node["type"] == ng.SOUND_LEVEL:           # (the number at the playhead)
                    label += tr("　{v:.2f}").format(v=self.editor.meter_number(self.nid))
                elif self.node["type"] == ng.LFO and ng.LFO_TIME not in self.linked:       # (its time linked: worked out while rendering)
                    label += tr("　{v:.2f}").format(v=self.editor.lfo_number(self.nid))
                p.drawText(row, Qt.AlignVCenter | Qt.AlignRight, label)
                self._socket(p, QPointF(self.w, y + ROW / 2), self.out_colour(r["p"] or ""), self.sock_shape_of(out=r["p"] or ""))
                continue
            if kind in ("expose", "ghost"):
                ghost = kind == "ghost"
                p.setPen(QColor(text.red(), text.green(), text.blue(), 120 if ghost else 255))
                p.drawText(row, Qt.AlignVCenter | Qt.AlignRight, r["shown"])
                at = QPointF(self.w, y + ROW / 2)
                if ghost:
                    p.setPen(QPen(QColor(DASH), 1, Qt.DashLine))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(at, SOCKET_R, SOCKET_R)
                else:
                    self._socket(p, at, type_color(r["p"]["type"]), "single")
                continue
            if kind == "panel":
                p.setPen(QColor(LABEL))
                p.drawText(row, Qt.AlignVCenter | Qt.AlignLeft, ("▾ " if r["panel"] else "▸ ") + r["shown"])
                continue
            if kind == "thumb":
                if ex and not ex.get("thumbs", True):
                    continue
                self._thumb(p, QRectF(10, y + 2, self.w - 20, r["h"] - 4), self.editor.thumb_image(self.nid, r["p"]))
                continue
            ghost = r["socket"] == GHOST_ITEM
            dim = ghost or (kind == "param" and not vals.enabled(r["p"]))
            p.setPen(QColor(text.red(), text.green(), text.blue(), 110 if dim else 255))
            linked = r["socket"] and r["socket"] in self.linked
            p.drawText(QRectF(10, y, self.w * LABEL_W - 6, ROW) if self.has_field(r) else row, Qt.AlignVCenter | Qt.AlignLeft,
                       fm_elide(p, r["shown"], self.w * LABEL_W - 8 if self.has_field(r) else self.w - 20))
            if ghost and self.pill is not None:                     # (Blender's multi-input socket: a long pill, every link at its own place)
                p.setPen(QPen(QColor(0, 0, 0, 160), 1))
                p.setBrush(QColor(self.in_colour(GHOST_ITEM)))
                p.drawRoundedRect(QRectF(-SOCKET_R, y + ROW / 2 - SOCKET_R, 2 * SOCKET_R, r["h"] - ROW + 2 * SOCKET_R), SOCKET_R, SOCKET_R)
            elif ghost:
                p.setPen(QPen(QColor(DASH), 1, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(0, y + ROW / 2), SOCKET_R, SOCKET_R)
            elif r["socket"]:
                self._socket(p, QPointF(0, y + ROW / 2), self.in_colour(r["socket"]), self.sock_shape_of(sock=r["socket"]))
            if not self.has_field(r):
                continue
            self._field(p, r, vals, field_bg, text, dim)

    def _field(self, p, r, vals, bg, text, dim):
        text = QColor(INK)                                   # (what a field shows)
        kind = r["kind"]
        if kind == "shape":
            box = self.field_rect(r)
            self._box(p, box, bg)
            p.setPen(text)
            p.drawText(box.adjusted(6, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       tr(dict(ng.SHAPES).get(vals.shape, vals.shape)))
            p.drawText(box.adjusted(0, 0, -4, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
            return
        if kind == "live":
            box = QRectF(self.w - 10 - ROW + 4, r["y"] + 4, ROW - 8, ROW - 8)
            hot = self._hover is not None and box.contains(self._hover)
            opt = QStyleOptionButton()
            opt.rect = box.toAlignedRect()
            on = bool((self.editor.sources.get(self.nid) or {}).get("static_live"))
            opt.state = QStyle.State_Enabled | (QStyle.State_On if on else QStyle.State_Off) | (QStyle.State_MouseOver if hot else QStyle.State_None)
            motion.paint_indicator(p, opt, None, False)
            return
        if kind in SOUND_FIELDS:
            box = self.field_rect(r)
            self._box(p, box, bg)
            name = self.editor.sound_name(self.nid, SOUND_FIELDS[kind])
            p.setPen(text if name else QColor(text.red(), text.green(), text.blue(), 130))
            p.drawText(box.adjusted(6, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(name or tr("選擇…"), Qt.ElideRight, int(box.width() - 20)))
            p.setPen(text)
            p.drawText(box.adjusted(0, 0, -4, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
            return
        if kind == "rackpick":
            box = self.field_rect(r)
            self._box(p, box, bg)
            name = str(self.node.get("value") or "")
            gone = bool(name) and name not in {n for n, _k in self.editor.rack_source()}
            shown = tr("{name}（已經不在）").format(name=name) if gone else name
            p.setPen(text if name and not gone else QColor(text.red(), text.green(), text.blue(), 130))
            p.drawText(box.adjusted(6, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(shown or tr("選擇…"), Qt.ElideRight, int(box.width() - 20)))
            p.setPen(text)
            p.drawText(box.adjusted(0, 0, -4, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
            return
        if kind == "canvaspick":
            box = self.field_rect(r)
            self._box(p, box, bg)
            name = self.editor.canvas_name(str(self.node.get("canvas") or ""))
            p.setPen(text)
            p.drawText(box.adjusted(6, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(name, Qt.ElideRight, int(box.width() - 20)))
            p.drawText(box.adjusted(0, 0, -4, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
            return
        if kind == "media":
            box = self.field_rect(r)
            self._box(p, box, bg)
            name = self.editor.media_name(self.node["kind"], self.editor.sources.get(self.nid) or {})
            p.setPen(text if name else QColor(text.red(), text.green(), text.blue(), 130))
            p.drawText(box.adjusted(6, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(name or tr("選擇…"), Qt.ElideRight, int(box.width() - 20)))
            p.setPen(text)
            p.drawText(box.adjusted(0, 0, -4, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
            return
        if kind == "shapecolor":
            box = self.field_rect(r)
            self._box(p, box, QColor.fromRgbF(*(list(vals.color) + [1.0] * 4)[:3]))
            return
        if kind in ("text", "font", "string", "fontvalue"):   # (the words, one line of them; the font's name)
            box = self.field_rect(r)
            self._box(p, box, bg, self.typing == (r["y"], 0))
            if kind in ("string", "text"):                           # (the corner that drags it taller)
                p.setPen(QPen(QColor(255, 255, 255, 170), 1.2))
                for k in (4, 8):
                    p.drawLine(QPointF(box.right() - k - 1, box.bottom() - 2), QPointF(box.right() - 2, box.bottom() - k - 1))
            p.setPen(text)
            if self.typing == (r["y"], 0):                          # (the edit box over it shows the words)
                return
            src = self.editor.sources.get(self.nid) or {}
            if kind in ("string", "text") and r["h"] > ROW:         # (all the lines, one under the other)
                lines = str(self.node.get("value", "") if kind == "string" else src.get("content", ng.TEXT_CONTENT)).split("\n")[:MAX_LINES]
                for i, line in enumerate(lines):
                    p.drawText(QRectF(box.left() + 6, r["y"] + 3 + i * ROW, box.width() - 12, ROW - 6), Qt.AlignVCenter | Qt.AlignLeft,
                               p.fontMetrics().elidedText(line, Qt.ElideRight, int(box.width() - 12)))
                return
            shown = (src.get("content", ng.TEXT_CONTENT) or "").replace("\n", " ⏎ ") if kind == "text" else \
                self.editor.font_name(src.get("font_path")) if kind == "font" else self.editor.font_name(self.node.get("value")) if kind == "fontvalue" else \
                str(self.node.get("value", "")).replace("\n", " ⏎ ")
            p.drawText(box.adjusted(6, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(shown, Qt.ElideRight, int(box.width() - 12)))
            return
        q = r["p"]
        v = vals.get(q.name)
        if kind == "plot":                                  # (a curve or a gradient is its own widget)
            return
        if q.type in ("float", "int"):
            box = self.field_rect(r)
            self._box(p, box, bg, self.typing == (r["y"], 0))
            p.setPen(text if not dim else QColor(text.red(), text.green(), text.blue(), 110))
            if self.typing != (r["y"], 0):
                self._number_text(p, box, self.hopped(box, r), number_text(q, v))
        elif q.type in ("vec2", "vec3"):
            n = 3 if q.type == "vec3" else 2
            for i in range(n):
                box = self.field_rect(r, i, n)
                self._box(p, box, bg, self.typing == (r["y"], i))
                p.setPen(text)
                if self.typing != (r["y"], i):
                    self._number_text(p, box, self.hopped(box, r, i), number_text(q, (list(v) + [0.0] * 3)[i]))
        elif q.type == "bool":
            box = QRectF(self.w - 10 - ROW + 4, r["y"] + 4, ROW - 8, ROW - 8)
            hot = self._hover is not None and box.contains(self._hover)
            opt = QStyleOptionButton()                       # (the app's own check box: the same painter, so it looks like the others)
            opt.rect = box.toAlignedRect()
            opt.state = QStyle.State_Enabled | (QStyle.State_On if v else QStyle.State_Off) | (QStyle.State_MouseOver if hot else QStyle.State_None)
            motion.paint_indicator(p, opt, None, False)
        elif q.type == "menu":
            box = self.field_rect(r)
            self._box(p, box, bg)
            p.setPen(text)
            pic = icons.marker_choice_icon(q, q.items[fx.menu_index(q, v)]) if q.items else None
            left = 6
            if pic is not None:                              # (箭頭端點: the chosen end mark drawn before its name)
                ih = min(16.0, box.height() - 4)
                pic.paint(p, QRectF(box.left() + 5, box.center().y() - ih / 2, ih * 2.5, ih).toRect())
                left += int(ih * 2.5) + 2
            p.drawText(box.adjusted(left, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft, self.say_choice(q, q.items[fx.menu_index(q, v)]) if q.items else "")
            p.drawText(box.adjusted(0, 0, -4, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
        elif q.type == "string":                            # (words: typed in the field - a value node's, valuenodes.py)
            box = self.field_rect(r)
            self._box(p, box, bg, self.typing == (r["y"], 0))
            p.setPen(text)
            if self.typing != (r["y"], 0):
                p.drawText(box.adjusted(6, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft,
                           p.fontMetrics().elidedText(str(v if v is not None else "").replace("\n", " ⏎ "), Qt.ElideRight, int(box.width() - 12)))
        elif q.type == "lut":                               # (a .cube file: its name, ▾ for the menu)
            box = self.field_rect(r)
            self._box(p, box, bg)
            name = os.path.basename(str(v or ""))
            p.setPen(text if name else QColor(text.red(), text.green(), text.blue(), 130))
            p.drawText(box.adjusted(6, 0, -14, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(name or tr("選擇…"), Qt.ElideRight, int(box.width() - 20)))
            p.setPen(text)
            p.drawText(box.adjusted(0, 0, -4, 0), Qt.AlignVCenter | Qt.AlignRight, "▾")
        elif q.type == "color":
            box = self.field_rect(r)
            c = (list(v) + [1.0] * 4)[:4]
            self._box(p, box, QColor.fromRgbF(max(0, min(1, c[0])), max(0, min(1, c[1])), max(0, min(1, c[2])), 1.0))

    @staticmethod
    def _thumb(p, box, img):
        p.setPen(QPen(QColor(FIELD_LINE), 1))
        p.setBrush(QColor(FIELD_BG))
        p.drawRect(box)
        if img is None:
            return
        k = min((box.width() - 2) / img.width(), (box.height() - 2) / img.height())
        w, h = img.width() * k, img.height() * k
        at = QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h)
        n = 6
        for i in range(int(w // n) + 1):                    # (the checkerboard that shows transparency)
            for j in range(int(h // n) + 1):
                p.fillRect(QRectF(at.left() + i * n, at.top() + j * n, n, n).intersected(at),
                           QColor("#9a9a9a") if (i + j) % 2 else QColor("#6a6a6a"))
        p.drawImage(at, img)

    def ramp_sampler(self, stops, x):
        """The colour at x of stops as the node's interpolation makes it; None while it is the plain linear one."""
        opts = self.ramp_options(self.editor.node_values(self.nid))
        return None if opts == (2, 0, 0) else fx.gradient_color(stops, x, *opts)

    def ramp_options(self, vals):
        """(interp, mode, hue) the node's own choices make its gradient picture go by (a Color Ramp's), as the shader's numbers."""
        d = vals.d
        if d is None or not all(any(q.name == n and q.type == "menu" for q in d.params) for n in ("interp", "mode", "hue")):
            return (2, 0, 0)
        idx = lambda n: next((max(0, q.items.index(vals.named[n])) if vals.named.get(n) in q.items else 0) for q in d.params if q.name == n)
        return (RAMP_INTERP[idx("interp")] if idx("interp") < len(RAMP_INTERP) else 2, idx("mode"), idx("hue"))

    def _box(self, p, box, colour, typing=False):
        """A field's box: flat, 1 px outline that is lighter under the mouse. typing: it is being typed in - as any field of the
        program then (motion.Frame): no outline, a grey wash over it and a white line under it (the same box: nothing moves)."""
        if typing:
            p.fillRect(box, colour)
            p.save()
            p.setCompositionMode(QPainter.CompositionMode_Lighten)
            p.setOpacity(motion.WASH)
            p.fillRect(box, motion.WASH_COLOUR)
            p.restore()
            p.fillRect(QRectF(box.left(), box.bottom() - motion.UNDER, box.width(), motion.UNDER), QColor(255, 255, 255))
            return
        hot = self._hover is not None and box.contains(self._hover)
        p.setPen(QPen(QColor(FIELD_HOT if hot else FIELD_LINE), 1))
        p.setBrush(colour)
        p.drawRect(box.adjusted(0.5, 0.5, -0.5, -0.5))

    def out_shape(self, out=""):
        """"single" (a circle: one value) or "field" (a diamond: a value for every pixel): by what is linked into the node, as
        Blender works it out (a 數學 of numbers gives a number, of a picture a picture) - the view's reader (colour_links)."""
        reader = getattr(self.editor.view, "reader", None)
        if reader is not None and self.nid in reader.nodes:
            return "single" if reader.single(self.nid, out or "") else "field"
        return ng.output_shape(self.editor.graph, self.nid, out)

    def set_error(self, message):
        """What is wrong with the node (None: nothing): its head goes red and says why when the pointer is over it."""
        if message != self.error:
            self.error = message
            self.setToolTip(message or "")
            self.update()

    def in_shape(self, sock):
        """"single", "field" or "either" (a diamond with a dot: one value or a picture) - ng.input_shape."""
        return ng.input_shape(self.editor.graph, self.nid, sock)

    @staticmethod
    def _socket(p, at, colour, shape="single"):
        """Blender's socket shapes: a circle holds one value, a diamond a value for every pixel (a field), a diamond with a
        dot either."""
        p.setPen(QPen(QColor(0, 0, 0, 160), 1))
        p.setBrush(QColor(colour))
        if shape == "single":
            p.drawEllipse(at, SOCKET_R, SOCKET_R)
            return
        if shape == "list":                                         # (a 列表: a square)
            p.drawRect(QRectF(at.x() - SOCKET_R, at.y() - SOCKET_R, 2 * SOCKET_R, 2 * SOCKET_R))
            return
        r = SOCKET_R * 1.3
        p.drawPolygon(QPolygonF([at + QPointF(0, -r), at + QPointF(r, 0), at + QPointF(0, r), at + QPointF(-r, 0)]))
        if shape == "either":
            p.setBrush(QColor(0, 0, 0, 200))
            p.drawEllipse(at, SOCKET_R * 0.32, SOCKET_R * 0.32)

    # -- mouse: a field takes the press (the rest of the node moves it) ------------------------------------
    def edge_at(self, pos):
        return self.has_edge() and pos.x() >= self.w - EDGE * touch.scale()

    def has_edge(self):
        return bool(self.flags() & QGraphicsItem.ItemIsMovable)

    def fold_at(self, pos):
        """Whether pos is on the triangle at the start of the head, which folds and unfolds the node."""
        return ng.collapsible(self.node) and 0 <= pos.y() < HEAD and 0 <= pos.x() < HEAD * touch.scale()

    def hoverMoveEvent(self, e):
        self.setCursor(Qt.SizeHorCursor if self.edge_at(e.pos()) else Qt.SizeVerCursor if self.grip_row(e.pos())
                       else Qt.PointingHandCursor if self.fold_at(e.pos()) else Qt.ArrowCursor)
        was, self._hover = self.hover_key(self._hover), e.pos()
        if self.hover_key(e.pos()) != was:                   # (repaint only when what the mouse lights changed)
            self.update()
        super().hoverMoveEvent(e)

    def hoverLeaveEvent(self, e):
        had, self._hover = self._hover, None
        if had is not None and self.field_at(had) is not None:
            self.update()
        super().hoverLeaveEvent(e)

    def mousePressEvent(self, e):
        self.folding = e.button() == Qt.LeftButton and self.fold_at(e.pos())       # (let go on it without a drag: mouseReleaseEvent)
        row = self.grip_row(e.pos()) if e.button() == Qt.LeftButton else None
        if row is not None:                                # (the corner of a words box: drag it taller or shorter, a line at a time)
            if not self.isSelected():
                self.scene().clearSelection()
                self.setSelected(True)
            self.grip = {"y0": e.scenePos().y(), "lines": self.lines(), "now": self.lines()}
            e.accept()
            return
        if e.button() == Qt.LeftButton and self.edge_at(e.pos()):
            if not self.isSelected():
                self.scene().clearSelection()
                self.setSelected(True)
            self.sizing = (e.scenePos().x(), self.w)
            e.accept()
            return
        hit = self.field_at(e.pos()) if e.button() == Qt.LeftButton else None
        if hit is None:
            super().mousePressEvent(e)
            return
        if not self.isSelected():
            self.scene().clearSelection()
            self.setSelected(True)
        r, cell = hit
        self.drag = {"row": r, "cell": cell, "x0": e.pos().x(), "y0": e.pos().y(), "axis": None, "moved": False,
                     "v0": self.editor.field_number(self.nid, r, cell), "wrap": None}
        views = self.scene().views()
        if views:                                          # (endless, wrapdrag.py: the pointer jumps across the window's edge and the drag goes on)
            vp = views[0].viewport()
            wrap = WrapDrag(vp)
            wrap.start()
            self.drag["wrap"] = wrap
            self.drag["at"] = QPointF(vp.mapFromGlobal(e.screenPos()))
            self.drag["k"] = views[0].transform().m11() or 1.0
        e.accept()

    def mouseMoveEvent(self, e):
        if self.grip:
            n = max(1, min(MAX_LINES, round(self.grip["lines"] + (e.scenePos().y() - self.grip["y0"]) / ROW)))
            if n != self.lines():
                self.grip["now"] = n
                self.relayout()
            return
        if self.sizing:
            at, w0 = self.sizing
            self.prepareGeometryChange()
            w = w0 + e.scenePos().x() - at
            for view in self.scene().views():            # (the right edge lands on the grid, as a dragged node does)
                if view.snapping(e.modifiers()):
                    w = round((self.pos().x() + w) / GRID) * GRID - self.pos().x()
            self.w = max(MIN_WIDTH, round(w))
            for proxy, row, grow in self.proxies:          # (the curve / ramp editors follow while the edge is dragged, not after)
                if shiboken6.isValid(proxy):
                    proxy.setGeometry(self.field_rect(row).adjusted(-grow, 0, grow, 0))
            self.update()
            for view in self.scene().views():
                view.reroute(self.nid)
            return
        d = self.drag
        if d is None:
            super().mouseMoveEvent(e)
            return
        r = d["row"]
        q = r["p"] if r["kind"] == "param" else None
        if q is None or q.type not in ("float", "int", "vec2", "vec3") or d["v0"] is None:
            return
        wrap = d["wrap"]
        if wrap is not None:                               # (where the drag is counting every jump, as scene px)
            now = wrap.pos(_ScreenMove(e))
            dx, dy = (now.x() - d["at"].x()) / d["k"], (d["at"].y() - now.y()) / d["k"]
        else:
            dx, dy = e.pos().x() - d["x0"], d["y0"] - e.pos().y()
        if d["axis"] is None:                              # (the way it first moves: up / down as the number boxes of the panels, or sideways)
            if max(abs(dx), abs(dy)) < 3:
                return
            d["axis"] = "y" if abs(dy) >= abs(dx) else "x"
            if wrap is not None:
                wrap.axes = d["axis"]
        d["moved"] = True
        from .effects_panel import step_for
        k = 0.1 if e.modifiers() & Qt.ShiftModifier else 10 if e.modifiers() & Qt.ControlModifier else 1
        px = habits.state["drag_px"]                       # (設定 ▸ 使用習慣: px a step, 2 by default)
        if d["axis"] == "y":                               # a step per px px, up is more
            value = d["v0"] + round(dy / px) * step_for(q) * k
        else:
            value = d["v0"] + dx * step_for(q) / px * k
        before = self.editor.field_number(self.nid, r, d["cell"])
        self.editor.set_number(self.nid, r, d["cell"], value, final=False)
        after = self.editor.field_number(self.nid, r, d["cell"])
        if before is not None and after is not None and after != before:
            self.hop(r, d["cell"]).kick(1 if after > before else -1)

    def _number_text(self, p, box, at, text):
        """text centred in at, which may be box lifted or lowered by a hop: it does not show outside box."""
        p.save()
        p.setClipRect(box)
        p.drawText(at, Qt.AlignCenter, text)
        p.restore()

    def hop(self, r, cell):
        key = (r["y"], cell)
        if key not in self.hops:
            self.hops[key] = motion.Hop(apply=lambda off: shiboken6.isValid(self) and self.update())       # (a node that was rebuilt away while its number was still hopping)
        return self.hops[key]

    def hopped(self, box, r, cell=0):
        """box moved by the hop of the number in it (up is positive)."""
        h = self.hops.get((r["y"], cell))
        return box.translated(0, -h.off) if h is not None and h.off else box

    def mouseReleaseEvent(self, e):
        grip, self.grip = self.grip, None
        if grip:
            if grip["now"] != grip["lines"]:
                self.editor.linesEdited.emit(self.editor.eid, self.nid, grip["now"])
            return
        size, self.sizing = self.sizing, None
        if size:
            if self.w != size[1]:
                self.editor.widthEdited.emit(self.editor.eid, self.nid, self.w)
            return
        d, self.drag = self.drag, None
        if d is None:
            folding, self.folding = self.folding, False
            moved = e.screenPos() - e.buttonDownScreenPos(Qt.LeftButton)
            super().mouseReleaseEvent(e)
            if folding and moved.manhattanLength() < QApplication.startDragDistance():
                QTimer.singleShot(0, lambda ed=self.editor, nid=self.nid: ed.fold_node(nid))     # (this item is made anew: not in its own event)
            return
        if d["wrap"] is not None:
            d["wrap"].stop(d["at"])                        # (the pointer back on the field, as in Blender)
        if d["moved"]:
            self.editor.commit_scrub()
            return
        self.editor.field_clicked(self, d["row"], d["cell"], e.screenPos())

    def title_rect(self):
        return QRectF(4, 0, self.w - 8, HEAD)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.fold_at(e.pos()):       # (two quick clicks on the triangle: folded and unfolded)
            self.folding = True
            e.accept()
            return
        if e.button() == Qt.LeftButton and e.pos().y() < HEAD and self.node["type"] not in ("groupin", "groupout"):
            self.editor.rename_node(self.nid)                # the head: a new name (a group too); anywhere else: as before
            return
        if self.node["type"] == ng.GROUP:                    # (look inside)
            self.editor.enter(self.nid)
            return
        if self.node["type"] == ng.LFO and self.field_at(e.pos()) is None:
            self.editor.edit_lfo(self.nid)
            return
        if self.field_at(e.pos()) is None:
            super().mouseDoubleClickEvent(e)


class RerouteItem(QGraphicsItem):
    """A bend in a link: a small knob taking a picture in and passing it on."""
    W, H = 30.0, 24.0

    def __init__(self, nid, node, editor):
        super().__init__()
        self.nid, self.node, self.editor = nid, node, editor
        self.has_out, self.rows, self.linked, self.drag = True, [], set(), None
        self.title = ""
        self.colour = SOCKET_COLORS["image"]               # (of what feeds it: set by the view as it draws the links)
        self.sock_shape = "field"                          # (and its shape; not "shape": that is QGraphicsItem.shape(), which Qt calls)
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setPos(node.get("x", 0.0), node.get("y", 0.0))
        self.setZValue(1)

    def boundingRect(self):
        return QRectF(-SOCKET_R - 1, -1, self.W + SOCKET_R * 2 + 2, self.H + 2)

    def itemChange(self, change, value):
        if change == POS_CHANGED and self.scene() is not None:
            for view in self.scene().views():
                view.reroute(self.nid)
        elif change == POS_CHANGE and MOVE_SHIFT is not None and self.isSelected():
            value = value + MOVE_SHIFT
        return super().itemChange(change, value)

    def row_of(self, socket):
        return {} if socket == "src" else None

    def out_colour(self, out=""):
        return self.colour

    def in_colour(self, sock="src"):
        return self.colour

    def out_shape(self, out=""):
        return self.sock_shape

    def in_shape(self, sock="src"):
        return self.sock_shape

    def input_pos(self, socket="src"):
        return self.mapToScene(QPointF(0, self.H / 2))

    def output_pos(self, out=""):
        return self.mapToScene(QPointF(self.W, self.H / 2))

    def outputs(self):
        return [("", self.output_pos())]

    def sockets(self):
        return [("src", self.input_pos())]

    def paint(self, p, option, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        body = QPainterPath()
        body.addRoundedRect(QRectF(0, 0, self.W, self.H), self.H / 2, self.H / 2)
        p.fillPath(body, QColor(NODE_HEAD))
        selected = shown_selected(self)
        p.setPen(QPen(QColor(SELECT) if selected else QColor("#000000"), 2 if selected else 1))
        p.drawPath(body)
        NodeItem._socket(p, QPointF(0, self.H / 2), self.colour, self.sock_shape)
        NodeItem._socket(p, QPointF(self.W, self.H / 2), self.colour, self.sock_shape)


class FrameItem(QGraphicsItem):
    """A frame (框架 / 註解): a coloured box behind the nodes with a label and a note; dragging it takes the nodes
    inside along, the corner grip sizes it, double click edits it."""
    GRIP, BAR = 16.0, 24.0

    def __init__(self, nid, node, editor):
        super().__init__()
        self.nid, self.node, self.editor = nid, node, editor
        self.has_out, self.rows, self.linked, self.drag = False, [], set(), None
        self.w, self.h = float(node.get("w", 320.0)), float(node.get("h", 200.0))
        self.title = node.get("label", "")
        self.carry = None                                   # while dragged: the items inside it and where it was
        self.size = None                                    # while sized: (scene point, w, h) at the press
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setPos(node.get("x", 0.0), node.get("y", 0.0))
        self.setZValue(-1)

    def boundingRect(self):
        return QRectF(-1, -1, self.w + 2, self.h + 2)

    def row_of(self, socket):
        return None

    def outputs(self):
        return []

    def sockets(self):
        return []

    def grip_at(self, pos):
        return pos.x() > self.w - self.GRIP and pos.y() > self.h - self.GRIP

    def inside(self):
        """The other items whose middle is in the box."""
        me = self.sceneBoundingRect()
        return [it for it in self.scene().items() if it is not self and isinstance(it, (NodeItem, RerouteItem))
                and me.contains(it.sceneBoundingRect().center())]

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.grip_at(e.pos()):
            self.size = (e.scenePos(), self.w, self.h)
            e.accept()
            return
        if e.button() == Qt.LeftButton:
            self.carry = (self.pos(), [it for it in self.inside() if not it.isSelected()])
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.size:
            at, w0, h0 = self.size
            d = e.scenePos() - at
            w, h = w0 + d.x(), h0 + d.y()
            for view in self.scene().views():            # (the far corner lands on the grid)
                if view.snapping(e.modifiers()):
                    w = round((self.pos().x() + w) / GRID) * GRID - self.pos().x()
                    h = round((self.pos().y() + h) / GRID) * GRID - self.pos().y()
            self.prepareGeometryChange()
            self.w, self.h = max(60.0, w), max(40.0, h)
            self.update()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        size, self.size = self.size, None
        if size:
            self.editor.frameEdited.emit(self.editor.eid, self.nid, {"w": self.w, "h": self.h})
            return
        super().mouseReleaseEvent(e)
        self.carry = None

    def title_rect(self):
        return QRectF(4, 0, self.w - 8, self.BAR)

    def mouseDoubleClickEvent(self, e):
        if e.pos().y() < self.BAR:
            self.editor.rename_node(self.nid)
        else:
            self.editor.frame_menu(self, e.screenPos())

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged and self.scene() is not None:
            if self.carry:
                at, items = self.carry
                d = self.pos() - at
                self.carry = (self.pos(), items)
                for it in items:
                    it.setPos(it.pos() + d)
            for view in self.scene().views():
                view.reroute(self.nid)
        return super().itemChange(change, value)

    def paint(self, p, option, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(ng.FRAME_COLORS.get(self.node.get("color"), ng.FRAME_COLORS["gray"]))
        box = QRectF(0, 0, self.w, self.h)
        fill = QColor(col)
        fill.setAlpha(70)
        p.setBrush(fill)
        selected = shown_selected(self)
        p.setPen(QPen(QColor(SELECT) if selected else col.lighter(130), 2 if selected else 1))
        p.drawRect(box)
        p.setPen(QColor("white"))
        f = QFont(p.font())
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(8, 0, self.w - 16, self.BAR), Qt.AlignVCenter | Qt.AlignLeft, self.title)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 200))
        p.drawText(QRectF(8, self.BAR, self.w - 16, self.h - self.BAR - 8), Qt.AlignTop | Qt.AlignLeft | Qt.TextWordWrap,
                   self.node.get("text", ""))
        tri = QPainterPath()
        tri.moveTo(self.w - 2, self.h - self.GRIP + 4)
        tri.lineTo(self.w - 2, self.h - 2)
        tri.lineTo(self.w - self.GRIP + 4, self.h - 2)
        p.fillPath(tri, col.lighter(160))


def exporting(item):
    """The options of the 匯出節點圖 being drawn (node_export.py), None while drawn on screen."""
    return getattr(item.editor, "exporting", None)


def shown_selected(item):
    """Whether the item is drawn with the selection's outline (an export draws it only when asked to)."""
    ex = exporting(item)
    return item.isSelected() and (not ex or ex.get("selection", False))


def shown_error(item):
    ex = exporting(item)
    return item.error if not ex or ex.get("errors", True) else None


def fm_elide(p, text, width):
    return p.fontMetrics().elidedText(text, Qt.ElideRight, int(width))


def draw_border(p, path, width):
    """The edge of a link: the path drawn wider and dark under the link (always unbroken: a dashed link shows dashes on it)."""
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(0, 0, 0, 210), width + 2 * LINK_BORDER, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


class Link(QGraphicsPathItem):
    """A link, in the colours of the sockets it joins (Blender's coloured links): from the output's colour to the input's,
    a gradient when they differ."""

    def __init__(self, width=LINK_W):
        super().__init__()
        self.setZValue(0)
        self.width, self.cols, self.lit, self.dash = width, None, False, False
        self.ends = (QPointF(), QPointF())
        self.problem = None                                 # why the link is wrong (nodegraph.validate): a red outline, the reason at its middle
        self.normal()

    def wrong(self, message):
        """What is wrong with the link (None: nothing)."""
        if message != self.problem:
            self.prepareGeometryChange()
            self.problem = message
            self.setToolTip(message or "")
            self.update()

    def _label_rect(self):
        """Where the reason is written: round the middle of the link."""
        f = QFont()
        f.setPixelSize(WRONG_FONT_PX)
        m = QFontMetricsF(f)
        w, h = m.horizontalAdvance(self.problem) + 12, m.height() + 4
        c = self.path().pointAtPercent(0.5) if not self.path().isEmpty() else QPointF()
        return QRectF(c.x() - w / 2, c.y() - h / 2, w, h), f

    def style(self, a, b):
        """The colours (hex) at its output end and at its input end."""
        if (a, b) == self.cols and not self.lit:
            return
        self.cols = (a, b)
        self.normal()

    def dashed(self, on):
        """Whether it is drawn dashed (a picture going into a socket that holds one value)."""
        if on != self.dash:
            self.dash = on
            if not self.lit:
                self.normal()

    def normal(self):
        """Its own look (not lit as the link a node is over)."""
        self.lit = False
        style = Qt.DashLine if self.dash else Qt.SolidLine
        if self.cols is None:
            pen = QPen(QColor(LINK_COLOR), self.width)
        else:
            a, b = self.ends
            g = QLinearGradient(a, b)
            g.setColorAt(0, QColor(self.cols[0]))
            g.setColorAt(1, QColor(self.cols[1]))
            pen = QPen(QBrush(g), self.width)
        pen.setStyle(style)
        self.setPen(pen)

    def light(self, width, faint=False):
        """Lit as the link a dragged node would go into (faint: half see-through - Alt is held, it will not)."""
        self.lit = True
        col = QColor("#ffffff")
        if faint:
            col.setAlphaF(0.35)
        self.setPen(QPen(col, width))

    def boundingRect(self):
        r = super().boundingRect().adjusted(-LINK_BORDER - 1, -LINK_BORDER - 1, LINK_BORDER + 1, LINK_BORDER + 1)
        return r.united(self._label_rect()[0].adjusted(-1, -1, 1, 1)) if self.problem else r

    def paint(self, p, option, widget=None):
        if self.problem:                                    # (Blender's invalid link: a red outline)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(WRONG), self.pen().widthF() + 2 * LINK_BORDER + 2, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawPath(self.path())
        else:
            draw_border(p, self.path(), self.pen().widthF())
        super().paint(p, option, widget)

    def paint_reason(self, p):
        """Why the link is wrong, written at its middle (the view draws it over the nodes: drawForeground)."""
        box, f = self._label_rect()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(WRONG), 1))
        p.setBrush(QColor(20, 20, 20, 235))
        p.drawRoundedRect(box, 4, 4)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(box, Qt.AlignCenter, self.problem)

    def route(self, a, b):
        path = QPainterPath(a)
        dx = max(40.0, abs(b.x() - a.x()) * 0.5)
        path.cubicTo(a + QPointF(dx, 0), b - QPointF(dx, 0), b)
        self.setPath(path)
        self.ends = (a, b)
        if self.cols is not None and not self.lit:
            self.normal()
