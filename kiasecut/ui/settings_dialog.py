"""Settings, a category list on the left and the page of that category on the right (PAGES: one entry
each - a new category is a function with @page(key, title) that returns its widget). The KiaseCut root folder (where the Library, projects, autosaves, layouts and tools
go unless set apart), where the Library lives, the default place for new projects, autosave (how
often, how many are kept, where), where project caches go, GPU acceleration, a check that the
filter engine works on this computer, the questions answered for good (不再詢問, ask.py), and the downloads (downloads.py)."""
import os
import sys
import threading
import weakref

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import formats, fx, gpu, gpuinfo, gpuselect, i18n, library, workspace
from ..i18n import N_, tr
from . import ask, habits, inertia

CACHE_CHOICES = ((workspace.CACHE_DEFAULT, N_("預設（使用者的緩存資料夾）")),
                 (workspace.CACHE_PROJECT, N_("專案內")),
                 (workspace.CACHE_CUSTOM, N_("專案外（自訂資料夾）")))


SETTINGS = ("KiaseCut", "KiaseCut")
PAGES = []                                   # (key, title, icon name or None, builder(dialog) -> QWidget), in the order shown


def page(key, title, icon=None):
    """Register a settings category: the builder gets the dialog (its constructor values are in dialog.init) and
    returns the page's widget; the widgets it makes are attributes of the dialog, read by values()."""
    def add(builder):
        PAGES.append((key, title, icon, builder))
        return builder
    return add


def _store():
    return QSettings(*SETTINGS)


def _note(text=""):
    label = QLabel(text)
    label.setStyleSheet("color: #9a9aa0;")
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return label



def _check(text):
    """A check box whose text wraps (QCheckBox cannot): (the box, the widget to put in the form). The text is a label
    beside the box that toggles it, so a long line stays inside the page on a narrow screen."""
    box = QCheckBox()
    label = QLabel(text)
    label.setWordWrap(True)
    label.mousePressEvent = lambda _e: box.isEnabled() and box.toggle()
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(box, 0, Qt.AlignVCenter)
    lay.addWidget(label, 1)
    box.row = row
    return box, row


def _form():
    form = QFormLayout()
    form.setRowWrapPolicy(QFormLayout.WrapLongRows)      # (labels go above the fields on a narrow screen)
    form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)    # (a note, which is Expanding, takes the page's width; the spin boxes stay as they are)
    return form


def _in_root(root, name=""):
    """The folder name in the root folder (or that one itself), as it is written in a field."""
    root = library.slash(root.strip()).rstrip("/")
    return f"{root}/{name}" if name or not root or root.endswith(":") else root          # (K:/ - K: alone is another folder)


def _path_row(dlg, edit, title):
    row = QHBoxLayout()
    browse = QPushButton(tr("瀏覽…"))
    browse.clicked.connect(lambda: dlg._browse(edit, title))
    row.addWidget(edit, 1)
    row.addWidget(browse)
    return row, browse


def _habit_combo(dlg, key):
    """A 選單 of habits.CHOICES[key] (the default marked), kept in dlg.habit_boxes."""
    box = QComboBox()
    for i, (value, text) in enumerate(habits.CHOICES[key]):
        box.addItem(tr(text) + (tr("（預設）") if i == 0 else ""), value)
    box.setCurrentIndex(max(0, box.findData(habits.state[key])))
    dlg.habit_boxes[key] = box
    setattr(dlg, "habit_" + key, box)                # (the wiki's [[set:page/habit_key|..]] links)
    return box


def _habit_number(dlg, key, suffix, decimals=0):
    """A number box of habits.NUMBERS[key], kept in dlg.habit_boxes."""
    default, lo, hi = habits.NUMBERS[key]
    box = QDoubleSpinBox() if decimals else QSpinBox()
    if decimals:
        box.setDecimals(decimals)
        box.setSingleStep(0.5)
    box.setRange(lo, hi)
    box.setSuffix(suffix)
    box.setValue(habits.state[key])
    dlg.habit_boxes[key] = box
    setattr(dlg, "habit_" + key, box)
    return box


@page("general", N_("一般"))
def _general(dlg):
    init = dlg.init
    form = _form()
    dlg.language = QComboBox()
    for code, name in i18n.LANGUAGES.items():
        dlg.language.addItem(name, code)
    dlg.language.setCurrentIndex(max(0, dlg.language.findData(init["language"])))
    form.addRow("語言 / Language", dlg.language)
    form.addRow("", _note("重新開啟程式後生效。英文翻譯還在進行中。 / "
                          "Takes effect after a restart. English is still in progress."))

    dlg.ui_scale = QSpinBox()
    dlg.ui_scale.setRange(50, 300)
    dlg.ui_scale.setSingleStep(10)
    dlg.ui_scale.setSuffix(" %")
    dlg.ui_scale.setValue(init["ui_scale"])
    dlg.ui_scale_was = init["ui_scale"]
    form.addRow(tr("界面縮放"), dlg.ui_scale)
    dlg.ui_scale_note = _note(tr("整個界面（文字、按鈕、間距）一起放大縮小；重新開啟程式後生效。"))
    form.addRow("", dlg.ui_scale_note)

    dlg.menu_anim, menu_anim_row = _check(tr("選單展開 / 收起的動畫（關掉後選單直接出現，最穩定）"))
    dlg.menu_anim.setChecked(init["menu_anim"])
    form.addRow("", menu_anim_row)

    form.addRow(tr("開啟程式時"), _habit_combo(dlg, "start"))
    form.addRow(tr("時間顯示格式"), _habit_combo(dlg, "time_format"))
    form.addRow("", _note(tr("時間線的尺規照舊；時基是 BPM 時仍然顯示小節.拍.格。")))

    dlg.splash_extra = QSpinBox()
    dlg.splash_extra.setRange(0, 10)
    dlg.splash_extra.setSuffix(tr(" 秒"))
    dlg.splash_extra.setValue(init["splash_extra"])
    form.addRow(tr("多欣賞幾秒"), dlg.splash_extra)
    form.addRow("", _note(tr("Kilo 覺得他做的東西很好看，所以多了這種拿來自肥的設定，很爽。因為 Arch 開 KiaseCut 不知道為什麼特別快。")))
    form.addRow("", _note(tr("當然，在這段時間裡面，按下任何按鍵或者滑鼠按一下，就會直接把 app 開起來。")))

    dlg.inertia_mode = QComboBox()
    dlg.inertia_mode.addItem(tr("全局：全部用同一個值"), False)
    dlg.inertia_mode.addItem(tr("分開設定：每一種各自設定"), True)
    dlg.inertia_mode.setCurrentIndex(int(inertia.state["separate"]))
    form.addRow(tr("慣性設定"), dlg.inertia_mode)
    dlg.inertia_all = dlg._percent(inertia.state["all"])
    form.addRow(tr("　全局"), dlg.inertia_all)
    dlg.inertia_each = {}
    for key, name in inertia.CHANNELS:
        dlg.inertia_each[key] = dlg._percent(inertia.state[key])
        form.addRow("　" + tr(name), dlg.inertia_each[key])
    form.addRow("", _note(tr("滾輪捲動、縮放和中鍵拖曳放開後會滑一小段。100% 是預設，0% 是不要慣性（直接到位），越大滑得越久。")))
    dlg.inertia_mode.currentIndexChanged.connect(dlg._inertia_changed)
    dlg._inertia_changed()

    return form


