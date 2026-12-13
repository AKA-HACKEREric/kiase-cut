"""The program's own file picker, for a finger (Android: androidfiles.py puts it in place of QFileDialog's four static
functions; the desktop keeps its dialog).

Big cards in a grid (or rows in a list) with a picture of what each file is: a picture's own, a video's first frame, a
project's thumbnail; the common folders on the left (相機, 影片, 圖片, 下載, 音樂, 文件, the SD cards, the last folders used).
One tap on a file picks it; where many may be picked a long press (or 多選) starts picking several, each tap then ticks one,
and the button at the top right says how many. Saving: a name field under the files; a folder: 選這個資料夾."""
import fnmatch
import os
import re
import subprocess
import threading
import time

from PySide6.QtCore import QObject, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QImageReader, QPainter, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSplitter, QVBoxLayout,
                               QWidget)

from .. import androidfs
from . import touch
from ..i18n import N_, tr

OPEN, MANY, SAVE, FOLDER = "open", "many", "save", "folder"
CARD = QSize(176, 132)          # a card's picture in the grid
ROW = QSize(64, 48)             # ... in the list
RECENT_KEY = "picker_recent"    # QSettings: the folders files were last picked in (newest first)
RECENT_MAX = 5
ROLE_PATH = Qt.UserRole + 1
ROLE_DIR = Qt.UserRole + 2
SETTINGS = ("KiaseCut", "KiaseCut")

PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".svg"}
VIDEOS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp", ".ts", ".mts", ".flv", ".wmv", ".mpg", ".mpeg"}
SOUNDS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus", ".wma", ".aiff", ".aif"}
FONTS = {".ttf", ".otf", ".ttc", ".woff", ".woff2"}

PLACES = (("DCIM/Camera", N_("相機")), ("Movies", N_("影片")), ("Pictures", N_("圖片")), ("Download", N_("下載")),
          ("Music", N_("音樂")), ("Documents", N_("文件")), ("", N_("內部儲存空間")))


def parse_filter(text):
    """[(label, [patterns])] of a QFileDialog name filter ("影片 (*.mp4 *.mov);;所有檔案 (*)"); one that is only patterns is
    its own label."""
    out = []
    for part in (text or "").split(";;"):
        part = part.strip()
        if not part:
            continue
        m = re.search(r"\(([^)]*)\)\s*$", part)
        pats = (m.group(1) if m else part).split()
        out.append((part, [p.lower() for p in pats] or ["*"]))
    return out


def matches(name, patterns):
    low = name.lower()
    return any(fnmatch.fnmatchcase(low, p) for p in patterns)


def kind(path):
    """'picture', 'video', 'sound', 'font', 'project' or 'file', by the name's ending."""
    ext = os.path.splitext(path)[1].lower()
    if path.lower().endswith((".kiasecut.json", ".kiasecut")):
        return "project"
    if ext in PICTURES:
        return "picture"
    if ext in VIDEOS:
        return "video"
    if ext in SOUNDS:
        return "sound"
    if ext in FONTS:
        return "font"
    return "file"


def cards():
    """The SD cards' folders (/storage/<id>); none when /storage cannot be read (Android 16 refuses to list it)."""
    try:
        names = sorted(n for n in os.listdir("/storage") if n not in ("emulated", "self"))
    except OSError:
        return []
    return [os.path.join("/storage", n) for n in names if os.path.isdir(os.path.join("/storage", n))]


def places():
    """[(label, folder)] on the left: the common folders of the shared storage that are there, the SD cards, then the folders
    last picked in."""
    out = []
    shared = androidfs.SHARED
    if os.path.isdir(shared):
        out += [(tr(label), os.path.join(shared, sub)) for sub, label in PLACES if os.path.isdir(os.path.join(shared, sub))]
        found = cards()
        out += [(tr("SD 卡") + (f" {i + 1}" if len(found) > 1 else ""), c) for i, c in enumerate(found)]
    else:                                           # (the desktop: the tests, or a try of it)
        home = os.path.expanduser("~")
        out.append((tr("家目錄"), home))
        for sub, label in (("Videos", N_("影片")), ("Pictures", N_("圖片")), ("Downloads", N_("下載")),
                           ("Music", N_("音樂")), ("Documents", N_("文件"))):
            if os.path.isdir(os.path.join(home, sub)):
                out.append((tr(label), os.path.join(home, sub)))
    seen = {os.path.normpath(p) for _, p in out}
    for folder in recent():
        if os.path.normpath(folder) not in seen and os.path.isdir(folder):
            out.append(("↺ " + (os.path.basename(folder.rstrip("/")) or folder), folder))
    return out


