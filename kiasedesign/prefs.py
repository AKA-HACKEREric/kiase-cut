"""KiaseDesign's own settings (OWN: the recent files) and the user's own KiaseCut settings in KiaseDesign: 使用習慣 (habits), 按鍵行為 (mouse bindings, mousemap) and 快速鍵
(shortcuts), loaded at start and edited with KiaseCut's own editors.

- 快速鍵: KiaseDesign's commands are added to KiaseCut's one registry (shortcuts.add_command) with Lunacy's keys as their
  defaults - that is the "Lunacy keyset" - and the window's QActions are bound to them (shortcuts.bind), so the user's set
  (keysets.load_active) and the 快速鍵 editor change them. Their scope is "design": a key KiaseCut's window uses is no
  clash (the two never take keys in one window); the editor offers KiaseDesign's places only (EDITOR_SCOPES). The sets are
  KiaseCut's files, shared: each program keeps the other's keys in them as they are (keysets.parse) (WALLS.md #9).
- 按鍵行為: the user's set is used (mousemap.load_active); with none chosen yet, the built-in Lunacy / Figma preset (the
  wheel scrolls, Ctrl + wheel zooms, Shift + wheel scrolls sideways, the middle button pans). The canvas's wheel follows it.
- 使用習慣: habits.load; of them the dialog shows the two that count here, on KiaseDesign's own page. The settings dialog is KiaseCut's SettingsDialog with every other page hidden (it has no way to
  build only some pages; WALLS.md #9).
"""
import os

from PySide6.QtCore import QSettings, QStandardPaths
from PySide6.QtWidgets import QDialog

from kiasecut import keysets, mousemap, shortcuts
from kiasecut.i18n import N_