@page("folders", N_("資料夾與儲存"))
def _folders(dlg):
    init = dlg.init
    form = _form()
    dlg.root = QLineEdit(init["root_dir"])
    row, _ = _path_row(dlg, dlg.root, tr("選擇 KiaseCut 根資料夾"))
    form.addRow(tr("根資料夾"), row)
    dlg.root.textChanged.connect(dlg._root_changed)
    dlg.root.editingFinished.connect(dlg._root_settled)

    dlg.library = QLineEdit(init["library_dir"])
    row, _ = _path_row(dlg, dlg.library, tr("選擇 Library 資料夾"))
    form.addRow(tr("Library 位置"), row)
    row = QHBoxLayout()
    reset = QPushButton(tr("恢復預設位置"))
    reset.clicked.connect(lambda: dlg.library.setText(init["default_library"]))
    show = QPushButton(tr("開啟資料夾"))
    show.clicked.connect(dlg._show_library)
    row.addWidget(reset)
    row.addWidget(show)
    row.addStretch(1)
    form.addRow("", row)
    dlg.copy = QCheckBox(tr("把目前 Library 的內容複製到新位置"))
    dlg.copy.setChecked(True)
    form.addRow("", dlg.copy)

    dlg.projects = QLineEdit(init["project_dir"])
    row, _ = _path_row(dlg, dlg.projects, tr("新專案預設的存放位置"))
    form.addRow(tr("新專案預設位置"), row)

    dlg.autosave = QSpinBox()
    dlg.autosave.setRange(1, 60)
    dlg.autosave.setValue(init["autosave_min"])
    dlg.autosave.setSuffix(tr(" 分鐘"))
    form.addRow(tr("自動存檔間隔"), dlg.autosave)
    row = QHBoxLayout()
    dlg.autosave_limit = QSpinBox()
    dlg.autosave_limit.setRange(1, 999)
    dlg.autosave_limit.setValue(init["autosave_limit"])
    dlg.autosave_limit.setSuffix(tr(" 個檔案"))
    show = QPushButton(tr("開啟資料夾"))
    autosave_dir = init["autosave_dir"]
    show.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(autosave_dir))
                         if os.path.isdir(autosave_dir) else None)
    row.addWidget(dlg.autosave_limit)
    row.addWidget(show)
    row.addStretch(1)
    form.addRow(tr("自動存檔上限"), row)
    dlg.autosave_dir = QLineEdit(init["autosave_custom"])
    dlg.autosave_dir.setPlaceholderText(tr("根資料夾裡的 auto-save"))
    row, _ = _path_row(dlg, dlg.autosave_dir, tr("選擇放自動存檔的資料夾"))
    form.addRow(tr("自動存檔位置"), row)
    form.addRow("", _note(tr("換位置在下次開啟程式時生效。")))

    row = QHBoxLayout()
    dlg.cache_mode = QComboBox()
    for mode, text in CACHE_CHOICES:
        dlg.cache_mode.addItem(tr(text), mode)
    dlg.cache_mode.setCurrentIndex(max(0, dlg.cache_mode.findData(init["cache_mode"])))
    dlg.cache_custom = QLineEdit(init["cache_custom"])
    dlg.cache_custom.setPlaceholderText(tr("選擇放緩存的資料夾"))
    dlg.cache_browse = QPushButton(tr("瀏覽…"))
    dlg.cache_browse.clicked.connect(lambda: dlg._browse(dlg.cache_custom, tr("選擇放緩存的資料夾")))
    row.addWidget(dlg.cache_mode)
    row.addWidget(dlg.cache_custom, 1)
    row.addWidget(dlg.cache_browse)
    form.addRow(tr("緩存位置"), row)
    dlg.default_cache = init["default_cache"]
    dlg.cache_note = _note()
    form.addRow("", dlg.cache_note)
    dlg.cache_limit = QSpinBox()
    dlg.cache_limit.setRange(0, 9999)
    dlg.cache_limit.setSuffix(" GB")
    dlg.cache_limit.setSpecialValueText(tr("不限制"))
    dlg.cache_limit.setValue(int(init["cache_limit"]))
    form.addRow(tr("緩存大小上限"), dlg.cache_limit)
    dlg.cache_mode.currentIndexChanged.connect(dlg._cache_changed)
    dlg.cache_custom.textChanged.connect(dlg._cache_changed)
    return form


@page("project", N_("專案與匯出"))
def _project(dlg):
    from .project_dialogs import FpsChoice, PRESETS
    init = dlg.init
    form = _form()
    dlg.new_preset = QComboBox()
    for label, w, h in PRESETS:
        dlg.new_preset.addItem(tr(label), (w, h))
    dlg.new_preset.addItem(tr("自訂…"), None)
    form.addRow(tr("新專案的解析度"), dlg.new_preset)
    dlg.new_custom = QWidget()
    row = QHBoxLayout(dlg.new_custom)
    row.setContentsMargins(0, 0, 0, 0)
    dlg.new_width, dlg.new_height = QSpinBox(), QSpinBox()
    for box, v in ((dlg.new_width, init["new_size"][0]), (dlg.new_height, init["new_size"][1])):
        box.setRange(16, 16384)
        box.setSingleStep(2)
        box.setValue(v)
    row.addWidget(dlg.new_width)
    row.addWidget(QLabel("×"))
    row.addWidget(dlg.new_height)
    row.addWidget(QLabel(tr("像素")))
    row.addStretch(1)
    form.addRow(tr("自訂大小"), dlg.new_custom)
    dlg.new_custom_label = form.labelForField(dlg.new_custom)
    at = next((i for i, (_l, w, h) in enumerate(PRESETS) if (w, h) == tuple(init["new_size"])), len(PRESETS))
    dlg.new_preset.setCurrentIndex(at)
    dlg.new_preset.currentIndexChanged.connect(dlg._new_size_changed)
    dlg._new_size_changed()
    dlg.new_fps = FpsChoice(init["new_fps"])
    form.addRow(tr("新專案的影格率"), dlg.new_fps)

    dlg.export_dir = QLineEdit(init["export_dir"])
    dlg.export_dir.setPlaceholderText(tr("專案資料夾裡的 Exports"))
    row, _ = _path_row(dlg, dlg.export_dir, tr("選擇匯出的預設資料夾"))
    form.addRow(tr("匯出預設位置"), row)
    return form


