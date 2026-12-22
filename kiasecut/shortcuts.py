"""Keyboard shortcuts (快速鍵): one registry that every key of the program is read from.

A command has a stable id ("edit.split"), its label (the text of the menu item, as written: the
menus find their command by it), a group (what the editor sorts them under), its default keys and
a scope: "main" (the window: menus and bare keys), "preview", "timeline", "node", "curve" or "keysheet" (the keys that
widget handles itself), "design" (KiaseDesign's window: its commands are added when it runs - kiasedesign/prefs.py). Two commands of the same scope using one key clash. A widget's key beats
the window's while the pointer is over it (that is how G, R, S, Home and the like are shared with
menu items), so a key may be a window command's and a widget's at once.

The keys in use are the default set with the active set's changes on top: `keys(id)` is what
the menus, the bare-key actions and the widgets ask. `bind(id, action)` keeps a QAction in step
(`apply` sets every bound action again); `matches(id, key, mods)` is for a widget's own key
handler. Sets (a name and the commands whose keys differ from the default) are files, see
`kiasecut/keysets.py`.
"""
import weakref
from collections import namedtuple

from PySide6.QtCore import QKeyCombination, Qt
from PySide6.QtGui import QKeySequence

from .i18n import N_

Command = namedtuple("Command", "id label group keys scope")

FILE, EDIT, FILTER, TOOLS, WINDOW, VIEW, PLAY, HELP = (N_("檔案"), N_("編輯"), N_("效果"), N_("工具"), N_("視窗"),
                                                       N_("檢視"), N_("播放"), N_("說明"))
PREVIEW, TIMELINE, NODE, CURVE, KEYSHEET = N_("預覽"), N_("時間線"), N_("節點編輯器"), N_("曲線編輯器"), N_("關鍵幀面板")