GROUP = N_("KiaseDesign")
SCOPE = "design"           # (its own place: a key of KiaseCut's window is no clash - the two never take keys in one window)
EDITOR_SCOPES = (SCOPE, "preview", "node")      # (the places KiaseDesign has: what its 快速鍵 page shows)
MOUSE_AREAS = ("all", "preview", "node", "panel", "fields")     # (and what its 按鍵行為 page shows: no timeline here)
MOUSE_FALLBACK = "lunacy"                       # the built-in 按鍵行為 set in use while the user never chose one
# (id, label, keys) - Lunacy's keys, and after them KiaseCut's for the same thing where they mean nothing else here (the
# user's habits from editing: X deletes, Shift+D / Ctrl+Shift+C make a copy (Alt+D is 靠右對齊, Lunacy's), Ctrl+Up / Down move a layer, H hides,
# Alt+L locks, F2 renames). Where the two differ (Ctrl+D: a copy here, 取消選取 there; R: 矩形 here, rotate there;
# Ctrl+Shift+X: 排除 here) Lunacy's stays.
COMMANDS = (
    ("design.tool.select", N_("選取工具"), ("V",)), ("design.tool.zoom", N_("縮放工具"), ("K",)),
    ("design.tool.eyedropper", N_("滴管"), ("I",)), ("design.tool.artboard", N_("畫板工具"), ("A",)),
    ("design.tool.slice", N_("切圖工具"), ("E",)), ("design.tool.rect", N_("矩形工具"), ("R",)),
    ("design.tool.line", N_("直線工具"), ("L",)), ("design.tool.ellipse", N_("橢圓工具"), ("O",)),
    ("design.tool.text", N_("文字工具"), ("T",)), ("design.tool.pen", N_("鋼筆工具"), ("P",)),
    ("design.tool.pencil", N_("鉛筆工具"), ("Shift+P",)),
    ("design.tool.image", N_("圖片工具"), ("M",)),
    ("design.panel.layers", N_("圖層面板"), ("Alt+1",)), ("design.panel.components", N_("元件面板"), ("Alt+2",)),
    ("design.panel.styles", N_("樣式／變數面板"), ("Alt+3",)),
    ("design.bool.union", N_("聯集"), ("Ctrl+Shift+U",)), ("design.bool.subtract", N_("差集"), ("Ctrl+Shift+P",)),
    ("design.bool.intersect", N_("交集"), ("Ctrl+Shift+I",)), ("design.bool.xor", N_("排除"), ("Ctrl+Shift+X",)),
    ("design.undo", N_("復原（設計）"), ("Ctrl+Z",)), ("design.redo", N_("重做（設計）"), ("Ctrl+Shift+Z", "Ctrl+Y")),
    ("design.delete", N_("刪除圖層"), ("Delete", "Backspace", "X")), ("design.duplicate", N_("複製圖層 / 畫板"), ("Ctrl+D", "Shift+D", "Ctrl+Shift+C")),
    ("design.copy", N_("複製（設計）"), ("Ctrl+C",)), ("design.cut", N_("剪下（設計）"), ("Ctrl+X",)),
    ("design.paste", N_("貼上（設計）"), ("Ctrl+V",)), ("design.select_all", N_("全選（設計）"), ("Ctrl+A",)),
    ("design.paste_here", N_("貼在滑鼠位置"), ("Ctrl+Shift+V",)),
    ("design.copy_style", N_("複製樣式"), ("Ctrl+Alt+C",)), ("design.paste_style", N_("貼上樣式"), ("Ctrl+Alt+V",)),
    ("design.duplicate_page", N_("複製頁面"), ()),
    ("design.copy_css", N_("複製為 CSS"), ()), ("design.copy_svg", N_("複製為 SVG"), ()),
    ("design.ungroup", N_("解散群組（設計）"), ("Ctrl+Shift+G",)), ("design.flatten", N_("扁平化"), ("Ctrl+Shift+F",)),
    ("design.front", N_("移到最上層"), ("Ctrl+Shift+]",)), ("design.back", N_("移到最下層"), ("Ctrl+Shift+[",)),
    ("design.hide", N_("隱藏 / 顯示圖層"), ("Ctrl+Shift+H", "H")), ("design.lock", N_("鎖定 / 解鎖圖層"), ("Ctrl+Shift+L", "Alt+L")),
    ("design.component", N_("建立元件"), ("Ctrl+Alt+K",)), ("design.autolayout", N_("加入自動排版"), ("Shift+A",)),
    ("design.new_artboard", N_("新增畫板"), ()), ("design.group", N_("群組（設計）"), ("Ctrl+G",)),
    ("design.up", N_("上移一層"), ("Ctrl+]", "Ctrl+Up")), ("design.down", N_("下移一層"), ("Ctrl+[", "Ctrl+Down")),
    ("design.rename", N_("重新命名圖層"), ("F2",)),
    ("design.align.left", N_("靠左對齊"), ("Alt+A",)), ("design.align.right", N_("靠右對齊"), ("Alt+D",)),
    ("design.align.top", N_("靠上對齊"), ("Alt+W",)), ("design.align.bottom", N_("靠下對齊"), ("Alt+S",)),
    ("design.align.hcenter", N_("水平置中對齊"), ("Alt+H",)), ("design.align.vcenter", N_("垂直置中對齊"), ("Alt+V",)),
    ("design.distribute.h", N_("水平平均分佈"), ("Alt+Shift+H",)), ("design.distribute.v", N_("垂直平均分佈"), ("Alt+Shift+V",)),
    ("design.zoom100", N_("100%"), ("Ctrl+0",)), ("design.fit_all", N_("全部顯示"), ("Ctrl+1",)),
    ("design.fit_selection", N_("顯示選取"), ("Ctrl+2",)), ("design.fit_width", N_("符合寬度"), ("Ctrl+3",)),
    ("design.fit_height", N_("符合高度"), ("Ctrl+4",)), ("design.zoom_in", N_("放大（設計）"), ("Ctrl+=", "Ctrl++")),
    ("design.zoom_out", N_("縮小（設計）"), ("Ctrl+-",)), ("design.rulers", N_("尺規"), ("Ctrl+R",)),
    ("design.grid", N_("格線（設計）"), ("Ctrl+'",)), ("design.layout_grids", N_("版面格線"), ("Ctrl+Shift+4",)), ("design.new", N_("新增文件"), ("Ctrl+N",)),
    ("design.open", N_("開啟文件…"), ("Ctrl+O",)), ("design.save", N_("儲存文件"), ("Ctrl+S",)),
    ("design.save_as", N_("另存新檔…（設計）"), ("Ctrl+Shift+S",)),
    ("design.close_tab", N_("關閉分頁"), ("Ctrl+W",)), ("design.next_tab", N_("下一個分頁"), ("Ctrl+Tab",)),
    ("design.prev_tab", N_("上一個分頁"), ("Ctrl+Shift+Tab",)), ("design.settings", N_("偏好設定…"), ("Ctrl+,",)),
)
SETTINGS = ("KiaseCut", "KiaseCut")                    # (the user's KiaseCut settings: what is to be included)
OWN = ("KiaseDesign", "KiaseDesign")                   # KiaseDesign's own settings: the recent files, the folder last used
RECENT, RECENT_MAX, LAST_DIR = "recent_files", 20, "last_dir"
OPEN_TABS, OPEN_TAB = "open_tabs", "open_tab"          # the files open in tabs when the window last closed, the one in front


def own():
    return QSettings(*OWN)


def recent():
    """The files last opened or saved, the latest first (those no longer there are still listed: a drive not plugged in)."""
    v = own().value(RECENT) or []
    return [str(p) for p in ([v] if isinstance(v, str) else v) if p]


def add_recent(path):
    path = os.path.abspath(path).replace("\\", "/")
    st = own()
    st.setValue(RECENT, [path, *(p for p in recent() if p != path)][:RECENT_MAX])
    st.setValue(LAST_DIR, os.path.dirname(path))


