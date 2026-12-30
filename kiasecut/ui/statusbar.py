"""The status bar: temporary messages on the left (QStatusBar's own showMessage, as before), small cells on the right.

Each cell opens a menu when clicked; a right click anywhere on the bar chooses which cells are shown (remembered).
Nothing here is told about every picture: the player writes a few plain values as it goes (ui/player.py: stat,
real_fps, recent, filling) and the bar reads them a few times a second, repainting only a cell whose text changed.
The cells are one widget that paints them itself (a QLabel's new text lays the whole window out again).
"""
import threading
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from .. import fx, gpu, proxies, shortcuts, sysmem, workspace
from ..i18n import N_, tr
from . import look

# (key, the name in the right-click menu, the widest text expected: the cell's width never changes with its text)
CELLS = (
    ("jobs", N_("背景工作"), N_("預先畫格 第 000000 格 ＋3")),
    ("frame", N_("單幀耗時"), N_("快取 · 000.00 s")),
    ("fps", N_("播放 fps"), "000.0 / 000.0 fps"),
    ("quality", N_("預覽畫質"), "1/4× · 0000×0000"),
    ("renderer", "GPU / CPU", "GPU"),
    ("memory", N_("記憶體"), N_("記憶體 00.0 GB")),
    ("cache", N_("RAM 預覽快取"), N_("快取 00.0 GB / 00.0 GB")),
    ("folder", N_("快取資料夾大小"), N_("快取資料夾 00000.0 MB")),
)
DROP_ORDER = ("renderer", "memory", "quality", "folder", "cache", "fps", "frame", "jobs")     # on a narrow window, first to go
MESSAGE_MIN = 260           # px the messages keep on the left
PAD = 9                     # px each side of a cell's text
POLL_MS = 250
MEMORY_S = 2.0              # how often the memory is looked at (a walk through every process)
FOLDER_S = 5.0              # how often the cache folder is measured (a walk through its files)
SLOW = 0.95                 # playing under this share of the target rate is shown as not keeping up
SHARES = (10, 25, 50)       # RAM 預覽's limit, % of the system's memory
HIDDEN_KEY = "statusbar_hidden"

TEXT, BRIGHT, DIM, WARN = "#b4b4ba", "#ffffff", "#77777d", "#f0a040"


def frame_time(seconds):
    """A frame's time: milliseconds, seconds when over 1000 ms."""
    ms = seconds * 1000.0
    if ms > 1000.0:
        return f"{seconds:.2f} s"
    return f"{ms:.1f} ms" if ms < 10.0 else f"{ms:.0f} ms"


def frame_text(stat):
    """The 單幀 cell's text for the player's last picture (player.FrameStat, or None)."""
    if stat is None:
        return tr("單幀 —")
    if stat.cached:
        return tr("快取") if stat.took is None else tr("快取 · {time}").format(time=frame_time(stat.took))
    return tr("單幀 {time}").format(time=frame_time(stat.took))


def rate(fps):
    return f"{round(fps, 2):g}"


def fps_text(playing, real, target):
    """(text, whether playing cannot keep up) of the fps cell. real: pictures a second now (None: not known yet)."""
    if not playing:
        return f"{rate(target)} fps", False
    if real is None:
        return f"— / {rate(target)} fps", False
    return f"{real:.1f} / {rate(target)} fps", real < target * SLOW


def load_hidden(settings):
    """The cells the user turned off."""
    v = settings.value(HIDDEN_KEY) or ""
    names = v if isinstance(v, (list, tuple)) else str(v).split(",")
    return {n for n in names if n in {k for k, _name, _w in CELLS}}


def save_hidden(settings, hidden):
    settings.setValue(HIDDEN_KEY, ",".join(k for k, _name, _w in CELLS if k in hidden))