_ROWS = (
    # (id, label as written in the menu, group, default keys)
    ("file.project_manager", N_("專案管理器…"), FILE, ("Ctrl+Shift+O",)),
    ("file.new", N_("新專案…"), FILE, ("Ctrl+N",)),
    ("file.open", N_("開啟專案…"), FILE, ("Ctrl+O",)),
    ("file.save", N_("儲存專案"), FILE, ("Ctrl+S",)),
    ("file.save_as", N_("另存新檔…"), FILE, ("Ctrl+Shift+S",)),
    ("file.info", N_("專案資訊…"), FILE, ("F11",)),
    ("file.thumb_frame", N_("把目前畫面設為專案縮圖"), FILE, ()),
    ("file.thumb_make", N_("自己做縮圖"), FILE, ()),
    ("file.reveal", N_("開啟專案資料夾"), FILE, ()),
    ("file.collect", N_("整理素材到專案資料夾"), FILE, ()),
    ("file.clear_cache", N_("清除專案緩存…"), FILE, ()),
    ("file.settings", N_("設定…"), FILE, ("Ctrl+,",)),
    ("file.import_draft", N_("匯入剪映草稿…"), FILE, ("Ctrl+I",)),
    ("file.import_lunacy", N_("匯入 Lunacy 設計檔…"), FILE, ()),
    ("file.import_media", N_("匯入素材…"), FILE, ("Ctrl+Shift+I",)),
    ("file.export", N_("匯出影片…"), FILE, ("Ctrl+E",)),
    ("file.export_still", N_("匯出目前畫面…"), FILE, ("Ctrl+Shift+E",)),
    ("file.export_nodes", N_("匯出節點圖…"), FILE, ()),

    ("edit.undo", N_("復原"), EDIT, ("Ctrl+Z",)),
    ("edit.redo", N_("重做"), EDIT, ("Ctrl+Y", "Ctrl+Shift+Z")),
    ("edit.copy", N_("複製"), EDIT, ("Ctrl+C",)),
    ("edit.cut", N_("剪下"), EDIT, ("Ctrl+X",)),
    ("edit.paste", N_("貼上"), EDIT, ("Ctrl+V",)),
    ("edit.paste_linked", N_("關聯貼上"), EDIT, ("Ctrl+Shift+V",)),
    ("edit.paste_vector", N_("貼上向量"), EDIT, ()),
    ("edit.paste_text", N_("貼上為文字"), EDIT, ()),
    ("edit.duplicate", N_("建立副本"), EDIT, ("Ctrl+Shift+C", "Shift+D", "Alt+D")),
    ("edit.mask_by_shape", N_("用路徑／形狀當遮罩"), EDIT, ()),
    ("edit.split", N_("分割"), EDIT, ("Ctrl+B", "S")),
    ("edit.trim_left_ripple", N_("波紋向左裁剪（後面的片段補上）"), EDIT, ("Q",)),
    ("edit.trim_right_ripple", N_("波紋向右裁剪（後面的片段補上）"), EDIT, ("W",)),
    ("edit.trim_left", N_("向左裁剪（刪掉播放頭之前）"), EDIT, ("Shift+Q",)),
    ("edit.trim_right", N_("向右裁剪（刪掉播放頭之後）"), EDIT, ("Shift+W",)),
    ("edit.snap_beats", N_("頭尾對齊拍子"), EDIT, ("Alt+Q",)),
    ("edit.toggle_beat", N_("切換 BPM 對齊"), EDIT, ("Alt+B",)),
    ("edit.beat_editor", N_("進階對齊編輯器…"), EDIT, ("Alt+Shift+B",)),
    ("edit.shuffle", N_("打亂順序"), EDIT, ("Alt+R",)),
    ("edit.reverse_rows", N_("反轉排序（上下顛倒）"), EDIT, ()),
    ("edit.delete", N_("刪除"), EDIT, ("Delete", "Backspace", "X")),
    ("edit.ripple_delete", N_("波紋刪除（後面的片段補上空隙）"), EDIT,
     ("Shift+Delete", "Shift+Backspace", "Shift+X", "Ctrl+Shift+X")),
    ("edit.rows_up", N_("移到上面的軌道"), EDIT, ("Ctrl+Up",)),
    ("edit.rows_down", N_("移到下面的軌道"), EDIT, ("Ctrl+Down",)),
    ("edit.mask_edit", N_("編輯遮罩（開／關）"), EDIT, ("Shift+M",)),
    ("edit.select_all", N_("全選片段"), EDIT, ("Ctrl+A",)),
    ("edit.deselect", N_("取消選取"), EDIT, ("Ctrl+D",)),
    ("edit.text", N_("新增文字"), EDIT, ("Ctrl+T",)),
    ("edit.rename", N_("重新命名"), EDIT, ("F2",)),
    ("edit.clear_empty_tracks", N_("清除空軌道"), EDIT, ()),
    ("edit.group", N_("建立群組"), EDIT, ("Ctrl+G",)),
    ("edit.ungroup", N_("解散群組"), EDIT, ("Ctrl+Shift+G",)),
    ("edit.compound", N_("建立複合片段"), EDIT, ("Alt+G",)),
    ("edit.expand_compound", N_("展開複合片段到時間線"), EDIT, ("Alt+Shift+G",)),
    ("edit.relink", N_("重新連結素材…"), EDIT, ()),
    ("edit.fonts", N_("字體對應…"), EDIT, ()),
    ("edit.rescan_fonts", N_("重新掃描字體"), EDIT, ()),

    ("filter.new_file", N_("新增自訂效果檔…"), FILTER, ()),
    ("filter.doc", N_("效果寫法說明…"), FILTER, ()),
    ("filter.check", N_("檢查所有效果"), FILTER, ()),

    ("tools.bezier", N_("cubic-bezier 編輯器"), TOOLS, ()),
    ("tools.palette", N_("調色盤"), TOOLS, ()),
    ("tools.rack", N_("全局參數架"), TOOLS, ()),
    ("tools.batchcrop", N_("批量裁切圖片"), TOOLS, ()),

    ("window.layout_save", N_("儲存目前佈局"), WINDOW, ()),
    ("window.layout_save_as", N_("另存為新佈局…"), WINDOW, ()),
    ("window.layout_reset", N_("重設目前佈局"), WINDOW, ()),
    ("window.layout_folder", N_("開啟佈局資料夾"), WINDOW, ()),
    ("window.layout_next", N_("下一個佈局"), WINDOW, ("Ctrl+PgDown",)),
    ("window.layout_prev", N_("上一個佈局"), WINDOW, ("Ctrl+PgUp",)),
    ("window.layout_lock", N_("鎖定版面"), WINDOW, ()),
    ("window.close_tab", N_("關閉目前分頁"), WINDOW, ("Ctrl+W",)),
    ("window.panel_maximize", N_("最大化／還原面板"), WINDOW, ("Ctrl+Space",)),

    ("view.rulers", N_("標尺"), VIEW, ("Ctrl+R",)),
    ("view.grid", N_("格線"), VIEW, ("Ctrl+'",)),
    ("view.snap_grid", N_("吸附到格線"), VIEW, ("Ctrl+Shift+'",)),
    ("view.snap_guides", N_("吸附到參考線"), VIEW, ()),
    ("view.grid_size", N_("格線間距…"), VIEW, ()),
    ("view.clear_guides", N_("清除所有參考線"), VIEW, ()),

    ("play.toggle", N_("播放／暫停"), PLAY, ("Space",)),
    ("play.back", N_("後退一格"), PLAY, ("Left",)),
    ("play.forward", N_("前進一格"), PLAY, ("Right",)),
    ("play.start", N_("跳到開頭"), PLAY, ("Home",)),
    ("play.end", N_("跳到結尾"), PLAY, ("End",)),
    ("play.slower", N_("倒退／減速"), PLAY, ("J",)),
    ("play.pause", N_("暫停"), PLAY, ("K",)),
    ("play.faster", N_("加速"), PLAY, ("L",)),
    ("play.mark_in", N_("標記入點"), PLAY, ("I",)),
    ("play.mark_out", N_("標記出點"), PLAY, ("O",)),
    ("play.clear_marks", N_("清除入出點"), PLAY, ("Alt+X",)),
    ("play.marker", N_("新增時間線標記（選了軌道時：靜音）"), PLAY, ("M",)),
    ("play.snap", N_("自動吸附"), PLAY, ("N",)),
    ("play.follow", N_("跟隨播放頭"), PLAY, ()),
    ("play.reference", N_("設定 / 取消為參考軌道"), PLAY, ("R",)),
    ("play.hide_track", N_("隱藏 / 顯示軌道"), PLAY, ("H",)),
    ("play.lock_track", N_("鎖定 / 解除鎖定軌道"), PLAY, ("Alt+L",)),
    ("play.prev_edit", N_("上一個剪輯點"), PLAY, ("Up",)),
    ("play.next_edit", N_("下一個剪輯點"), PLAY, ("Down",)),
    ("play.back_second", N_("後退一秒"), PLAY, ("Shift+Left",)),
    ("play.forward_second", N_("前進一秒"), PLAY, ("Shift+Right",)),
    ("play.prev_key", N_("上一個關鍵幀"), PLAY, ("Alt+Left",)),
    ("play.next_key", N_("下一個關鍵幀"), PLAY, ("Alt+Right",)),
    ("play.mark_range", N_("播放入出點區段"), PLAY, ("Ctrl+Alt+P",)),
    ("play.record", N_("錄音"), PLAY, ("Shift+R",)),
    ("play.zoom_in", N_("時間軸放大"), PLAY, ("Ctrl+=", "Ctrl++")),
    ("play.zoom_out", N_("時間軸縮小"), PLAY, ("Ctrl+-",)),
    ("play.zoom_fit", N_("時間軸縮放至適合"), PLAY, ("Shift+Z",)),
    ("play.zoom_all", N_("時間軸縮放至整個專案"), PLAY, ("Ctrl+0",)),
    ("play.fullscreen", N_("全螢幕預覽"), PLAY, ("F",)),
    ("play.leave_compound", N_("返回上一層"), PLAY, ("Esc",)),

    ("help.wiki", N_("離線維基"), HELP, ("F1",)),
)