def recent():
    value = QSettings(*SETTINGS).value(RECENT_KEY) or []
    return [value] if isinstance(value, str) else [str(v) for v in value]


def remember(folder):
    folders = [folder] + [f for f in recent() if os.path.normpath(f) != os.path.normpath(folder)]
    QSettings(*SETTINGS).setValue(RECENT_KEY, folders[:RECENT_MAX])


def crumbs(folder):
    """[(label, path)] of the folders from the top of the storage down to folder, for the bar above the files."""
    folder = os.path.normpath(folder)
    tops = [(androidfs.SHARED, tr("內部儲存空間"))]
    tops += [(c, tr("SD 卡")) for c in cards()]
    for top, label in tops:
        if folder == top or folder.startswith(top + os.sep):
            out, path = [(label, top)], top
            for part in os.path.relpath(folder, top).split(os.sep):
                if part != ".":
                    path = os.path.join(path, part)
                    out.append((part, path))
            return out
    out, path = [("/", "/")], "/"
    for part in folder.strip(os.sep).split(os.sep):
        if part:
            path = os.path.join(path, part)
            out.append((part, path))
    return out


# -- pictures --------------------------------------------------------------------------------------------------------------
def picture_of(path, size=CARD):
    """A file's picture, at most size (a null image: none can be made). Any thread."""
    k = kind(path)
    try:
        if k == "picture":
            r = QImageReader(path)
            r.setAutoTransform(True)
            s = r.size()
            if s.isValid() and s.width() > 2 * size.width() and s.height() > 2 * size.height():
                f = max(2 * size.width() / s.width(), 2 * size.height() / s.height())
                r.setScaledSize(QSize(max(1, round(s.width() * f)), max(1, round(s.height() * f))))
            from ..srgb import to_srgb
            img = to_srgb(r.read())
        elif k == "video":
            img = _video_frame(path, size)
        elif k == "project":
            from .. import workspace
            thumb = workspace.thumbnail_file(path)
            img = QImage(thumb) if os.path.isfile(thumb) else QImage()
        else:
            img = QImage()
    except Exception:
        img = QImage()
    return img if img.isNull() else img.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def _video_frame(path, size):
    from ..build import find_ffmpeg
    ff = find_ffmpeg()
    if not ff:
        return QImage()
    r = subprocess.run([ff, "-v", "error", "-ss", "0.5", "-i", path, "-frames:v", "1", "-vf",
                        f"scale={2 * size.width()}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                       capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not r.stdout:                                # (shorter than half a second: the first frame)
        r = subprocess.run([ff, "-v", "error", "-i", path, "-frames:v", "1", "-vf", f"scale={2 * size.width()}:-2",
                            "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return QImage.fromData(r.stdout) if r.stdout else QImage()


SIGNS = {"folder": "", "sound": "♪", "font": "Aa", "project": "▣", "file": "", "picture": "", "video": "▶"}
COLOURS = {"folder": "#3d6fa8", "sound": "#7a4fa0", "font": "#4f8a5b", "project": "#a8763d", "video": "#3a3a40",
           "picture": "#3a3a40", "file": "#4a4a50"}


def card(kind_, size, picture=None, name=""):
    """A card for the grid: the file's picture, or a coloured card with the kind's sign (a folder: a folder's outline)."""
    pm = QPixmap(size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
    if picture is not None and not picture.isNull():
        x, y = (size.width() - picture.width()) // 2, (size.height() - picture.height()) // 2
        p.fillRect(pm.rect(), QColor("#18181b"))
        p.drawImage(x, y, picture)
        if kind_ == "video":                        # (a small ▶ in the corner: it is a video)
            p.setPen(QColor(255, 255, 255, 230))
            f = QFont()
            f.setPixelSize(max(12, size.height() // 6))
            p.setFont(f)
            p.drawText(pm.rect().adjusted(6, 4, -6, -4), Qt.AlignLeft | Qt.AlignBottom, "▶")
    else:
        colour = QColor(COLOURS.get(kind_, "#4a4a50"))
        if kind_ == "folder":
            w, h = size.width() * 0.8, size.height() * 0.62
            x, y = (size.width() - w) / 2, (size.height() - h) / 2 + size.height() * 0.06
            p.setPen(Qt.NoPen)
            p.setBrush(colour.darker(130))
            p.drawRoundedRect(int(x), int(y - h * 0.14), int(w * 0.4), int(h * 0.3), 4, 4)
            p.setBrush(colour)
            p.drawRoundedRect(int(x), int(y), int(w), int(h), 6, 6)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(colour)
            p.drawRoundedRect(pm.rect().adjusted(4, 4, -4, -4), 8, 8)
            sign = SIGNS.get(kind_) or (os.path.splitext(name)[1][1:5].upper() or "?")
            f = QFont()
            f.setPixelSize(max(10, size.height() // (3 if len(sign) < 3 else 5)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 220))
            p.drawText(pm.rect(), Qt.AlignCenter, sign)
    p.end()
    return pm


class Pictures(QObject):
    """Files' pictures made on a thread, the last asked first (the ones scrolled to); ready(path, image)."""
    ready = Signal(str, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache = {}
        self.asked = []
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.worker = None
        self.closed = False

    def get(self, path):
        if path in self.cache:
            return self.cache[path]
        with self.lock:
            if path in self.asked:
                self.asked.remove(path)
            self.asked.append(path)
        if self.worker is None:
            self.worker = threading.Thread(target=self._run, name="picker pictures", daemon=True)
            self.worker.start()
        self.wake.set()
        return None

    def forget_asked(self):
        """The folder changed: what was asked and not made yet is no longer wanted."""
        with self.lock:
            self.asked.clear()

    def _run(self):
        while not self.closed:
            self.wake.wait(0.5)
            with self.lock:
                path = self.asked.pop() if self.asked else None
                if not self.asked:
                    self.wake.clear()
            if path is None:
                continue
            img = picture_of(path)
            if not self.closed:
                self.ready.emit(path, img)

    def keep(self, path, img):
        self.cache[path] = img


# -- the window ------------------------------------------------------------------------------------------------------------
class FilePicker(QDialog):
    def __init__(self, parent=None, caption="", folder="", name_filter="", mode=OPEN, name=""):
        super().__init__(parent)
        self.setObjectName("filepicker")
        self.setWindowTitle(caption or {SAVE: tr("存檔"), FOLDER: tr("選資料夾")}.get(mode, tr("開啟")))
        self.mode = mode
        self.filters = parse_filter(name_filter) if mode != FOLDER else []
        self.patterns = self.filters[0][1] if self.filters else ["*"]
        self.folder = ""
        self.picking = False                        # (many: a long press or 多選 started ticking)
        self.chosen = []                            # the files ticked, in the order ticked
        self.result_paths = []
        self.pictures = Pictures(self)
        self.pictures.ready.connect(self._picture_ready)
        self.grid = True
        self.icons = {}

        top = QHBoxLayout()
        self.up_btn = QPushButton("←")
        self.up_btn.setToolTip(tr("上一層"))
        self.up_btn.clicked.connect(self.go_up)
        top.addWidget(self.up_btn)
        self.crumb_box = QWidget()
        self.crumb_lay = QHBoxLayout(self.crumb_box)
        self.crumb_lay.setContentsMargins(0, 0, 0, 0)
        self.crumb_lay.setSpacing(0)
        self.crumb_area = QScrollArea()
        self.crumb_area.setWidget(self.crumb_box)
        self.crumb_area.setWidgetResizable(True)
        self.crumb_area.setFrameShape(QScrollArea.NoFrame)
        self.crumb_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.crumb_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        top.addWidget(self.crumb_area, 1)
        self.filter_box = QComboBox()
        for label, pats in self.filters:
            self.filter_box.addItem(re.sub(r"\s*\([^)]*\)\s*$", "", label) or label)      # (the patterns: in the tooltip)
            self.filter_box.setItemData(self.filter_box.count() - 1, " ".join(pats), Qt.ToolTipRole)
        self.filter_box.setVisible(len(self.filters) > 1)
        self.filter_box.currentIndexChanged.connect(self._filter_changed)
        top.addWidget(self.filter_box)
        self.view_btn = QPushButton("☰")
        self.view_btn.setToolTip(tr("格子 / 列表"))
        self.view_btn.clicked.connect(lambda: self.set_grid(not self.grid))
        top.addWidget(self.view_btn)
        self.many_btn = QPushButton(tr("多選"))
        self.many_btn.setCheckable(True)
        self.many_btn.setVisible(mode == MANY)
        self.many_btn.toggled.connect(self.set_picking)
        top.addWidget(self.many_btn)
        self.ok_btn = QPushButton()
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self.finish)
        top.addWidget(self.ok_btn)

        self.place_list = QListWidget()
        self.place_list.setObjectName("pickerPlaces")
        for label, path in places():
            it = QListWidgetItem(label)
            it.setData(ROLE_PATH, path)
            it.setToolTip(path)
            self.place_list.addItem(it)
        self.place_list.itemClicked.connect(lambda it: self.go(it.data(ROLE_PATH)))

        self.model = QStandardItemModel(self)
        self.view = QListView()
        self.view.setModel(self.model)
        self.view.setObjectName("pickerFiles")
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setSelectionMode(QAbstractItemView.NoSelection)
        self.view.setUniformItemSizes(True)
        self.view.setWordWrap(True)
        self.view.setTextElideMode(Qt.ElideMiddle)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._held)        # (a finger held: touch.py makes it a right click)
        self.view.pressed.connect(lambda _i: setattr(self, "pressed_at", time.monotonic()))
        self.pressed_at = 0.0
        self.view.clicked.connect(self._clicked)
        self.view.verticalScrollBar().valueChanged.connect(lambda _v: self._want_soon.start())
        self._want_soon = QTimer(self, singleShot=True, interval=60)
        self._want_soon.timeout.connect(self._want_pictures)
        self.empty = QLabel(tr("這裡沒有檔案"))
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.addWidget(self.view, 1)
        rlay.addWidget(self.empty, 1)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("檔名"))
        self.name_edit.setText(name)
        self.name_edit.textChanged.connect(lambda _t: self._update_ok())
        self.name_edit.returnPressed.connect(self.finish)
        self.name_edit.setVisible(mode == SAVE)
        rlay.addWidget(self.name_edit)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.place_list)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([220, 800])
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)

        self.set_grid(True)
        self.go(folder if folder and os.path.isdir(folder) else (places() or [("", os.path.expanduser("~"))])[0][1])

    # -- where -------------------------------------------------------------------------------------------------------------
    def go(self, folder):
        """Show folder's files."""
        if not folder or not os.path.isdir(folder):
            return
        self.folder = os.path.normpath(folder)
        self.pictures.forget_asked()
        self._fill_crumbs()
        self.refresh()
        for i in range(self.place_list.count()):
            it = self.place_list.item(i)
            it.setSelected(os.path.normpath(it.data(ROLE_PATH)) == self.folder)

    def go_up(self):
        parent = os.path.dirname(self.folder)
        if parent and parent != self.folder and os.access(parent, os.R_OK):
            self.go(parent)

    def _fill_crumbs(self):
        while self.crumb_lay.count():
            w = self.crumb_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        parts = crumbs(self.folder)
        for k, (label, path) in enumerate(parts):
            if k:
                sep = QLabel("›")
                self.crumb_lay.addWidget(sep)
            b = QPushButton(label)
            b.setFlat(True)
            b.setObjectName("crumb")
            b.clicked.connect(lambda _c=False, p=path: self.go(p))
            self.crumb_lay.addWidget(b)
        self.crumb_lay.addStretch()
        QTimer.singleShot(0, lambda: self.crumb_area.horizontalScrollBar().setValue(
            self.crumb_area.horizontalScrollBar().maximum()))

    def entries(self):
        """[(name, path, is folder)] of the folder shown: folders first, then the files the filter lets through, by name;
        no hidden ones."""
        try:
            listing = list(os.scandir(self.folder))
        except OSError:
            listing = []
        dirs, files = [], []
        for e in listing:
            if e.name.startswith("."):
                continue
            try:
                is_dir = e.is_dir()
            except OSError:
                continue
            if is_dir:
                dirs.append((e.name, e.path, True))
            elif self.mode != FOLDER and matches(e.name, self.patterns):
                files.append((e.name, e.path, False))
        key = lambda t: [int(s) if s.isdigit() else s.lower() for s in re.split(r"(\d+)", t[0])]
        return sorted(dirs, key=key) + sorted(files, key=key)

    def refresh(self):
        self.model.clear()
        size = CARD if self.grid else ROW
        for name, path, is_dir in self.entries():
            it = QStandardItem(name)
            it.setData(path, ROLE_PATH)
            it.setData(is_dir, ROLE_DIR)
            it.setToolTip(name)
            k = "folder" if is_dir else kind(path)
            img = None if is_dir or k not in ("picture", "video", "project") else self.pictures.cache.get(path)
            it.setIcon(self._icon(k, size, img, name))
            if self.picking and not is_dir:
                it.setCheckable(True)
                it.setCheckState(Qt.Checked if path in self.chosen else Qt.Unchecked)
            self.model.appendRow(it)
        has = self.model.rowCount() > 0
        self.view.setVisible(has)
        self.empty.setVisible(not has)
        self._update_ok()
        self._want_soon.start()

    def _icon(self, k, size, img=None, name=""):
        if img is not None and not img.isNull():
            return QIcon(card(k, size, img.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        key = (k, size.width(), size.height(), os.path.splitext(name)[1].lower() if k == "file" else "")
        if key not in self.icons:
            self.icons[key] = QIcon(card(k, size, None, name))
        return self.icons[key]

    # -- pictures ----------------------------------------------------------------------------------------------------------
    def _want_pictures(self):
        """Ask for the pictures of the files in view (the rest when they are scrolled to)."""
        if not self.view.isVisible():
            return
        vp = self.view.viewport().rect()
        for row in range(self.model.rowCount()):
            idx = self.model.index(row, 0)
            if not self.view.visualRect(idx).intersects(vp):
                continue
            path = idx.data(ROLE_PATH)
            if not idx.data(ROLE_DIR) and kind(path) in ("picture", "video", "project") and path not in self.pictures.cache:
                self.pictures.get(path)

    def _picture_ready(self, path, img):
        self.pictures.keep(path, img)
        if img.isNull():
            return
        for row in range(self.model.rowCount()):
            it = self.model.item(row)
            if it.data(ROLE_PATH) == path:
                it.setIcon(self._icon(kind(path), CARD if self.grid else ROW, img))
                break

    # -- how it looks ------------------------------------------------------------------------------------------------------
    def set_grid(self, on):
        self.grid = on
        self.view_btn.setText("☰" if on else "▦")
        if on:
            self.view.setViewMode(QListView.IconMode)
            self.view.setIconSize(CARD)
            self.view.setGridSize(QSize(CARD.width() + 24, CARD.height() + 52))
            self.view.setFlow(QListView.LeftToRight)
            self.view.setWrapping(True)
            self.view.setResizeMode(QListView.Adjust)
            self.view.setMovement(QListView.Static)
            self.view.setSpacing(4)
        else:
            self.view.setViewMode(QListView.ListMode)
            self.view.setIconSize(ROW)
            self.view.setGridSize(QSize())
            self.view.setFlow(QListView.TopToBottom)
            self.view.setWrapping(False)
            self.view.setSpacing(2)
        if self.folder:
            self.refresh()

    def _filter_changed(self, i):
        if 0 <= i < len(self.filters):
            self.patterns = self.filters[i][1]
            self.refresh()

    def selected_filter(self):
        i = self.filter_box.currentIndex()
        return self.filters[i][0] if 0 <= i < len(self.filters) else ""

    # -- picking -----------------------------------------------------------------------------------------------------------
    def set_picking(self, on):
        """Many: tick files (a long press or 多選) or not."""
        on = bool(on) and self.mode == MANY
        if on == self.picking:
            return
        self.picking = on
        if not on:
            self.chosen = []
        self.many_btn.blockSignals(True)
        self.many_btn.setChecked(on)
        self.many_btn.blockSignals(False)
        self.refresh()

    def _clicked(self, idx):
        """A click; a finger held that long is a hold (touch.py sends the click before the right click): _held has it."""
        if touch.scale() > 1 and time.monotonic() - self.pressed_at >= touch.HOLD_MS / 1000 * 0.9:
            return
        self._tapped(idx)

    def _tapped(self, idx):
        path = idx.data(ROLE_PATH)
        if idx.data(ROLE_DIR):
            self.go(path)
        elif self.picking:
            self.tick(path)
        elif self.mode == SAVE:
            self.name_edit.setText(os.path.basename(path))
        elif self.mode in (OPEN, MANY):
            self.result_paths = [path]
            self._done()

    def _held(self, pos):
        idx = self.view.indexAt(pos)
        if self.mode != MANY or not idx.isValid() or idx.data(ROLE_DIR):
            return
        path = idx.data(ROLE_PATH)
        if not self.picking:
            self.set_picking(True)
        if path not in self.chosen:
            self.tick(path)

    def tick(self, path):
        """Many: tick a file, or untick it."""
        if path in self.chosen:
            self.chosen.remove(path)
        else:
            self.chosen.append(path)
        for row in range(self.model.rowCount()):
            it = self.model.item(row)
            if it.data(ROLE_PATH) == path:
                it.setCheckState(Qt.Checked if path in self.chosen else Qt.Unchecked)
        self._update_ok()

    def _update_ok(self):
        if self.mode == FOLDER:
            self.ok_btn.setText(tr("選這個資料夾"))
        elif self.mode == SAVE:
            self.ok_btn.setText(tr("存檔"))
            self.ok_btn.setEnabled(bool(self.name_edit.text().strip()))
        else:
            n = len(self.chosen)
            self.ok_btn.setText(tr("匯入 {n} 個").format(n=n) if self.picking else tr("開啟"))
            self.ok_btn.setVisible(self.picking)
            self.ok_btn.setEnabled(n > 0)

    def save_path(self):
        """The path the name field and the folder make, the filter's ending added when the name has none."""
        name = self.name_edit.text().strip()
        if not name:
            return ""
        if not os.path.splitext(name)[1]:
            ends = [p[1:] for p in self.patterns if re.fullmatch(r"\*\.[\w.]+", p)]
            if ends:
                name += ends[0]
        return os.path.join(self.folder, name)

    def finish(self):
        if self.mode == FOLDER:
            self.result_paths = [self.folder]
        elif self.mode == SAVE:
            path = self.save_path()
            if not path:
                return
            if os.path.exists(path) and QMessageBox.question(
                    self, tr("存檔"), tr("「{name}」已經有了，要取代它嗎？").format(name=os.path.basename(path))) \
                    != QMessageBox.Yes:
                return
            self.result_paths = [path]
        else:
            if not self.chosen:
                return
            self.result_paths = list(self.chosen)
        self._done()

    def _done(self):
        remember(self.folder)
        self.accept()

    def selected_files(self):
        return list(self.result_paths)

    def done(self, r):
        self.pictures.closed = True
        self.pictures.wake.set()
        super().done(r)