@page("edit", N_("編輯"))
def _edit(dlg):
    form = _form()
    dlg.snap_default, row = _check(tr("開啟程式時，自動吸附是開的"))
    dlg.snap_default.setChecked(dlg.init["snap_on"])
    form.addRow("", row)
    box, row = _check(tr("開啟程式時，跟隨播放頭是開的"))
    box.setChecked(bool(habits.state["follow"]))
    dlg.habit_boxes["follow"] = dlg.habit_follow = box
    form.addRow("", row)
    form.addRow(tr("圖片的預設長度"), _habit_number(dlg, "still_s", tr(" 秒"), 1))
    form.addRow("", _note(tr("也是形狀、路徑和靜態片段的。")))
    form.addRow(tr("文字的預設長度"), _habit_number(dlg, "text_s", tr(" 秒"), 1))
    form.addRow(tr("復原步數上限"), _habit_number(dlg, "undo_limit", tr(" 步")))
    form.addRow("", _note(tr("每一步存一份整個專案，步數多、專案大時很佔記憶體。")))
    return form


@page("habits", N_("使用習慣"))
def _habits(dlg):
    from .zoom_preview import ZoomPreview
    form = _form()
    dlg.zoom_anchor = QComboBox()
    for value, text in habits.ZOOM_ANCHORS:
        dlg.zoom_anchor.addItem(tr(text) + (tr("（預設）") if value == habits.POINTER else ""), value)
    dlg.zoom_anchor.setCurrentIndex(max(0, dlg.zoom_anchor.findData(habits.state["zoom_anchor"])))
    form.addRow(tr("時間線縮放的中心"), dlg.zoom_anchor)
    dlg.zoom_at = QSpinBox()
    dlg.zoom_at.setRange(0, 100)
    dlg.zoom_at.setSuffix(" %")
    dlg.zoom_at.setValue(habits.state["zoom_at"])
    form.addRow(tr("　固定在"), dlg.zoom_at)
    form.addRow("", _note(tr("Ctrl+滾輪、觸控板縮放和 Ctrl+中鍵拖曳都會照這裡。播放頭不在畫面上時改跟著滑鼠游標。0% 是軌道區的最左邊：影片開頭在畫面上時，縮放時它不會跑掉。")))
    dlg.zoom_preview = ZoomPreview()
    form.addRow(dlg.zoom_preview)                   # (the page's whole width)

    def changed():
        fixed = dlg.zoom_anchor.currentData() == habits.FIXED
        dlg.zoom_at.setEnabled(fixed)
        dlg.zoom_preview.set_mode(dlg.zoom_anchor.currentData(), dlg.zoom_at.value())
    dlg.zoom_anchor.currentIndexChanged.connect(changed)
    dlg.zoom_at.valueChanged.connect(changed)
    dlg.zoom_preview.atChanged.connect(dlg.zoom_at.setValue)
    changed()

    dlg.habit_boxes["hscroll"], row = _check(tr("軌道下方顯示橫向捲軸"))
    dlg.habit_boxes["hscroll"].setChecked(bool(habits.state["hscroll"]))
    dlg.habit_boxes["hscroll"].toggled.connect(dlg.zoom_preview.set_hscroll)
    dlg.zoom_preview.set_hscroll(dlg.habit_boxes["hscroll"].isChecked())
    form.addRow(tr("時間線"), row)
    dlg.habit_boxes["scrub_sound"], row = _check(tr("拖動播放頭時播放聲音"))
    dlg.habit_boxes["scrub_sound"].setChecked(bool(habits.state["scrub_sound"]))
    form.addRow("", row)
    for key, label, note in (
            ("delete", N_("按 Delete 刪除片段"), N_("Shift+Delete 是另一種。")),
            ("add_at", N_("從清單加入片段（雙擊、加到播放頭）"), None),
            ("after_add", N_("加入片段後播放頭"), N_("從清單加入或拖放到時間線、預覽上時。")),
            ("empty_click", N_("點軌道的空白處"), None),
            ("count_in", N_("錄音前倒數"), None)):
        form.addRow(tr(label), _habit_combo(dlg, key))
        if note:
            form.addRow("", _note(tr(note)))
    form.addRow(tr("拖曳數字改一格要移動"), _habit_number(dlg, "drag_px", tr(" 像素")))
    form.addRow("", _note(tr("節點的欄位也是。越大越好調得細。")))
    form.addRow(tr("移動路線前後各"), _habit_number(dlg, "trail_s", tr(" 秒"), 1))
    return form


@page("shortcuts", N_("快速鍵"))
def _shortcuts(dlg):
    from .shortcut_editor import ShortcutEditor
    dlg.shortcut_editor = ShortcutEditor(dlg.init["root_dir"], _store())
    lay = QVBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(dlg.shortcut_editor)
    return lay


@page("mouse", N_("按鍵行為"))
def _mouse(dlg):
    from .mouse_editor import MouseEditor
    dlg.mouse_editor = MouseEditor(dlg.init["root_dir"], _store(), **(dlg.init["mouse_options"] or {}))    # (KiaseDesign's: prefs.dialog)
    lay = QVBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(dlg.mouse_editor)
    return lay


@page("theme", N_("主題"))
def _theme(dlg):
    from .theme_editor import ThemeEditor
    dlg.theme_editor = ThemeEditor(dlg.init["root_dir"], _store())
    lay = QVBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(dlg.theme_editor)
    return lay