_WIDGET_ROWS = (
    # the keys a widget handles itself (scope: which one); (id, label, group, default keys, scope)
    ("preview.pen", N_("鋼筆（畫路徑）"), PREVIEW, ("P",), "preview"),
    ("preview.pencil", N_("鉛筆（手繪路徑）"), PREVIEW, ("Shift+P",), "preview"),
    ("preview.select", N_("選取工具（結束鋼筆、形狀和遮罩編輯）"), PREVIEW, ("V",), "preview"),
    ("preview.fit", N_("畫面適合視窗"), PREVIEW, ("Home",), "preview"),
    ("preview.grab_move", N_("移動（抓取）"), PREVIEW, ("G",), "preview"),
    ("preview.grab_rotate", N_("旋轉（抓取）"), PREVIEW, ("R",), "preview"),
    ("preview.grab_scale", N_("縮放（抓取）"), PREVIEW, ("S",), "preview"),
    ("preview.box_zoom", N_("框選放大"), PREVIEW, ("Shift+B",), "preview"),
    ("preview.randomize", N_("隨機化…"), PREVIEW, ("Alt+Shift+R",), "preview"),
    ("preview.flip_h", N_("水平翻轉"), PREVIEW, ("Shift+H",), "preview"),
    ("preview.flip_v", N_("垂直翻轉"), PREVIEW, ("Shift+V",), "preview"),
    ("timeline.grab", N_("移動選取的片段（抓取）"), TIMELINE, ("G",), "timeline"),
    ("curve.copy", N_("複製關鍵幀"), CURVE, ("Ctrl+C",), "curve"),
    ("curve.paste", N_("貼上關鍵幀（到播放頭）"), CURVE, ("Ctrl+V",), "curve"),
    ("curve.left", N_("關鍵幀往前一幀"), CURVE, ("Left",), "curve"),
    ("curve.right", N_("關鍵幀往後一幀"), CURVE, ("Right",), "curve"),
    ("curve.left10", N_("關鍵幀往前十幀"), CURVE, ("Shift+Left",), "curve"),
    ("curve.right10", N_("關鍵幀往後十幀"), CURVE, ("Shift+Right",), "curve"),
    ("curve.up", N_("關鍵幀數值加一格"), CURVE, ("Up",), "curve"),
    ("curve.down", N_("關鍵幀數值減一格"), CURVE, ("Down",), "curve"),
    ("curve.up10", N_("關鍵幀數值加十格"), CURVE, ("Shift+Up",), "curve"),
    ("curve.down10", N_("關鍵幀數值減十格"), CURVE, ("Shift+Down",), "curve"),
    ("keysheet.scale", N_("縮放選取的關鍵幀（以播放頭為中心）"), KEYSHEET, ("S",), "keysheet"),
    ("keysheet.align_playhead", N_("選取的關鍵幀對齊播放頭"), KEYSHEET, (), "keysheet"),
    ("keysheet.align_first", N_("選取的關鍵幀對齊最早的一個"), KEYSHEET, (), "keysheet"),
    ("keysheet.distribute", N_("選取的關鍵幀平均分佈"), KEYSHEET, (), "keysheet"),
    ("keysheet.simplify", N_("簡化選取的關鍵幀"), KEYSHEET, (), "keysheet"),
    ("keysheet.smooth", N_("選取的關鍵幀自動平滑"), KEYSHEET, (), "keysheet"),
    ("keysheet.reverse", N_("選取的關鍵幀時間反轉"), KEYSHEET, (), "keysheet"),
    ("node.select_all", N_("全選節點"), NODE, ("A",), "node"),
    ("node.deselect", N_("取消選取節點"), NODE, ("Ctrl+D",), "node"),
    ("node.dissolve", N_("溶解節點（連線接起來）"), NODE, ("Ctrl+X",), "node"),
    ("node.delete", N_("刪除節點"), NODE, ("X", "Delete"), "node"),
    ("node.mute", N_("靜音／啟用節點"), NODE, ("M",), "node"),
    ("node.collapse", N_("摺疊／展開節點"), NODE, ("H",), "node"),
    ("node.duplicate", N_("建立節點副本"), NODE, ("Shift+D",), "node"),
    ("node.copy", N_("複製節點"), NODE, ("Ctrl+C",), "node"),
    ("node.paste", N_("貼上節點"), NODE, ("Ctrl+V",), "node"),
    ("node.grab", N_("移動節點（抓取）"), NODE, ("G",), "node"),
    ("node.group", N_("建立節點群組"), NODE, ("Ctrl+G",), "node"),
    ("node.ungroup", N_("解散節點群組"), NODE, ("Ctrl+Alt+G",), "node"),
    ("node.rename", N_("重新命名節點"), NODE, ("F2",), "node"),
    ("node.tab", N_("進入／離開群組"), NODE, ("Tab",), "node"),
    ("node.panel", N_("參數面板（開／關）"), NODE, ("N",), "node"),
    ("node.frame", N_("框起選取的節點"), NODE, ("Ctrl+J",), "node"),
    ("node.fit", N_("節點適合視窗"), NODE, ("Home",), "node"),
    ("node.backdrop_out", N_("縮小背景圖"), NODE, ("V",), "node"),
    ("node.backdrop_in", N_("放大背景圖"), NODE, ("Alt+V",), "node"),
    ("node.add_menu", N_("新增節點選單"), NODE, ("Shift+A",), "node"),
)