def set_open_tabs(paths, current):
    """The files open in tabs as the window closes (paths) and which of them was in front (an index, -1: none)."""
    st = own()
    st.setValue(OPEN_TABS, list(paths))
    st.setValue(OPEN_TAB, int(current))


def open_tabs():
    """(the files open in tabs when the window last closed, which was in front)."""
    st = own()
    v = st.value(OPEN_TABS) or []
    try:
        cur = int(st.value(OPEN_TAB) or 0)
    except (TypeError, ValueError):
        cur = 0
    return [str(p) for p in ([v] if isinstance(v, str) else v) if p], cur


def forget_recent(path):
    own().setValue(RECENT, [p for p in recent() if p != path])


def last_dir():
    """The folder a file dialog starts in: where the last file was opened or saved, else the user's documents."""
    d = own().value(LAST_DIR)
    if d and os.path.isdir(str(d)):
        return str(d)
    return QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")


def register():
    """KiaseDesign's commands in the registry (once)."""
    for cid, label, keys in COMMANDS:
        if cid not in shortcuts.BY_ID:
            shortcuts.add_command(cid, label, GROUP, keys, SCOPE)
    shortcuts.editor_scopes = EDITOR_SCOPES


def app_root(settings):
    """KiaseCut's root folder (MainWindow.app_root: 設定 > 根資料夾, else Documents/KiaseCut) - where the sets are."""
    s = settings.value("root_dir")
    if s:
        return str(s)
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")
    return os.path.join(docs, "KiaseCut")


def load():
    """The user's 使用習慣, 快速鍵 set and 按鍵行為 set (Lunacy's when they never chose one). Returns the mouse set's key."""
    from kiasecut.ui import habits
    register()
    st = QSettings(*SETTINGS)
    root = app_root(st)
    habits.load(st)
    keysets.load_active(keysets.folder_in(root), st)
    if st.value(mousemap.SETTING) is None:
        key = mousemap.preset_key(MOUSE_FALLBACK)
        mousemap.state.set(key, mousemap.preset_rows(key))
    else:
        key = mousemap.load_active(mousemap.folder_in(root), st)
    shortcuts.apply()
    return key


# (KiaseCut's own 使用習慣 page is the timeline's: not shown - the two habits that count here are on KiaseDesign's, options.HABITS)
PAGES = ("design_snap", "design_grid", "design_new", "design_layer", "design_files", "design_edit", "design_ui", "shortcuts", "mouse")


def dialog(parent):
    """KiaseCut's settings dialog showing KiaseDesign's own pages (options.py) and 使用習慣, 快速鍵 and 按鍵行為 (the other
    pages are KiaseCut's)."""
    from kiasecut.ui.settings_dialog import SettingsDialog

    from . import options
    st = QSettings(*SETTINGS)
    root = app_root(st)
    # (按鍵行為: the set shown is the one in use here - Lunacy's while none was chosen, which a 確定 does not turn into a choice)
    dlg = SettingsDialog(parent, root, root, root, 5, root_dir=root, extra_pages=options.page_specs(),
                         mouse_options={"fallback": mousemap.preset_key(MOUSE_FALLBACK), "areas": MOUSE_AREAS})
    keys = dlg.keys
    for i, k in enumerate(keys):
        it = dlg.categories.item(i)
        if it is not None:
            it.setHidden(k not in PAGES)
    first = keys.index(PAGES[0])
    dlg.categories.setCurrentRow(first)
    return dlg


AT_START = ("language", "ui_scale")                 # (介面: what only takes hold as the program starts)


def run_dialog(parent):
    """The dialog; on OK or 套用 KiaseDesign's own settings and the habits are saved and used, the editors have saved the
    sets (SettingsDialog._commit). With the language or the interface scale changed, the window offers to start again
    once the dialog is closed."""
    from . import options
    dlg = dialog(parent)
    was = [options.get(k) for k in AT_START]
    dlg.applied.connect(lambda v: applied(parent, dlg, v))
    ok = dlg.exec() == QDialog.Accepted
    dlg.deleteLater()
    if [options.get(k) for k in AT_START] != was and hasattr(parent, "offer_restart"):
        parent.offer_restart()
    return ok


def applied(win, dlg, v):
    """What the dialog holds put to use (its 確定 / 套用: SettingsDialog.applied)."""
    from kiasecut.ui import habits

    from . import options
    options.save(options.read(dlg))
    st = QSettings(*SETTINGS)
    habits.state.update(v["habits"])
    habits.state.update(options.read_habits(dlg))      # (KiaseDesign's 使用習慣 page: the ones it shows)
    habits.save(st)
    habits.apply()
    shortcuts.apply()
    if hasattr(win, "use_options"):
        win.use_options()