@page("questions", N_("詢問"))
def _questions(dlg):
    form = _form()
    form.addRow("", _note(tr("未儲存的修改、永久刪除這類問題一定會問。")))
    dlg.question_boxes = {}
    for key, name in ask.QUESTIONS.items():
        box = QComboBox()
        for value, text in ask.ANSWERS:
            box.addItem(tr(text), value)
        box.setCurrentIndex(max(0, box.findData(ask.remembered(key))))
        dlg.question_boxes[key] = box
        form.addRow(tr(name), box)
    dlg.notice_boxes = {}
    for key, name in ask.NOTICES.items():
        box, row = _check(tr(name))
        box.setChecked(ask.notice_on(key))
        dlg.notice_boxes[key] = box
        form.addRow(tr("提醒"), row)
    reset_all = QPushButton(tr("重置所有的「不再詢問」"))
    reset_all.clicked.connect(dlg._reset_questions)
    form.addRow("", reset_all)
    return form


@page("downloads", N_("下載"))
def _downloads(dlg):
    from .downloads import DownloadsPage
    lay = QVBoxLayout()
    dlg.downloads = DownloadsPage()
    lay.addWidget(dlg.downloads)
    lay.addStretch(1)
    return lay


@page("system", N_("系統"))
def _system(dlg):
    init = dlg.init
    form = _form()
    dlg.gpu = QCheckBox(tr("使用 GPU 加速"))
    dlg.gpu.setChecked(init["use_gpu"])
    dlg.gpu_note = QLabel(gpu.describe())
    dlg.gpu_note.setStyleSheet("color: #9a9aa0;")
    dlg.gpu_note.setWordWrap(True)
    dlg.gpu_note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    dlg.gpu.toggled.connect(dlg._gpu_toggled)
    form.addRow(tr("GPU 加速"), dlg.gpu)
    form.addRow("", dlg.gpu_note)
    dlg.gpu_used = QLabel("")
    dlg.gpu_used.setTextFormat(Qt.PlainText)
    dlg.gpu_used.setWordWrap(True)
    dlg.gpu_used.setTextInteractionFlags(Qt.TextSelectableByMouse)
    dlg.gpu_warning = QLabel("")
    dlg.gpu_warning.setWordWrap(True)
    dlg.gpu_warning.setStyleSheet("color: #e0a050;")
    form.addRow(tr("正在使用"), dlg.gpu_used)
    form.addRow("", dlg.gpu_warning)
    dlg._refresh_gpu_used()
    row = QHBoxLayout()
    dlg.adapter = QComboBox()
    dlg.adapter.addItem(tr("自動"), "")
    dlg.adapter.setToolTip(tr("重新開啟後生效"))
    dlg.adapter_saved = str(_store().value(gpuselect.SETTING, "") or "")
    dlg.adapters = None
    dlg.adapter_note = _note()
    row.addWidget(dlg.adapter, 1)
    if sys.platform == "win32":
        dlg.adapter_apply = QPushButton(tr("套用到 Windows"))
        dlg.adapter_apply.clicked.connect(dlg._apply_windows_gpu)
        row.addWidget(dlg.adapter_apply)
    form.addRow(tr("顯卡"), row)
    form.addRow("", dlg.adapter_note)
    dlg._load_adapters()
    dlg.node_gl, node_gl_row = _check(tr("節點編輯器用 GPU 繪圖（重新開啟後生效）"))
    dlg.node_gl.setChecked(init["node_gl"])
    form.addRow(tr("節點編輯器"), node_gl_row)
    dlg.preview_gl, preview_gl_row = _check(tr("預覽用 GPU 繪圖（重新開啟後生效）"))
    dlg.preview_gl.setChecked(init["preview_gl"])
    form.addRow(tr("預覽"), preview_gl_row)
    dlg.timeline_gl, timeline_gl_row = _check(tr("時間線用 GPU 繪圖（片段很多時快很多；重新開啟後生效）"))
    dlg.timeline_gl.setChecked(init["timeline_gl"])
    form.addRow(tr("時間線"), timeline_gl_row)
    dlg.preview_direct, preview_direct_row = _check(tr("預覽直接顯示 GPU 的畫面（省去讀回 CPU，需要上一項；重新開啟後生效）"))
    dlg.preview_direct.setChecked(init["preview_direct"])
    form.addRow("", preview_direct_row)
    dlg.preview_proxy, preview_proxy_row = _check(tr("長影片的預覽代理檔（影片每隔幾秒才有關鍵幀時，背景做一份小的暫存檔給預覽跳轉用，拖時間軸不再卡；"
                                     "放在緩存資料夾，匯出不受影響）"))
    dlg.preview_proxy.setChecked(init["preview_proxy"])
    form.addRow("", preview_proxy_row)
    dlg.ram_cache, ram_cache_row = _check(tr("RAM 預覽快取（畫過的幀留在記憶體，再播放、拖到那裡時直接顯示；時間軸尺規下的綠線）"))
    dlg.ram_cache.setChecked(init["ram_cache"])
    form.addRow("", ram_cache_row)
    dlg.ram_idle, ram_idle_row = _check(tr("停下來時往後先畫好幀（有時間範圍選取時畫那一段）"))
    dlg.ram_idle.setChecked(init["ram_idle"])
    form.addRow("", ram_idle_row)
    dlg.disk_cache, disk_cache_row = _check(tr("畫得慢的畫面也存到硬碟（重新開啟專案時不必再畫；放在緩存資料夾）"))
    dlg.disk_cache.setChecked(init["disk_cache"])
    form.addRow("", disk_cache_row)
    row = QHBoxLayout()
    dlg.ram_share = QSpinBox()
    dlg.ram_share.setRange(5, 75)
    dlg.ram_share.setSingleStep(5)
    dlg.ram_share.setSuffix(" %")
    dlg.ram_share.setValue(int(init["ram_share"]))
    dlg.ram_size = _note()
    row.addWidget(QLabel(tr("最多用系統記憶體的")))
    row.addWidget(dlg.ram_share)
    row.addWidget(dlg.ram_size, 1)
    form.addRow("", row)
    dlg.ram_share.valueChanged.connect(dlg._ram_changed)
    dlg.ram_cache.toggled.connect(dlg._ram_changed)
    dlg._ram_changed()

    row = QHBoxLayout()
    dlg.engine = QLabel("")
    dlg.engine.setWordWrap(True)
    test = QPushButton(tr("測試"))
    test.clicked.connect(dlg._test_engine)
    row.addWidget(dlg.engine, 1)
    row.addWidget(test)
    form.addRow(tr("效果引擎"), row)
    return form