COMMANDS = []
BY_ID = {}
_BY_LABEL = {}
editor_scopes = None          # the scopes the 快速鍵 page offers (None: every one that has commands; KiaseDesign: its own)


def norm(key):
    """key in Qt's portable text ("Delete" is "Del"), "" when it is not one single-step key."""
    seq = QKeySequence(key, QKeySequence.PortableText)
    if seq.isEmpty() or seq.count() != 1 or seq[0].key() == Qt.Key_unknown:
        return ""
    return seq.toString(QKeySequence.PortableText)


def add_command(cid, label, group, keys, scope="main"):
    """Register a command (the table above, and the keys a widget handles itself)."""
    assert cid not in BY_ID, cid
    cmd = Command(cid, label, group, tuple(norm(k) for k in keys), scope)
    COMMANDS.append(cmd)
    BY_ID[cid] = cmd
    _BY_LABEL.setdefault(label, cid)           # (the one label two menus share belongs to its first)


for _row in _ROWS:
    add_command(*_row)
for _row in _WIDGET_ROWS:
    add_command(_row[0], _row[1], _row[2], _row[3], _row[4])


def id_of(label):
    """The command of the menu item written as label, or None."""
    return _BY_LABEL.get(label)


# --- the keys in use -------------------------------------------------------------------------------
_changes = {}                 # id -> keys: the commands whose keys differ from the default (the active set's)
_bound = []                   # (id, weakref to QAction)
_listeners = []


