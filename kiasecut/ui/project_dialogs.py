"""New project and project information dialogs (the project is a folder, as in FL Studio)."""
import os

from math import gcd

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QWidget, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout)

from .. import theme
from .. import workspace
from ..i18n import N_, tr

PRESETS = ((N_("1920 × 1080 橫式"), 1920, 1080), (N_("3840 × 2160 橫式（4K）"), 3840, 2160),
           (N_("1280 × 720 橫式"), 1280, 720), (N_("1080 × 1920 直式"), 1080, 1920),
           (N_("1080 × 1080 方形"), 1080, 1080), (N_("2560 × 1440 橫式"), 2560, 1440))
FPS = (24, 25, 30, 50, 60)
FPS_RANGE = (0.001, 1000.0)            # (a frame rate of one's own: any above 0, as the export's)


def fps_ok(v):
    """v as a frame rate if it is one (a number in FPS_RANGE), else None."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if FPS_RANGE[0] <= v <= FPS_RANGE[1] else None             # (NaN: never in range)


class FpsChoice(QWidget):
    """A frame rate: FPS, or 自訂 with a number box (23.976, 12, 120 ...). value(): a preset as it is (an int), one's own
    as a float."""

    def __init__(self, value=60):
        from .inspector import SpinBox
        super().__init__()
        self.box = QComboBox()
        for f in FPS:
            self.box.addItem(f"{f} fps", f)
        self.box.addItem(tr("自訂"), None)
        class FpsSpin(SpinBox):
            """The wheel (ctrlwheel.py: Ctrl, or the box being typed in) and a drag (up / right) change it by whole frames per
            second; typed, it keeps three decimals."""
            drag_axes = "xy"
            wheel_step = 1.0

        self.custom = FpsSpin()
        self.custom.setRange(*FPS_RANGE)
        self.custom.setDecimals(3)
        self.custom.setSingleStep(1.0)
        self.custom.setSuffix(" fps")
        self.custom.setKeyboardTracking(False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.box, 1)
        lay.addWidget(self.custom)
        self.box.currentIndexChanged.connect(self._show)
        self.set_value(value)

    def set_value(self, v):
        v = fps_ok(v) or 60
        at = next((i for i, f in enumerate(FPS) if abs(f - v) < 1e-9), len(FPS))
        self.custom.show_value(v)
        self.box.setCurrentIndex(at)
        self._show()

    def _show(self, *_):
        self.custom.setVisible(self.box.currentData() is None)

    def value(self):
        f = self.box.currentData()
        return f if f is not None else float(self.custom.value())


def default_format():
    """(width, height, fps) a new project starts with: 設定 > 新專案 (1920 × 1080, 60 fps until changed)."""
    from PySide6.QtCore import QSettings
    s = QSettings("KiaseCut", "KiaseCut")
    try:
        w, h = max(16, int(s.value("new_width", 1920))), max(16, int(s.value("new_height", 1080)))
    except (TypeError, ValueError):
        w, h = 1920, 1080
    fps = fps_ok(s.value("new_fps", 60)) or 60
    return w, h, (int(fps) if fps in FPS else fps)


class RatioPreview(QWidget):
    """The shape of the canvas: a box with the chosen proportions, its size and ratio written in it."""

    def __init__(self, size=(1920, 1080)):
        super().__init__()
        self._size = size
        self.setFixedSize(190, 190)

    def set_size(self, w, h):
        self._size = (max(1, w), max(1, h))
        self.update()

    def paintEvent(self, _e):
        w, h = self._size
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = 170.0
        k = box / max(w, h)
        bw, bh = max(8.0, w * k), max(8.0, h * k)
        r = QRectF((self.width() - bw) / 2, (self.height() - bh) / 2, bw, bh)
        p.setPen(QPen(theme.q("text_faint"), 1))
        p.setBrush(QColor("#26262b"))
        p.drawRect(r)
        g = gcd(w, h)
        ratio = f"{w // g}:{h // g}" if max(w, h) // g <= 64 else f"{w / h:.3f}:1"
        p.setPen(QColor("#ffffff"))
        p.drawText(r, Qt.AlignCenter, f"{w} × {h}\n{ratio}")


class CompoundSizeDialog(QDialog):
    """The name and shape of a new compound / static compound / component made from the
    compound list. Only its proportions matter: the content stays vector and is drawn at
    whatever size it is shown or exported at."""

    def __init__(self, parent, name, width, height, static=False, title=None, current=None):
        """current (width, height): change the size of one there is (解析度…) - no name, that size first."""
        super().__init__(parent)
        self.setWindowTitle(title or (tr("新增靜態複合片段") if static else tr("新增複合片段")))
        form = QFormLayout()
        self.name = QLineEdit(name)
        if current is None:
            form.addRow(tr("名稱"), self.name)
        self.preset = QComboBox()
        if current is not None:
            self.preset.addItem(tr("目前（{width} × {height}）").format(width=current[0], height=current[1]), tuple(current))
        if tuple(current or ()) != (width, height):
            self.preset.addItem(tr("跟專案（{width} × {height}）").format(width=width, height=height), (width, height))
        for label, w, h in PRESETS:
            if (w, h) not in ((width, height), tuple(current or ())):
                self.preset.addItem(tr(label), (w, h))
        self.preset.addItem(tr("自訂…"), None)
        form.addRow(tr("解析度"), self.preset)
        self.custom = QWidget()
        cl = QHBoxLayout(self.custom)
        cl.setContentsMargins(0, 0, 0, 0)
        self.cw, self.ch = QSpinBox(), QSpinBox()
        for sb, v in ((self.cw, (current or (width, height))[0]), (self.ch, (current or (width, height))[1])):
            sb.setRange(1, 16384)
            sb.setValue(v)
        cl.addWidget(self.cw)
        cl.addWidget(QLabel("×"))
        cl.addWidget(self.ch)
        cl.addStretch(1)
        form.addRow(tr("自訂大小"), self.custom)
        self.scale_fx = QCheckBox(tr("同時縮放"))
        self.scale_fx.setChecked(True)
        self.scale_fx.setToolTip(tr("效果裡以像素為單位的數字（模糊大小、發光半徑…）也跟著內容一起縮放，看起來才一樣；表達式不會改"))
        if current is not None:
            form.addRow("", self.scale_fx)
        show_custom = lambda: form.setRowVisible(self.custom, self.preset.currentData() is None)     # (its label too)
        show_custom()
        self.preset.currentIndexChanged.connect(lambda _i: show_custom())
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("建立") if current is None else tr("套用"))
        bb.button(QDialogButtonBox.Cancel).setText(tr("取消"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.ratio = RatioPreview(tuple(current or (width, height)))
        for sb in (self.cw, self.ch):
            sb.valueChanged.connect(self._preview)
        self.preset.currentIndexChanged.connect(lambda _i: self._preview())
        self._preview()
        top = QHBoxLayout()
        top.addLayout(form, 1)
        top.addWidget(self.ratio, 0, Qt.AlignTop)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(bb)

    def _preview(self):
        self.ratio.set_size(*(self.preset.currentData() or (self.cw.value(), self.ch.value())))

    def result(self):
        """(name, (width, height))."""
        size = self.preset.currentData() or (self.cw.value(), self.ch.value())
        return self.name.text().strip(), size


class NewProjectDialog(QDialog):
    """Name + where to put the project folder (+ size and frame rate for an empty project);
    place=False: only the size and frame rate (a new project not saved yet - its name and place
    are asked at the first save)."""

    def __init__(self, parent, location, name=None, fixed_format=None, title=None, place=True, imported=True):
        name = "新專案" if name is None else name              # (a saved name: as written)
        title = tr("新專案") if title is None else title
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(720)
        form = QFormLayout()
        self.place = place
        self.name = QLineEdit(name)
        self.location = QLineEdit(location)
        if place:
            form.addRow(tr("專案名稱"), self.name)
            row = QHBoxLayout()
            browse = QPushButton(tr("瀏覽…"))
            browse.clicked.connect(self._browse)
            row.addWidget(self.location, 1)
            row.addWidget(browse)
            form.addRow(tr("存放位置"), row)
        self.preset = QComboBox()
        self.fps = None
        self.fixed = fixed_format
        if fixed_format:
            w, h, fps = fixed_format
            form.addRow(tr("格式"), QLabel(tr("{w} × {h}，{fps:g} fps（沿用匯入的草稿）").format(w=w, h=h, fps=fps) if imported
                                           else f"{w} × {h}，{fps:g} fps"))     # (imported: a draft's; else a project being saved the first time)
        else:
            for label, w, h in PRESETS:
                self.preset.addItem(tr(label), (w, h))
            self.preset.addItem(tr("自訂…"), None)
            form.addRow(tr("解析度"), self.preset)
            self.custom = QWidget()
            cl = QHBoxLayout(self.custom)
            cl.setContentsMargins(0, 0, 0, 0)
            self.cw, self.ch = QSpinBox(), QSpinBox()
            for sb, v in ((self.cw, 1920), (self.ch, 1080)):
                sb.setRange(16, 16384)
                sb.setSingleStep(2)
                sb.setValue(v)
            cl.addWidget(self.cw)
            cl.addWidget(QLabel("×"))
            cl.addWidget(self.ch)
            cl.addWidget(QLabel(tr("像素")))
            cl.addStretch(1)
            form.addRow(tr("自訂大小"), self.custom)
            show_custom = lambda: form.setRowVisible(self.custom, self.preset.currentData() is None)     # (its label too)
            show_custom()
            self.preset.currentIndexChanged.connect(lambda _i: show_custom())
            dw, dh, dfps = default_format()
            self.fps = FpsChoice(dfps)
            at = next((i for i, (_l, w, h) in enumerate(PRESETS) if (w, h) == (dw, dh)), None)
            if at is None:
                self.preset.setCurrentIndex(self.preset.count() - 1)
                self.cw.setValue(dw)
                self.ch.setValue(dh)
            else:
                self.preset.setCurrentIndex(at)
            form.addRow(tr("影格率"), self.fps)
        self.where = QLabel()
        self.where.setWordWrap(True)
        self.where.setStyleSheet("color: #9a9aa0;")
        form.addRow("", self.where)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Ok).setText(tr("建立專案") if place else tr("開始"))
        self.buttons.button(QDialogButtonBox.Cancel).setText(tr("取消"))
        self.ratio = RatioPreview()
        if fixed_format:
            self.ratio.set_size(fixed_format[0], fixed_format[1])
        else:
            for sb in (self.cw, self.ch):
                sb.valueChanged.connect(self._preview)
            self.preset.currentIndexChanged.connect(lambda _i: self._preview())
            self._preview()
        top = QHBoxLayout()
        top.addLayout(form, 1)
        top.addWidget(self.ratio, 0, Qt.AlignTop)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.buttons)
        self.name.textChanged.connect(self._check)
        self.location.textChanged.connect(self._check)
        self._check()

    def _preview(self):
        self.ratio.set_size(*(self.preset.currentData() or (self.cw.value(), self.ch.value())))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, tr("選擇存放位置"), self.location.text() or "")
        if d:
            self.location.setText(d)

    def folder(self):
        return os.path.join(self.location.text().strip(), workspace.safe_name(self.name.text(), ""))

    def _check(self):
        ok, msg = True, ""
        if not self.place:
            msg = tr("專案的名稱和存放位置在第一次儲存（Ctrl+S）時再決定")
        elif not self.name.text().strip() or not self.location.text().strip():
            ok, msg = False, tr("請輸入名稱和位置")
        else:
            f = self.folder()
            if os.path.isdir(f) and os.listdir(f):
                ok, msg = False, tr("「{v}」已經存在，請換一個名稱").format(v=os.path.basename(f))
            else:
                msg = tr("將建立：{f}").format(f=f)
        self.where.setText(msg)
        self.where.setStyleSheet("color: " + ("#9a9aa0;" if ok else "#e0605a;"))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(ok)

    def values(self):
        """(location, name, width, height, fps)"""
        if self.fixed:
            w, h, fps = self.fixed
        else:
            size = self.preset.currentData() or (self.cw.value() // 2 * 2, self.ch.value() // 2 * 2)   # even sizes
            (w, h), fps = size, float(self.fps.value())
        return self.location.text().strip(), self.name.text().strip(), w, h, fps


class ProjectInfoDialog(QDialog):
    """File > Project info: title, author, genre, comments, and the project's history. What is
    typed is kept however the window closes (Esc too): there is nothing to cancel."""
    openFolder = Signal()

    def __init__(self, parent, proj, path, stats):
        super().__init__(parent)
        self.setWindowTitle(tr("專案資訊"))
        self.setMinimumWidth(560)
        info = workspace.info(proj)
        form = QFormLayout()
        self.title = QLineEdit(info.get("title", ""))
        self.author = QLineEdit(info.get("author", ""))
        self.genre = QLineEdit(info.get("genre", ""))
        self.url = QLineEdit(info.get("url", ""))
        self.comments = QPlainTextEdit(info.get("comments", ""))
        self.comments.setFixedHeight(96)
        form.addRow(tr("標題"), self.title)
        form.addRow(tr("作者"), self.author)
        form.addRow(tr("類型 / 標籤"), self.genre)
        form.addRow(tr("網址"), self.url)
        form.addRow(tr("備註"), self.comments)

        def ro(text):
            lab = QLabel(text)
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lab.setWordWrap(True)
            return lab
        form.addRow(QLabel(""), QLabel(""))
        form.addRow(tr("開始於"), ro(workspace.show_time(info.get("created"))))
        form.addRow(tr("最後開啟"), ro(workspace.show_time(info.get("last_opened"))))
        form.addRow(tr("最後儲存"), ro(workspace.show_time(info.get("last_saved"))))
        form.addRow(tr("累計編輯時間"), ro(workspace.show_duration(info.get("time_spent_s"))))
        form.addRow(tr("開啟次數"), ro(str(info.get("opens", 1))))
        form.addRow("", QLabel(""))
        folder = QHBoxLayout()
        where = ro(workspace.root_of(path) if path else "—")
        open_btn = QPushButton(tr("開啟資料夾"))
        open_btn.clicked.connect(self.openFolder)
        folder.addWidget(where, 1)
        folder.addWidget(open_btn)
        form.addRow(tr("專案資料夾"), folder)
        form.addRow(tr("專案檔"), ro(os.path.basename(path) if path else "—"))
        form.addRow(tr("格式"), ro(tr("{width} × {height}，{fps:g} fps").format(width=proj['width'], height=proj['height'], fps=proj['fps'])))
        form.addRow(tr("內容"), ro(stats))
        self.buttons = QDialogButtonBox(QDialogButtonBox.Close)    # what is typed is kept however it closes
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Close).setText(tr("關閉"))
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.buttons)

    def values(self):
        return {"title": self.title.text().strip(), "author": self.author.text().strip(),
                "genre": self.genre.text().strip(), "url": self.url.text().strip(),
                "comments": self.comments.toPlainText()}
