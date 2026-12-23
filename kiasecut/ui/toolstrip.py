"""工具 (the tool bar of the 製圖 layout): a narrow column of tool buttons beside the picture, as the retouching programs have - 選取,
鋼筆, 文字, 形狀, 編輯遮罩, and the preview's 外框 / 畫布外 switches. The buttons are the window's own tools (the pen is the pen button of
the preview, shown in both places and kept alike), so a key or a click anywhere does the same."""
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QBoxLayout, QFrame, QMenu, QPushButton, QWidget

from .. import assets
from ..i18n import tr
from . import icons


class ShapeButton(QPushButton):
    """The shape tool's button: just the chosen shape's icon, which has a small corner that says there is more (a press dragged down, or the
    right button, opens the choice of shapes)."""
    menuRequested = Signal()
    DRAG_PX = 8

    def mousePressEvent(self, e):
        self._press = e.position() if e.button() == Qt.LeftButton else None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is not None and e.position().y() - self._press.y() > self.DRAG_PX:
            self._press = None
            self.setDown(False)
            self.menuRequested.emit()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = None
        super().mouseReleaseEvent(e)


class ToolStrip(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("toolstrip")
        lay = self.lay = QBoxLayout(QBoxLayout.TopToBottom, self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self.buttons = {}

        def add(key, icon, tip, fn, checkable=False):
            b = QPushButton()
            b.setObjectName("tool")
            b.setIcon(icons.icon(icon))
            b.setIconSize(QSize(20, 20))
            b.setFixedSize(36, 36)
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(fn)
            lay.addWidget(b)
            self.buttons[key] = b
            return b

        add("select", "select", tr("選取（V）：在預覽上選取、移動、縮放、旋轉片段；結束鋼筆和遮罩編輯"), self.select, True)
        add("pen", "pen", win.pen_btn.toolTip(), self.pen, True)
        add("pencil", "pencil", win.pencil_btn.toolTip(), self.pencil, True)
        add("text", "text", tr("文字：在最上面加一個文字圖層"), win.do_text)
        for key, icon, tip, name in getattr(win, "MORE_TOOLS", ()):           # (another program's window: KiaseLive's)
            add(key, icon, tr(tip), getattr(win, name))
        self.shape_key = str(win.settings().value("shape_tool", "rect"))
        if assets.get("shape." + self.shape_key) is None:
            self.shape_key = "rect"
        shape = ShapeButton()
        shape.setObjectName("tool")
        shape.setIconSize(QSize(20, 20))
        shape.setFixedSize(36, 36)
        shape.setCheckable(True)
        shape.setFocusPolicy(Qt.NoFocus)
        shape.clicked.connect(self.shape)
        shape.setContextMenuPolicy(Qt.CustomContextMenu)
        shape.customContextMenuRequested.connect(self.shape_menu)
        shape.menuRequested.connect(lambda: QTimer.singleShot(0, lambda: self.shape_menu(shape.rect().bottomLeft())))
        lay.addWidget(shape)
        self.buttons["shape"] = shape
        self.show_shape()
        add("mask", "mask", tr("編輯遮罩（Shift+M）：在預覽上改選取片段的遮罩"), win.toggle_mask_edit)
        self.rule = QFrame()
        lay.addWidget(self.rule)
        self.set_lying(False)
        add("guides", "guides", win.guides_btn.toolTip(), self.guides, True)
        add("outside", "outside", win.overflow_btn.toolTip(), self.outside, True)
        lay.addStretch(1)
        win.preview.shapeToolToggled.connect(self.sync)
        win.pen_btn.toggled.connect(self.sync)
        win.pencil_btn.toggled.connect(self.sync)
        win.guides_btn.toggled.connect(self.sync)
        win.overflow_btn.toggled.connect(self.sync)
        self.sync()

    def set_lying(self, lying):
        """Lie along the picture's top or bottom (docks.GroupWidget.fit_bar says so), or stand beside it: the buttons in a row or a column."""
        self.lying = lying
        self.lay.setDirection(QBoxLayout.LeftToRight if lying else QBoxLayout.TopToBottom)
        self.rule.setFrameShape(QFrame.VLine if lying else QFrame.HLine)

    def sync(self, *_):
        """The buttons that mirror the window's own show what it shows."""
        w = self.win
        for key, b in (("pen", w.pen_btn), ("pencil", w.pencil_btn), ("guides", w.guides_btn), ("outside", w.overflow_btn)):
            self.buttons[key].setChecked(b.isChecked())
        shaping = w.preview.shape_tool is not None
        self.buttons["shape"].setChecked(shaping)
        self.buttons["select"].setChecked(not w.pen_btn.isChecked() and not w.pencil_btn.isChecked() and not shaping)

    def show_shape(self):
        """The shape tool's button shows the chosen shape."""
        a = assets.get("shape." + self.shape_key)
        b = self.buttons["shape"]
        b.setIcon(icons.icon("shape:" + self.shape_key + "+"))
        b.setToolTip(tr("形狀工具：按一下，再在預覽上拖曳畫出「{name}」（Shift 正方形、Alt 從中心畫；只按不拖是預設大小）；右鍵或按住往下拖選別的形狀").format(
            name=tr(a.name, "asset")))

    def shape(self):
        """Click: the tool is on, or off again."""
        pv = self.win.preview
        if pv.shape_tool is not None:
            pv.shape_end()
        else:
            if self.win.mask_panel.mask_edit:
                self.win.mask_panel.set_mask_edit(False)
            pv.shape_begin("shape." + self.shape_key)
        self.sync()

    def shape_menu(self, pos):
        """Right-click: choose the shape (the button shows it from then on) and draw it."""
        m = QMenu(self)
        for a in assets.ASSETS:
            if a.cat == "shape":
                act = m.addAction(icons.icon("shape:" + a.key[6:]), tr(a.name, "asset"))
                act.triggered.connect(lambda _=False, k=a.key[6:]: self.choose(k))
        m.exec(self.buttons["shape"].mapToGlobal(pos))

    def choose(self, key):
        self.shape_key = key
        self.win.settings().setValue("shape_tool", key)
        self.show_shape()
        self.win.preview.shape_end()
        self.shape()

    def select(self):
        self.win.select_tool()
        self.sync()

    def pen(self):
        self.win.pen_btn.setChecked(self.buttons["pen"].isChecked())
        self.win.toggle_pen()
        self.sync()

    def pencil(self):
        self.win.pencil_btn.setChecked(self.buttons["pencil"].isChecked())
        self.win.toggle_pencil()
        self.sync()

    def guides(self):
        self.win.guides_btn.setChecked(self.buttons["guides"].isChecked())
        self.win.toggle_guides()

    def outside(self):
        self.win.overflow_btn.setChecked(self.buttons["outside"].isChecked())
        self.win.toggle_overflow()