def defaults():
    return {c.id: c.keys for c in COMMANDS}


def changes():
    return dict(_changes)


def keys(cid):
    """The keys the command uses now (a tuple of portable key texts, empty when it has none)."""
    if cid in _changes:
        return _changes[cid]
    cmd = BY_ID.get(cid)
    return cmd.keys if cmd else ()


def current():
    return {c.id: keys(c.id) for c in COMMANDS}


def is_default(cid):
    return keys(cid) == BY_ID[cid].keys


def sequences(cid):
    return [QKeySequence(k, QKeySequence.PortableText) for k in keys(cid)]


def matches(cid, key, mods):
    """Whether the key event (its key() and modifiers()) is one of the command's keys. The keypad
    modifier is ignored, as a menu item's is."""
    want = QKeyCombination(mods & ~Qt.KeypadModifier, Qt.Key(key))
    return any(s.count() == 1 and s[0] == want for s in sequences(cid))


def set_changes(changes_):
    """Use these changes on the default (id -> keys; a command whose keys are the default is dropped)."""
    global _changes
    new = {}
    for cid, ks in changes_.items():
        cmd = BY_ID.get(cid)
        if cmd is None:
            continue
        ks = tuple(k for k in dict.fromkeys(norm(k) for k in ks) if k)
        if ks != cmd.keys:
            new[cid] = ks
    _changes = new
    apply()


def bind(cid, action):
    """Keep the QAction's shortcuts those of the command, now and whenever the keys change."""
    _bound.append((cid, weakref.ref(action)))
    action.setShortcuts(sequences(cid))


def apply():
    """Set every bound action again, and tell whoever listens (a widget that shows keys)."""
    alive = []
    for cid, ref in _bound:
        action = ref()
        if action is None:
            continue
        try:
            action.setShortcuts(sequences(cid))
        except RuntimeError:                   # (the C++ object is gone)
            continue
        alive.append((cid, ref))
    _bound[:] = alive
    for fn in list(_listeners):
        fn()


def on_change(fn):
    _listeners.append(fn)


def clashes(cid, key, in_map=None):
    """The other commands that use the key where cid's does (see the module text for where);
    in_map: id -> keys to look in instead of the ones in use."""
    key = norm(key)
    mine = BY_ID[cid].scope
    out = []
    for cmd in COMMANDS:
        if cmd.id != cid and key in (in_map[cmd.id] if in_map is not None else keys(cmd.id)) \
                and _overlap(mine, cmd.scope):
            out.append(cmd.id)
    return out


def _overlap(a, b):
    return a == b


def hint(action, cid):
    """Write the keys of command cid beside the menu item action (the first of them is shown), as in the menu bar - shown
    only: the command's own action or widget takes the key, this one never fires (a menu is no widget that can have the
    focus for WidgetShortcut). cid may also be a key no command has ("Enter", "Tab"); None: nothing. Only for an item
    that does what the key does. Returns the action."""
    seqs = [] if cid is None else sequences(cid) if cid in BY_ID else [QKeySequence(cid, QKeySequence.PortableText)]
    if seqs:
        action.setShortcutContext(Qt.WidgetShortcut)
        action.setShortcutVisibleInContextMenu(True)
        action.setShortcuts(seqs)
    return action


def text(cid):
    """The command's keys as written for people ("Ctrl+B, Shift+D")."""
    return ", ".join(QKeySequence(k, QKeySequence.PortableText).toString(QKeySequence.NativeText) for k in keys(cid))
