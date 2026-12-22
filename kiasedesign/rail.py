"""The far-left icon rail (圖層 Alt+1, 元件 Alt+2, 樣式／變數 Alt+3) and the side panel it opens beside it: one panel at a
time, a click on the icon in use closes it; closed when the window opens. The panel's width is dragged by its right edge.

The 圖層 page is KiaseCut's LayerPanel (ui/layers.py) with a page dropdown and a search field above it. What Lunacy's list has
and LayerPanel has not - a filter, the operation icon of a boolean group's children - is put on its rows after it has
filled them, and its own buttons (文字 / 形狀 / 上移 ..., 轉為元件, 參數) are hidden by looking for them (WALLS.md #12).
Rows dragged in it go where the line it draws shows (LayerList.nested, set by the window, as Lunacy's list has it: the
upper / lower half of a row, the middle of a group's or an artboard's row, further left for an outer level)."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from kiasecut import edit, project, theme
from kiasecut.i18n import N_, tr
from kiasecut.ui import pentool
from kiasecut.ui.flowlayout import FlowLayout
from kiasecut.ui.layers import NAME, PARENT, ROLE, LayerPanel

from .cards import Card, Grip, drawn_icon, glyph_icon
from .comppanel import ComponentsPage

PAGES = (("layers", N_("圖層"), "☰", "Alt+1"), ("components", N_("元件"), "❖", "Alt+2"), ("styles", N_("樣式／變數"), "◐", "Alt+3"))
OP_GLYPHS = {"union": "∪", "subtract": "−", "intersect": "∩", "xor": "⊻"}


class IconRail(Card):
    toggled = Signal(str)                       # a page's icon clicked

    def __init__(self, parent=None):
        super().__init__("rail", parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 8, 4, 8)
        lay.setSpacing(4)
        self.buttons = {}
        for key, name, g, keys in PAGES:
            b = QToolButton()
            b.setObjectName("tool")
            b.setAutoRaise(True)
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIcon(glyph_icon(g))
            b.setIconSize(QSize(20, 20))
            b.setText(tr(name).split("／")[0])
            b.setToolTip(f"{tr(name)}  {keys}")
            b.setFixedWidth(56)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=key: self.toggled.emit(k))
            lay.addWidget(b)
            self.buttons[key] = b

    def sizeHint(self):
        """As tall as its icons (it ends right after the last one)."""
        lay = self.layout()
        h = lay.contentsMargins().top() + lay.contentsMargins().bottom()
        h += sum(b.sizeHint().height() for b in self.buttons.values()) + lay.spacing() * (len(self.buttons) - 1)
        return QSize(64, h)

    def sync(self, page):
        for k, b in self.buttons.items():
            b.setChecked(k == page)


class LayersPage(QWidget):
    pageChosen = Signal(str)                    # compound id of a page
    pageAdded = Signal()
    pageDuplicated = Signal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        row = QHBoxLayout()
        self.pages = QComboBox()
        self.pages.activated.connect(lambda i: self.pageChosen.emit(self.pages.itemData(i)))
        row.addWidget(self.pages, 1)
        add = QToolButton()
        add.setText("+")
        add.setToolTip(tr("新增頁面"))
        add.clicked.connect(self.pageAdded)
        self.add_page = add
        row.addWidget(add)
        dup = QToolButton()
        dup.setIcon(drawn_icon("copy"))
        dup.setToolTip(tr("複製頁面"))
        dup.clicked.connect(self.pageDuplicated)
        self.dup_page = dup
        row.addWidget(dup)
        lay.addLayout(row)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜尋圖層"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.apply_filter())
        lay.addWidget(self.search)
        self.panel = LayerPanel()
        self.panel.rowsMade.connect(lambda: (self._fix_rows(), self._op_icons()))     # (rows made as they come in sight)
        self._strip(self.panel)
        lay.addWidget(self.panel, 1)
        self.level = None

    @staticmethod
    def _strip(lp):
        """LayerPanel's own title, buttons, 轉為元件 and parameter list away: Lunacy's list is only the list."""
        for w in lp.findChildren(QWidget):
            if isinstance(w.layout(), FlowLayout):
                w.hide()
        for lab in lp.findChildren(QLabel, "title"):
            lab.hide()
        lp.to_component.hide()
        lp.to_component.setVisible = lambda _on: None       # (KiaseDesign makes components its own way: never shown again)
        lp.params_box.hide()
        lp.menu_keys = {"rename": "design.rename", "up": "design.up", "down": "design.down", "group": "design.group",
                        "copy": "design.duplicate", "delete": "design.delete", "hidden": "design.hide", "locked": "design.lock",
                        "flatten": "design.flatten", **{"bool:" + op: "design.bool." + op for _name, op in pentool.OPS}}
        lp.inner_flags = True
        lp.list.deselect = None                              # (KiaseCut's 取消選取 key is 再製 here: the window's)

    def set_pages(self, pages, current):
        self.pages.blockSignals(True)
        self.pages.clear()
        for kid, name in pages:
            self.pages.addItem(name, kid)
        self.pages.setCurrentIndex(max(0, self.pages.findData(current)))
        self.pages.blockSignals(False)

    def set_layers(self, level, selected, primary):
        self.level = level
        if self.search.text().strip():                     # (a search looks inside every group)
            self.panel.opened |= {c["id"] for c in project.walk_clips(level["tracks"]) if project.is_group(c)}
        self.panel.set_layers(level, selected, primary)
        self.panel.params_box.setVisible(bool(level.get("component")))     # (a component being edited: its 參數)
        self._fix_rows()
        self._op_icons()
        self.apply_filter()

    def _fix_rows(self):
        """LayerRow as Lunacy has it: the eye and the lock as icons (LayerRow writes ● / ○ / 🔒 / ·), one disclosure arrow on a
        group (LayerRow has its ▸ / ▾ button and also the group's type glyph ▾), long names cut with "…" (WALLS.md #12)."""
        from PySide6.QtWidgets import QSizePolicy
        lst = self.panel.list
        for i in range(lst.count()):
            it = lst.item(i)
            row = lst.itemWidget(it)
            if row is None or getattr(row, "fixed", False):
                continue
            row.fixed = True
            hidden = row.eye.text() == "○"
            locked = row.lock.text() != "·"
            row.eye.setText("")
            row.eye.setIcon(drawn_icon("eye_off" if hidden else "eye"))
            row.lock.setText("")
            # (not locked: faint - drawn so; a QGraphicsOpacityEffect on every row's button made each repaint of the list slow)
            row.lock.setIcon(drawn_icon("lock") if locked else drawn_icon("unlock", ink="#59" + theme.hex("text")[1:]))
            row.lock.setProperty("faint", not locked)
            for lab in row.findChildren(QLabel):
                if row.arrow is not None and lab.text() in ("▾", "▸"):
                    c = edit.find(self.level, it.data(ROLE))[1]
                    lab.setText(OP_GLYPHS.get((c.get("matte") or {}).get("boolean"), "▢"))       # (a group: its kind, not a second arrow)
            row.full_name = row.name.text()
            lay = row.layout()
            last = lay.itemAt(lay.count() - 1)
            if last is not None and last.spacerItem() is not None:
                lay.removeItem(last)                         # (LayerRow's trailing stretch: the name takes the room instead)
            lay.setStretchFactor(row.name, 1)
            row.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            row.name.setMinimumWidth(20)
            row.name.installEventFilter(self)

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.Resize and isinstance(obj, QLabel) and obj.parent() is not None:
            full = getattr(obj.parent(), "full_name", None)
            if full is not None:
                el = obj.fontMetrics().elidedText(full, Qt.ElideRight, max(10, obj.width()))
                if el != obj.text():
                    obj.setText(el)
                    obj.setToolTip(full if el != full else "")
        return False

    def content_height(self, limit=None):
        """How tall the page wants to be: its fields and every layer row. limit: no need to know past this many px (the
        card is never taller than the window: the rows are not asked one by one beyond it - 500 of them at every edit)."""
        lst = self.panel.list
        rows, gap = 0, 2 * lst.spacing()
        for i in range(lst.count()):
            if not lst.item(i).isHidden():
                rows += lst.sizeHintForRow(i) + gap
                if limit is not None and rows > limit:
                    break
        return self.pages.sizeHint().height() + self.search.sizeHint().height() + rows + 40

    def _op_icons(self):
        """A boolean group's children: its operation's icon before their name (LayerRow has no place for one)."""
        lst = self.panel.list
        ops = {}                                            # (each group looked up once: 5000 rows took 100 ms)
        for i in range(lst.count()):
            it = lst.item(i)
            parent = it.data(PARENT)
            if not parent:
                continue
            row = lst.itemWidget(it)
            if row is None or getattr(row, "op_icon", None):
                continue
            if parent not in ops:
                ops[parent] = (edit.find(self.level, parent)[1].get("matte") or {}).get("boolean")
            op = ops[parent]
            if op:
                lab = QLabel(OP_GLYPHS.get(op, "?"))
                lab.setToolTip(tr("路徑運算的運算元"))
                lab.setFixedWidth(12)
                row.layout().insertWidget(row.layout().indexOf(row.name), lab)
                row.op_icon = lab
                row.full_name = row.full_name if getattr(row, "full_name", None) else row.name.text()

    def apply_filter(self):
        """Rows whose name has the words typed (and the groups they are in); the others hidden."""
        words = self.search.text().strip().lower()
        lst = self.panel.list
        keep = set()
        if words and self.level is not None:
            for i in range(lst.count()):
                it = lst.item(i)
                row = lst.itemWidget(it)
                name = getattr(row, "full_name", row.name.text()) if row is not None else it.data(NAME) or ""
                if words in name.lower():
                    keep.add(it.data(ROLE))
                    p = it.data(PARENT)
                    while p:
                        keep.add(p)
                        p = edit.layer_parent(self.level, p)
        for i in range(lst.count()):
            it = lst.item(i)
            it.setHidden(bool(words) and it.data(ROLE) not in keep)


class Placeholder(QWidget):
    def __init__(self, text):
        super().__init__()
        lay = QVBoxLayout(self)
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setObjectName("viewer")
        lay.addWidget(lab)
        lay.addStretch(1)


class SidePanel(Card):
    """The panel the rail opens: its pages in a stack, a title, the grip on its right edge."""
    widthDragged = Signal(int)
    heightDragged = Signal(int)

    def __init__(self, parent=None):
        super().__init__("side", parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 12, 10)
        self.title = QLabel()
        self.title.setObjectName("title")
        lay.addWidget(self.title)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.layers = LayersPage()
        self.pages = {"layers": self.layers,
                      "components": ComponentsPage(),
                      "styles": Placeholder(tr("樣式／變數：KiaseCut 的模型裡沒有共用樣式；全局參數架最接近變數。"))}
        for w in self.pages.values():
            self.stack.addWidget(w)
        self.grip = Grip(self)
        self.grip.moved.connect(self.widthDragged)
        self.vgrip = Grip(self, vertical=True)
        self.vgrip.moved.connect(self.heightDragged)

    def show_page(self, key):
        self.stack.setCurrentWidget(self.pages[key])
        self.title.setText(tr(dict((k, n) for k, n, *_ in PAGES)[key]))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.grip.setGeometry(self.width() - 6, 10, 6, self.height() - 20)
        self.vgrip.setGeometry(10, self.height() - 6, self.width() - 20, 6)

    def content_height(self, limit=None):
        page = self.stack.currentWidget()
        inner = (page.content_height(limit) if isinstance(page, LayersPage) else page.content_height()) \
            if hasattr(page, "content_height") else page.sizeHint().height()
        return self.title.sizeHint().height() + inner + 30