class SettingsDialog(QDialog):
    adapters_ready = Signal(list)
    applied = Signal(dict)                          # values(): 確定 or 套用 (the window uses them; the dialog wrote its own part)

    def __init__(self, parent, library_dir, default_library, project_dir, autosave_min, use_gpu=True,
                 autosave_limit=30, autosave_dir="", cache_mode=workspace.CACHE_DEFAULT, cache_custom="",
                 default_cache="", root_dir="", autosave_custom="", ui_scale=100, node_gl=True, preview_gl=True, timeline_gl=True, preview_direct=True, menu_anim=True, preview_proxy=True, splash_extra=0,
                 ram_cache=True, ram_idle=True, ram_share=25, disk_cache=True, cache_limit=10,
                 language=i18n.SOURCE, new_size=(1920, 1080), new_fps=60, export_dir="", snap_on=True, extra_pages=(), mouse_options=None):
        """mouse_options: MouseEditor's fallback / areas (another program's own 按鍵行為 page: KiaseDesign's)."""
        super().__init__(parent)
        self.pages = list(extra_pages) + PAGES           # (extra_pages: another program's own, before these - KiaseDesign's)
        self.setWindowTitle(tr("設定"))
        self.setMinimumSize(420, 320)
        self.old_library = library_dir
        self._follows = {}                               # {Library 位置, 新專案預設位置: (what it is back at the applied 根資料夾, what following it wrote last)}
        self._folders_were = {}                          # {根資料夾, Library 位置, 新專案預設位置: what was there before the last 套用}
        self.default_library = default_library
        self.init = {k: v for k, v in locals().items() if k not in ("self", "parent", "__class__")}

        self.categories = QListWidget()
        self.categories.setObjectName("settingsCategories")
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack = QStackedWidget()
        self.stack.setObjectName("settingsStack")
        self.setObjectName("settings")
        self.keys = []
        # A page is made when it is first shown (or, in the moments after the dialog opens, one at a time while the program
        # is idle, but for ON_DEMAND's): opening the settings makes only the page they open at. Anything that reads a page not
        # made yet (values(), a key of the wiki) makes the rest first (__getattr__).
        self._areas, self._built, self._building = [], set(), set()
        self._baseline = {}                              # page index -> what its fields held as it was made (or last applied)
        self.habit_boxes = {}                            # (filled by several pages: there before any of them)
        for key, title, icon_name, builder in self.pages:
            area = QScrollArea()                         # a screen too short for a page scrolls it
            area.setWidgetResizable(True)
            area.setFrameShape(QScrollArea.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self._areas.append(area)
            self.stack.addWidget(area)
            self.categories.addItem(tr(title))
            self.keys.append(key)
            if icon_name:
                from .icons import icon
                self.categories.item(self.categories.count() - 1).setIcon(icon(icon_name))
        self.categories.setFixedWidth(max(110, self.categories.sizeHintForColumn(0) + 36))
        self.categories.currentRowChanged.connect(self._show_page)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.discard)      # (取消: let go of the changes without asking)
        self.buttons.button(QDialogButtonBox.Ok).setText(tr("確定"))
        self.buttons.button(QDialogButtonBox.Cancel).setText(tr("取消"))
        self.apply_btn = self.buttons.button(QDialogButtonBox.Apply)
        self.apply_btn.setText(tr("套用"))
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.apply)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        panes = QHBoxLayout()
        panes.setSpacing(8)
        panes.addWidget(self.categories)
        panes.addWidget(self.stack, 1)
        lay.addLayout(panes, 1)
        lay.addWidget(self.buttons)

        self._build(self.keys.index("folders"))          # (the 確定 button follows its library / cache fields)
        self.library.textChanged.connect(self._library_changed)
        self._library_changed()
        self._cache_changed()
        store = _store()
        last = str(store.value("settings_page", self.keys[0]))
        self.categories.setCurrentRow(self.keys.index(last) if last in self.keys else 0)
        self._show_page(self.categories.currentRow())
        self._idle = QTimer(self, singleShot=True, interval=120)     # (the other pages, one at a time, once the dialog is up)
        self._idle.timeout.connect(self._build_next)
        self._idle.start()
        self._watch = QTimer(self, interval=250)          # (套用 is on while something differs from what was applied)
        self._watch.timeout.connect(self._update_apply)
        self._watch.start()
        screen = self.screen().availableGeometry() if self.screen() else None
        w, h = 760, 560
        saved = store.value("settings_size")
        try:
            w, h = (int(x) for x in str(saved).split("x"))
        except (TypeError, ValueError):
            pass
        if screen:
            w, h = min(w, int(screen.width() * 0.95)), min(h, int(screen.height() * 0.9))
        self.resize(max(w, 420), max(h, 320))

    # --- pages made when needed ------------------------------------------------------------------------
    def __getattr__(self, name):
        d = self.__dict__
        if "_built" in d and not name.startswith("__") and len(d["_built"]) < len(d.get("pages", PAGES)):
            self._build_all()
            if name in self.__dict__:
                return self.__dict__[name]
        raise AttributeError(name)

    def _build(self, i):
        if i in self._built or i in self._building:
            return
        self._building.add(i)
        try:
            layout = self.pages[i][3](self)
        finally:
            self._building.discard(i)
        self._built.add(i)
        layout.setContentsMargins(10, 10, 10, 10)
        body = QWidget()
        body.setLayout(layout)
        for note in body.findChildren(QLabel):           # (a wrapping text takes the page's width, not its own size hint's)
            if note.wordWrap():
                note.setSizePolicy(QSizePolicy.Expanding, note.sizePolicy().verticalPolicy())
        self._areas[i].setWidget(body)
        self._baseline[i] = self._page_state(i)

    def _build_all(self):
        for i in range(len(self.pages)):
            self._build(i)

    ON_DEMAND = ("mouse",)                               # (~0.3 s to make, some 300 widgets: when it is opened, not while idle;
                                                         # 確定 without it: mouse_editor.commit_unopened)

    def _build_next(self):
        rest = [i for i in range(len(self.pages)) if i not in self._built and self.pages[i][0] not in self.ON_DEMAND]
        if rest:
            self._build(rest[0])
            self._idle.start(0)

    def _show_page(self, row):
        if row >= 0:
            self._build(row)
            self.stack.setCurrentIndex(row)

    def pages_built(self):
        return {self.keys[i] for i in self._built}

    # --- what changed, 套用 ------------------------------------------------------------------------------
    EDITORS = ("shortcut_editor", "mouse_editor", "theme_editor")
    PENDING = object()                                   # (the graphics cards' list, not read yet)

    def _fields(self, i):
        """The fields of page i (no editor page), in the order _page_state has them."""
        kinds = (QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QCheckBox)
        return [w for w in self._areas[i].widget().findChildren(QWidget) if w is self.__dict__.get("adapter") or isinstance(w, kinds)]

    def _page_state(self, i):
        """What page i's fields hold now: every field's value, and for an editor page its sets and the one in use."""
        body = self._areas[i].widget()
        if body is None:
            return None
        editors = [self.__dict__[n] for n in self.EDITORS if n in self.__dict__ and body.isAncestorOf(self.__dict__[n])]
        if editors:
            return [(repr(e.sets), e.active) for e in editors]
        out = []
        for w in self._fields(i):
            if w is self.__dict__.get("adapter"):         # (filled later by a thread: what it holds then is not a change)
                out.append(("adapter", w.currentData() if self.adapters is not None else self.PENDING))
            elif isinstance(w, QLineEdit):
                out.append(w.text())
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                out.append(w.value())
            elif isinstance(w, QComboBox):
                out.append((w.currentIndex(), w.currentText()))
            elif isinstance(w, QCheckBox):
                out.append(w.isChecked())
        return out

    def changed(self):
        """Whether anything on the pages made so far differs from what was there as they opened (or were last applied)."""
        return any(self._page_state(i) != self._baseline.get(i) for i in self._built)

    def _update_apply(self):
        self.apply_btn.setEnabled(self.changed() and self.buttons.button(QDialogButtonBox.Ok).isEnabled())

    def _valid(self):
        new = self.library.text().strip()
        if os.path.exists(new) and not os.path.isdir(new):
            QMessageBox.warning(self, "Library", tr("這個位置是一個檔案，請選擇資料夾。"))
            return False
        cache = self.cache_custom.text().strip()
        if self.cache_mode.currentData() == workspace.CACHE_CUSTOM and os.path.exists(cache) and not os.path.isdir(cache):
            QMessageBox.warning(self, tr("緩存位置"), tr("這個位置是一個檔案，請選擇資料夾。"))
            return False
        return True

    def _commit(self):
        """Write what only the dialog writes (questions, the graphics card, the editors' sets: those of pages made), then tell
        the window (applied)."""
        for i, (key, *_rest) in enumerate(self.pages):
            if key not in self.ON_DEMAND:
                self._build(i)
        for key, box in self.question_boxes.items():
            ask.remember(key, box.currentData())
        for key, box in self.notice_boxes.items():
            ask.set_notice(key, box.isChecked())
        if self.adapter.isEnabled():
            _store().setValue(gpuselect.SETTING, self.adapter.currentData() or "")
        for name in self.EDITORS:
            if name in self.__dict__:
                self.__dict__[name].commit()
        if "mouse_editor" not in self.__dict__:          # (its page never opened: what it would write as it is, without making it)
            from . import mouse_editor
            try:
                mouse_editor.commit_unopened(self.init["root_dir"], _store())
            except OSError as exc:
                QMessageBox.warning(self, tr("按鍵行為"), str(exc))
        self.applied.emit(self.values())

    def apply(self):
        """套用: as 確定, and the dialog stays open (nothing changed since: nothing to do)."""
        if not self.changed() or not self.buttons.button(QDialogButtonBox.Ok).isEnabled() or not self._valid():
            return
        page = self.keys.index("folders")
        was = dict(zip(self._fields(page), self._baseline[page]))
        self._folders_were = {edit_: was[edit_] for edit_ in (self.root, self.library, self.projects)}
        self._commit()
        self.old_library = self.library.text().strip()   # (now the library in use)
        self._library_changed()
        for i in self._built:
            self._baseline[i] = self._page_state(i)
        self._follows.clear()
        self._update_apply()

    def library_stays(self, asked, root):
        """The folder that was applied did not become the Library after all (the user let it be, the copying failed): root still is, and
        the folders applied along with it are what they were. A field changed again since then keeps that."""
        self._library_is(asked, root, self._folders_were)

    def library_elsewhere(self, asked, root):
        """Another folder than the one that was applied became the Library (it could not be used, and the user chose root)."""
        self._library_is(asked, root, {})

    def _library_is(self, asked, root, others):
        """The Library is root and not asked; others: {field: what it goes back to}."""
        i = self.keys.index("folders")
        fields = self._fields(i)
        if not self._folders_were or library.norm(self._baseline[i][fields.index(self.library)]) != library.norm(asked):
            return
        back = {**others, self.library: root}
        untouched = [edit_ for edit_ in back if edit_.text() == self._baseline[i][fields.index(edit_)]]
        self.old_library = root
        for edit_ in untouched:                          # (根資料夾 first: the other two follow it)
            edit_.setText(back[edit_])
        for edit_ in untouched:
            edit_.setText(back[edit_])
        for edit_, text in back.items():
            self._baseline[i][fields.index(edit_)] = text
        self._follows.clear()
        self._library_changed()
        self._update_apply()

    def discard(self):
        """取消: close and let go of what was not applied."""
        super().reject()

    def reject(self):
        """Esc / the window's ✕: with changes not applied, ask whether to apply them first."""
        if self.isVisible() and self.changed():          # (a dialog not on screen has no one to ask)
            box = QMessageBox(QMessageBox.Question, tr("設定"), tr("要套用變更嗎？"), parent=self)
            yes = box.addButton(tr("套用"), QMessageBox.AcceptRole)
            no = box.addButton(tr("不套用"), QMessageBox.DestructiveRole)
            box.addButton(tr("取消"), QMessageBox.RejectRole)
            box.setDefaultButton(yes)
            box.exec()
            if box.clickedButton() is yes:
                if self.buttons.button(QDialogButtonBox.Ok).isEnabled():     # (確定 turned off - no Library, no cache folder:
                    self._accept()                                            #  nothing to apply, the dialog stays)
            elif box.clickedButton() is no:
                super().reject()
            return
        super().reject()

    def show_setting(self, key, field=""):
        """Open at the page `key` and point at its widget `field` (an attribute of the dialog: the wiki's [[set:key/field|..]]
        links): scrolled into view, focused, and a frame flashed round it."""
        if key not in self.keys:
            return
        self.categories.setCurrentRow(self.keys.index(key))
        if field.startswith("command:") and "shortcut_editor" in self.__dict__:     # (a key of the wiki: its command picked)
            try:
                self.shortcut_editor.select(field[len("command:"):])
            except KeyError:
                pass
            return
        widget = getattr(self, field, None) if field else None
        if not isinstance(widget, QWidget):
            return
        area = self.stack.currentWidget()
        if isinstance(area, QScrollArea):
            area.ensureWidgetVisible(widget, 40, 60)
        widget.setFocus(Qt.OtherFocusReason)
        parent = widget.parentWidget()
        if parent is None:
            return
        frame = QFrame(parent)
        frame.setObjectName("settingPointer")
        frame.setAttribute(Qt.WA_TransparentForMouseEvents)
        frame.setStyleSheet("#settingPointer {border: 2px solid #e8a33d; border-radius: 4px; background: transparent;}")
        frame.setGeometry(widget.geometry().adjusted(-4, -4, 4, 4))
        frame.show()
        frame.raise_()
        for i, shown in enumerate((False, True, False, True)):        # (blinks twice, then stays a while)
            QTimer.singleShot(250 * (i + 1), frame, lambda shown=shown: frame.setVisible(shown))
        QTimer.singleShot(2600, frame, frame.deleteLater)
        self.pointer = frame

    def done(self, result):
        self._idle.stop()
        self._watch.stop()
        if result != QDialog.Accepted and "theme_editor" in self.__dict__:
            self.theme_editor.revert()                   # (the colours shown while choosing)
        store = _store()
        store.setValue("settings_page", self.keys[max(0, self.categories.currentRow())])
        store.setValue("settings_size", "%dx%d" % (self.width(), self.height()))
        super().done(result)

    @staticmethod
    def _percent(value):
        box = QSpinBox()
        box.setRange(0, inertia.MAX_PERCENT)
        box.setSingleStep(10)
        box.setSuffix(" %")
        box.setValue(value)
        return box

    def _inertia_changed(self):
        separate = bool(self.inertia_mode.currentData())
        self.inertia_all.setEnabled(not separate)
        for box in self.inertia_each.values():
            box.setEnabled(separate)

    def _root_changed(self, text):
        """Library 位置 and 新專案預設位置 follow 根資料夾 where they are its own (Library; Projects or the folder itself): that of the settings
        as applied last, whatever is there while a path is being typed."""
        i = self.keys.index("folders")
        applied = self._baseline[i][self._fields(i).index(self.root)]
        if not text.strip():
            return
        for field, name in ((self.library, "Library"), (self.projects, "Projects")):
            now = field.text().strip()
            if now and self._same(now, _in_root(applied, name)) or now and field is self.projects and self._same(now, applied):
                back = now
            elif field in self._follows and self._same(now, self._follows[field][1]):
                back = self._follows[field][0]
            else:
                continue                                 # (a place of the user's own)
            to = back if self._same(text, applied) else _in_root(text, name)
            self._follows[field] = back, to
            field.setText(to)

    def _root_settled(self):
        """根資料夾 is typed or chosen (not for each letter: it looks on the disk): where projects lie in it and it has no Projects,
        new ones go beside them, as MainWindow.default_location has it."""
        text = self.root.text().strip()
        back, to = self._follows.get(self.projects, ("", ""))
        if text and to and self._same(self.projects.text(), to) and self._same(to, _in_root(text, "Projects")) \
                and not os.path.isdir(to) and workspace.has_projects(text):
            self._follows[self.projects] = back, _in_root(text)
            self.projects.setText(_in_root(text))

    @staticmethod
    def _same(a, b):
        return bool(a.strip() and b.strip()) and os.path.normcase(library.norm(a.strip())) == os.path.normcase(library.norm(b.strip()))

    def _reset_questions(self):
        ask.reset()
        for box in self.question_boxes.values():
            box.setCurrentIndex(max(0, box.findData("")))
        for box in self.notice_boxes.values():
            box.setChecked(True)
        QMessageBox.information(self, tr("詢問"), tr("之後每個問題都會再問一次。"))

    def _new_size_changed(self, *_):
        custom = self.new_preset.currentData() is None
        self.new_custom.setVisible(custom)
        self.new_custom_label.setVisible(custom)

    def _browse(self, edit, title):
        d = QFileDialog.getExistingDirectory(self, title, edit.text() or "")
        if d:
            edit.setText(d.replace("\\", "/"))
            edit.editingFinished.emit()

    def _show_library(self):
        path = self.library.text().strip()
        if os.path.isdir(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            QMessageBox.information(self, "Library", tr("這個資料夾還不存在，按確定後會建立。"))

    def _library_changed(self):
        new = library.norm(self.library.text().strip()) if self.library.text().strip() else ""
        old = library.norm(self.old_library)
        moved = bool(new) and new != old and os.path.isdir(old)
        self.copy.setVisible(moved)
        self._cache_changed()                     # (also checks the library field)

    def _cache_changed(self):
        mode = self.cache_mode.currentData()
        custom = mode == workspace.CACHE_CUSTOM
        self.cache_custom.setVisible(custom)
        self.cache_browse.setVisible(custom)
        where = {workspace.CACHE_DEFAULT: tr("放在 {default_cache}，每個專案一個資料夾。").format(default_cache=self.default_cache),
                 workspace.CACHE_PROJECT: tr("放在專案資料夾裡的 Cache，跟著專案一起搬移、複製。"),
                 workspace.CACHE_CUSTOM: tr("放在上面選的資料夾裡，每個專案一個資料夾。")}[mode]
        self.cache_note.setText(where + tr("\n換位置後舊的緩存留在原處，可以用「檔案 > 清除專案緩存」刪掉。"))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(self.library.text().strip()) and
                                                           (not custom or bool(self.cache_custom.text().strip())))

    def _gpu_toggled(self, on):
        was, gpu.enabled = gpu.enabled, on
        self.gpu_note.setText(gpu.describe())
        gpu.enabled = was                         # (applied on 確定)
        self._refresh_gpu_used()

    def _load_adapters(self):
        reason = gpuselect.unsupported_reason()
        if reason:
            self.adapter.setEnabled(False)
            self.adapter_note.setText(tr(reason))
            return
        self.adapter.setEnabled(False)
        self.adapter_note.setText(tr("正在讀取顯卡…"))
        self.adapters_ready.connect(self._adapters_found)
        dialog = weakref.ref(self)                   # (not kept by the thread: closed meanwhile, it would be let go from there)

        def ask():
            found = gpuselect.list_adapters()
            try:
                dialog().adapters_ready.emit(found)
            except (AttributeError, RuntimeError):   # (the dialog is gone)
                pass
        threading.Thread(target=ask, daemon=True).start()

    def _adapters_found(self, adapters):
        self.adapters = adapters
        try:
            self._adapter_filled(adapters)
        finally:                                         # (the card chosen as the list came in is where the page starts from)
            i = self.keys.index("system")
            base = self._baseline.get(i)
            if base is not None:
                self._baseline[i] = [("adapter", self.adapter.currentData()) if x == ("adapter", self.PENDING) else x
                                     for x in base]

    def _adapter_filled(self, adapters):
        reason = gpuselect.unsupported_reason(adapters) if adapters else tr("找不到顯卡的清單")
        for a in adapters:
            self.adapter.addItem(a["name"], a["id"])
        i = self.adapter.findData(self.adapter_saved)
        self.adapter.setCurrentIndex(max(0, i))
        if reason or not adapters:
            self.adapter.setEnabled(False)
            self.adapter_note.setText(tr(reason))
            return
        self.adapter.setEnabled(True)
        self.adapter_note.setText(tr("選了之後，按確定再重新開啟程式才生效。") if sys.platform != "win32" else
                                  tr("Windows 為每個程式各自記著用哪張顯卡：選好後按「套用到 Windows」，再重新開啟程式。"))

    def _apply_windows_gpu(self):
        level = gpuselect.windows_level(self.adapter.currentData(), self.adapters or [])
        try:
            gpuselect.set_windows_preference(level)
        except OSError as exc:
            QMessageBox.warning(self, tr("顯卡"), str(exc))
            return
        QMessageBox.information(self, tr("顯卡"), tr("已寫入 Windows 的設定，重新開啟 KiaseCut 後生效。"))

    def _refresh_gpu_used(self):
        rows, warning = gpuinfo.report(gpuinfo.seen(), formats.encoders(), self.gpu.isChecked())
        self.gpu_used.setText("\n".join(f"{k}：{v}" for k, v in rows))
        self.gpu_warning.setText(warning)
        self.gpu_warning.setVisible(bool(warning))

    def _test_engine(self):
        try:
            err = fx.check("builtin:blur")
        except Exception as exc:                 # no OpenGL at all
            err = str(exc)
        self.engine.setText(tr("可以使用") if not err else tr("無法使用：") + err)
        gpuinfo.probe()
        self._refresh_gpu_used()
        self.engine.setStyleSheet("color: " + ("#5cb85c;" if not err else "#e0605a;"))

    def _accept(self):
        if not self._valid():
            return
        self._commit()
        self.accept()

    def _ram_changed(self, *_):
        from .. import sysmem
        from .player import cache_limit
        on = self.ram_cache.isChecked()
        self.ram_idle.row.setEnabled(on)
        self.disk_cache.row.setEnabled(on)
        self.ram_share.setEnabled(on)
        self.ram_size.setText(tr("（{v}）").format(v=sysmem.gb(cache_limit(self.ram_share.value() / 100))))

    def values(self):
        return {"root": library.norm(_in_root(self.root.text())) if self.root.text().strip() else "",
                "autosave_dir": library.norm(self.autosave_dir.text().strip()) if self.autosave_dir.text().strip() else "",
                "library": library.norm(self.library.text().strip()),
                "copy_library": not self.copy.isHidden() and self.copy.isChecked(),
                "project_dir": library.norm(self.projects.text().strip()) if self.projects.text().strip() else "", "autosave_min": self.autosave.value(),
                "autosave_limit": self.autosave_limit.value(),
                "ui_scale": self.ui_scale.value(), "language": self.language.currentData(),
                "inertia": {"separate": bool(self.inertia_mode.currentData()), "all": self.inertia_all.value(),
                            **{key: box.value() for key, box in self.inertia_each.items()}},
                "gpu": self.gpu.isChecked(), "node_gl": self.node_gl.isChecked(), "preview_gl": self.preview_gl.isChecked(), "timeline_gl": self.timeline_gl.isChecked(), "preview_direct": self.preview_direct.isChecked(), "menu_anim": self.menu_anim.isChecked(), "splash_extra": self.splash_extra.value(), "preview_proxy": self.preview_proxy.isChecked(),
                "ram_cache": self.ram_cache.isChecked(), "ram_idle": self.ram_idle.isChecked(), "ram_share": self.ram_share.value(), "disk_cache": self.disk_cache.isChecked(), "cache_limit": self.cache_limit.value(), "cache_mode": self.cache_mode.currentData(),
                "cache_custom": library.norm(self.cache_custom.text().strip()) if self.cache_custom.text().strip() else "",
                "new_size": tuple(self.new_preset.currentData() or (self.new_width.value(), self.new_height.value())),
                "new_fps": self.new_fps.value(),
                "export_dir": library.norm(self.export_dir.text().strip()) if self.export_dir.text().strip() else "",
                "snap_on": self.snap_default.isChecked(),
                "habits": {"zoom_anchor": self.zoom_anchor.currentData(), "zoom_at": self.zoom_at.value(),
                           **{k: (b.isChecked() if isinstance(b, QCheckBox) else b.value() if isinstance(b, (QSpinBox, QDoubleSpinBox))
                                 else b.currentData()) for k, b in self.habit_boxes.items()}}}


class QuestionsDialog(QDialog):
    """Each question with 不再詢問: 每次詢問, 一律「是」 or 一律「否」 (ask.py)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("詢問"))
        self.setMinimumSize(460, 420)
        body = QWidget()
        form = QFormLayout(body)
        self.boxes = {}
        for key, name in ask.QUESTIONS.items():
            box = QComboBox()
            for value, text in ask.ANSWERS:
                box.addItem(tr(text), value)
            box.setCurrentIndex(max(0, box.findData(ask.remembered(key))))
            self.boxes[key] = box
            form.addRow(tr(name), box)
        scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("確定"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("取消"))
        buttons.accepted.connect(self._keep)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        note = QLabel(tr("未儲存的修改、永久刪除這類問題一定會問。"))
        note.setWordWrap(True)
        note.setStyleSheet("color: #9a9aa0;")
        lay.addWidget(note)
        lay.addWidget(scroll, 1)
        lay.addWidget(buttons)

    def _keep(self):
        for key, box in self.boxes.items():
            ask.remember(key, box.currentData())
        self.accept()