class StatusStrip(QWidget):
    """The cells: set() their text; clicked(key, the cell's top left on the screen)."""
    clicked = Signal(str, QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cells = {k: ("", None, TEXT) for k, _n, _w in CELLS}      # key -> (text, progress 0..1 or None, colour)
        self.hidden = set()
        self.shown = []             # [(key, QRect)] as laid out now
        self.room = 10 ** 6         # px the cells may take
        self.hover = None
        self.paints = 0
        self.setMouseTracking(True)
        # (a width asked for, not a fixed one: the cells never keep the window from being made narrower)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.wide = 0
        self._lay_out()

    def _metrics(self):
        f = self.font()
        f.setPixelSize(12)
        return f, QFontMetrics(f)

    def cell_width(self, key):
        sample = tr(next(w for k, _n, w in CELLS if k == key))
        return self._metrics()[1].horizontalAdvance(sample) + 2 * PAD

    def _lay_out(self):
        keys = [k for k, _n, _w in CELLS if k not in self.hidden]
        widths = {k: self.cell_width(k) for k in keys}
        total = sum(widths.values())
        for k in DROP_ORDER:
            if total <= self.room:
                break
            if k in widths:
                total -= widths.pop(k)
                keys.remove(k)
        h = self._metrics()[1].height() + 6
        x, self.shown = 0, []
        for k in keys:
            self.shown.append((k, QRect(x, 0, widths[k], h)))
            x += widths[k]
        self.wide = x
        self.setFixedHeight(h)
        self.setMaximumWidth(x)
        self.updateGeometry()
        self.update()

    def set_room(self, px):
        if px != self.room:
            self.room = px
            self._lay_out()

    def set_hidden(self, hidden):
        self.hidden = set(hidden)
        self._lay_out()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() in (QEvent.FontChange, QEvent.StyleChange) and hasattr(self, "room"):
            self._lay_out()

    def sizeHint(self):
        return QSize(self.wide, self.height())

    def minimumSizeHint(self):
        return QSize(0, self.height())

    def rect_of(self, key):
        return next((r for k, r in self.shown if k == key), None)

    def key_at(self, pos):
        return next((k for k, r in self.shown if r.contains(pos)), None)

    def text(self, key):
        return self.cells[key][0]

    def set(self, key, text, progress=None, colour=TEXT):
        if progress is not None:
            progress = round(min(max(progress, 0.0), 1.0), 3)
        new = (text, progress, colour)
        if self.cells[key] != new:
            self.cells[key] = new
            r = self.rect_of(key)
            if r is not None:
                self.update(r)

    def paintEvent(self, e):
        self.paints += 1
        font, fm = self._metrics()
        p = QPainter(self)
        p.setFont(font)
        for key, r in self.shown:
            if not r.intersects(e.rect()):
                continue
            text, progress, colour = self.cells[key]
            if key == self.hover:
                p.fillRect(r, QColor(255, 255, 255, 26))
            p.fillRect(QRect(r.x(), r.y() + 3, 1, r.height() - 6), QColor("#333336"))
            p.setPen(QColor(colour))
            p.drawText(r.adjusted(PAD, 0, -PAD, 0), Qt.AlignCenter, fm.elidedText(text, Qt.ElideRight, r.width() - 2 * PAD))
            if progress is not None:
                under = QRect(r.x() + PAD, r.bottom() - 2, r.width() - 2 * PAD, 2)
                p.fillRect(under, QColor("#333336"))
                p.fillRect(QRect(under.x(), under.y(), round(under.width() * progress), 2), QColor(look.ACCENT))
        p.end()

    def _hover(self, key):
        if key != self.hover:
            for k in (self.hover, key):
                r = self.rect_of(k)
                if r is not None:
                    self.update(r)
            self.hover = key

    def mouseMoveEvent(self, e):
        self._hover(self.key_at(e.position().toPoint()))

    def leaveEvent(self, _e):
        self._hover(None)

    def mousePressEvent(self, e):
        key = self.key_at(e.position().toPoint())
        if e.button() == Qt.LeftButton and key is not None:
            self.clicked.emit(key, self.mapToGlobal(self.rect_of(key).topLeft()))
            e.accept()
        else:
            e.ignore()


class StatusBar(QObject):
    """Fills the main window's status bar. win: MainWindow (its player must be there already)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.bar = win.statusBar()
        self.bar.setSizeGripEnabled(False)
        self.strip = StatusStrip(self.bar)
        self.bar.addPermanentWidget(self.strip)
        self.strip.set_hidden(load_hidden(win.settings()))
        self.strip.clicked.connect(self.open_menu)
        self.bar.setContextMenuPolicy(Qt.CustomContextMenu)         # (a right click on a cell comes here too)
        self.bar.customContextMenuRequested.connect(lambda at: self.popup(self.visibility_menu(), self.bar.mapToGlobal(at)))
        self.bar.installEventFilter(self)
        # (Qt paints only the message's own room again, from 6 px in: with coloured font smoothing (LCD) the first letter reaches a
        # pixel further left, and that pixel stayed when the message went)
        self.bar.messageChanged.connect(lambda _text: self.bar.update(0, 0, PAD, self.bar.height()))
        self.tasks = {}             # key -> (label, fraction or None): work the window itself tells of (importing)
        self.compiling = {}         # thread id -> the filter whose shader it compiles now
        self.memory = None
        self._memory_at = 0.0
        self._memory_thread = None
        self.folder = None              # (the folders measured, their size in bytes)
        self._folder_at = 0.0
        self._folder_thread = None
        self.menu = None
        fx.compile_listeners.append(self._compile)
        self.timer = QTimer(self, interval=POLL_MS)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self._fit()
        self.refresh()

    def close(self):
        self.timer.stop()
        if self._compile in fx.compile_listeners:
            fx.compile_listeners.remove(self._compile)

    # -- background work ----------------------------------------------------------------------------------
    def task(self, key, label, fraction=None):
        self.tasks[key] = (label, fraction)

    def task_done(self, key):
        self.tasks.pop(key, None)
        self.refresh()

    def _compile(self, name, finished):
        """fx.compile_listeners: on whatever thread compiles; only a note is made."""
        if finished:
            self.compiling.pop(threading.get_ident(), None)
        else:
            self.compiling[threading.get_ident()] = name

    def jobs(self):
        """[(text, fraction or None)] of the work going on, the most telling first."""
        out = []

        def add(label, fraction):
            out.append((label if fraction is None else f"{label} {fraction:.0%}", fraction))

        for label, fraction in list(self.tasks.values()):
            add(label, fraction)
        meter = self.win.sound_meter
        if meter.running:
            add(tr("分析聲音"), meter.progress)
        names = list(self.compiling.values())
        if names:
            add(tr("編譯 shader：{name}").format(name=names[0]), None)
        n = proxies.pending()
        if n:
            add(tr("製作代理檔（剩 {n} 個）").format(n=n), None)
        worker = self.win.player.worker
        mixer = getattr(worker, "mixer", None)
        n = mixer.pending() if mixer is not None else 0
        if n:
            add(tr("讀取聲音（剩 {n} 個）").format(n=n), None)
        filling = worker.filling
        if filling is not None:
            frame, done, total = filling
            out.append((tr("預先畫格 第 {n} 格").format(n=frame), done / total if total else None))
        warm = getattr(self.win, "prewarm", None)
        progress = warm.progress() if warm is not None else None
        if progress is not None:
            done, total = progress
            add(tr("預熱 shader"), done / total)
        return out

    # -- the cells ----------------------------------------------------------------------------------------
    def _look_at_memory(self):
        now = time.monotonic()
        if now - self._memory_at < MEMORY_S or (self._memory_thread is not None and self._memory_thread.is_alive()):
            return
        self._memory_at = now

        def look_():
            self.memory = sysmem.used()

        self._memory_thread = threading.Thread(target=look_, daemon=True)
        self._memory_thread.start()

    def _look_at_folder(self, dirs):
        now = time.monotonic()
        if self._folder_thread is not None and self._folder_thread.is_alive():
            return
        if self.folder is not None and self.folder[0] == dirs and now - self._folder_at < FOLDER_S:
            return
        self._folder_at = now

        def look_():
            self.folder = (dirs, sum(workspace.folder_size(d) for d in dirs))

        self._folder_thread = threading.Thread(target=look_, daemon=True)
        self._folder_thread.start()

    def folder_changed(self):
        """The cache folder was just emptied: measured again at once."""
        self.folder = None
        self.refresh()

    def folder_size(self):
        """The open project's cache folders in bytes, as last measured (None: no project, or not measured yet)."""
        if self.win.proj is None or self.folder is None:
            return None
        return self.folder[1] if self.folder[0] == self.win.project_cache_dirs() else None

    def target_fps(self, playing):
        """Pictures a second playing is meant to show: the project's rate, times 播放速度 while playing."""
        worker = self.win.player.worker
        base = worker._play_fps() if worker.view else (self.win.proj or {}).get("fps", 30.0)
        return base * worker.rate if playing else base

    def refresh(self):
        strip, win = self.strip, self.win
        worker = win.player.worker
        jobs = self.jobs()
        if jobs:
            text, fraction = jobs[0]
            more = f" ＋{len(jobs) - 1}" if len(jobs) > 1 else ""
            strip.set("jobs", text + more, fraction, BRIGHT)
        else:
            strip.set("jobs", "")
        stat = worker.stat
        if worker.locked:
            strip.set("frame", tr("預覽已鎖定"), colour=WARN)
        else:
            strip.set("frame", frame_text(stat))
        if win.proj is None:
            strip.set("fps", "— fps", colour=DIM)
        else:
            playing = bool(win.playing)
            text, slow = fps_text(playing, worker.real_fps, self.target_fps(playing))
            strip.set("fps", text, colour=WARN if slow else TEXT)
        name = win.quality_box.currentText()
        strip.set("quality", name if stat is None else f"{name} · {stat.w}×{stat.h}")
        strip.set("renderer", ("GPU" if (stat.gpu if stat is not None else gpu.enabled) else "CPU"))
        if "memory" not in strip.hidden:
            self._look_at_memory()
        strip.set("memory", tr("記憶體 —") if self.memory is None else tr("記憶體 {size}").format(size=sysmem.gb(self.memory)))
        if worker.cache_on and not worker.exporting:
            strip.set("cache", tr("快取 {used} / {limit}").format(used=sysmem.gb(worker.cache.bytes), limit=sysmem.gb(worker.cache.limit)))
        else:
            strip.set("cache", tr("快取 匯出中停用") if worker.exporting else tr("快取 關閉"), colour=DIM)
        if "folder" not in strip.hidden and win.proj is not None:
            self._look_at_folder(win.project_cache_dirs())
        size = self.folder_size()
        strip.set("folder", tr("快取資料夾 —") if size is None else tr("快取資料夾 {size}").format(size=workspace.show_size(size)))

    def _fit(self):
        self.strip.set_room(max(0, self.bar.width() - MESSAGE_MIN))

    def eventFilter(self, obj, e):
        if obj is self.bar and e.type() == QEvent.Resize:
            self._fit()
        return False

    # -- menus --------------------------------------------------------------------------------------------
    def popup(self, menu, at, above=False):
        if self.menu is not None:
            self.menu.deleteLater()
        self.menu = menu
        menu.popup(at - QPoint(0, menu.sizeHint().height()) if above else at)

    def open_menu(self, key, at):
        self.popup(self.menu_for(key), at, above=True)

    def visibility_menu(self):
        m = QMenu(self.win)
        title = m.addAction(tr("顯示的格子"))
        title.setEnabled(False)
        for key, name, _w in CELLS:
            a = m.addAction(tr(name))
            a.setCheckable(True)
            a.setChecked(key not in self.strip.hidden)
            a.toggled.connect(lambda on, k=key: self.show_cell(k, on))
        return m

    def show_cell(self, key, on):
        hidden = set(self.strip.hidden)
        hidden.discard(key) if on else hidden.add(key)
        self.strip.set_hidden(hidden)
        save_hidden(self.win.settings(), hidden)
        self.refresh()

    def menu_for(self, key):
        m = QMenu(self.win)
        getattr(self, f"_menu_{key}")(m)
        return m

    @staticmethod
    def _add(menu, text, fn=None, checked=None, enabled=True, key=None):
        a = shortcuts.hint(menu.addAction(text), key)      # (key: the command that does the same)
        if checked is not None:
            a.setCheckable(True)
            a.setChecked(checked)
        if fn is not None:
            a.triggered.connect(lambda on=False, f=fn: f(on))
        a.setEnabled(enabled and fn is not None)
        return a

    def _menu_jobs(self, m):
        jobs = self.jobs()
        for text, _f in jobs:
            self._add(m, text)
        if not jobs:
            self._add(m, tr("目前沒有背景工作"))

    def _menu_frame(self, m):
        worker = self.win.player.worker
        self._add(m, tr("重新計算目前這一格"), lambda _on: worker.recompute_frame(),
                  enabled=self.win.proj is not None and not self.win.playing)
        m.addSeparator()
        recent = worker.recent
        if recent is None:
            self._add(m, tr("還沒有重新計算過的格"))
        else:
            n, mean, worst = recent
            self._add(m, tr("最近 {n} 格平均 {time}").format(n=n, time=frame_time(mean)))
            self._add(m, tr("最近 {n} 格最慢 {time}").format(n=n, time=frame_time(worst)))

    def _menu_fps(self, m):
        from .player import RATES
        self._add(m, tr("播放速度"))
        for r in RATES:
            self._add(m, f"{r:g}×", lambda _on, r=r: self.win.set_play_rate(r), checked=self.win.player.worker.rate == r)

    def _menu_quality(self, m):
        box = self.win.quality_box
        for i in range(box.count()):
            self._add(m, box.itemText(i), lambda _on, i=i: box.setCurrentIndex(i), checked=box.currentIndex() == i)

    def _menu_renderer(self, m):
        self._add(m, tr("GPU 加速"), self.set_gpu, checked=gpu.enabled)
        m.addSeparator()
        self._add(m, tr("開啟設定…"), lambda _on: self.win.open_settings(), key="file.settings")

    def set_gpu(self, on):
        """設定 > GPU 加速, from here: the picture is drawn again with it."""
        gpu.enabled = bool(on)
        self.win.settings().setValue("gpu", bool(on))
        if self.win.proj is not None and not self.win.playing:
            self.win.seek(self.win.pos)

    def _menu_memory(self, m):
        self._add(m, tr("清除專案緩存…"), lambda _on: self.win.clear_project_cache(), enabled=self.win.proj is not None,
                  key="file.clear_cache")
        m.addSeparator()
        self._add(m, tr("開啟設定…"), lambda _on: self.win.open_settings(), key="file.settings")

    def _menu_folder(self, m):
        self._add(m, tr("清除專案緩存…"), lambda _on: self.win.clear_project_cache(), enabled=self.win.proj is not None,
                  key="file.clear_cache")
        self._add(m, tr("開啟快取資料夾"), lambda _on: self.win.open_cache_folder(), enabled=self.win.proj is not None)
        m.addSeparator()
        self._add(m, tr("開啟設定…"), lambda _on: self.win.open_settings(), key="file.settings")

    def _menu_cache(self, m):
        v = self.win.ram_cache_settings()
        self._add(m, tr("清除預覽快取"), lambda _on: self.win.player.worker.clear_cache())
        m.addSeparator()
        self._add(m, tr("啟用 RAM 預覽快取"), lambda on: self.set_ram("ram_cache", on), checked=v["ram_cache"])
        self._add(m, tr("停下時預先畫格"), lambda on: self.set_ram("ram_idle", on), checked=v["ram_idle"], enabled=v["ram_cache"])
        self._add(m, tr("畫得慢的也存到硬碟"), lambda on: self.set_ram("disk_cache", on), checked=v["disk_cache"], enabled=v["ram_cache"])
        m.addSeparator()
        self._add(m, tr("上限（系統記憶體）"))
        for share in sorted(set(SHARES) | {v["ram_share"]}):
            self._add(m, f"{share}%", lambda _on, s=share: self.set_ram("ram_share", s),
                      checked=v["ram_share"] == share, enabled=v["ram_cache"])

    def set_ram(self, name, value):
        self.win.settings().setValue(name, value)
        self.win.apply_ram_cache()
