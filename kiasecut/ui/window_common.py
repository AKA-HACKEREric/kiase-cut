"""What the parts of the main window (window_*.py) share."""
import functools

from PySide6.QtWidgets import QMessageBox

from .. import components, edit, project, textnodes
from ..i18n import tr
from . import followmenu
from .timeline import US


def same_group(c, other, group):
    """The group of clip other that matches group of clip c: itself, or for a filter's
    parameters (fx:<effect id>, fxmask:, fxmix:) the same filter at the same place among other's
    filters of that kind; None when other has none."""
    if not group.startswith(("fx:", "fxon:", "fxmask:", "fxmix:", "fxsrc:", "fxnode:")):
        return group
    kind, eid = group.split(":", 1)
    eid, colon, name = eid.partition(":")                 # (fxsrc:<effect id>:<colour param>, fxnode:<effect id>:<node id>)
    mine = c.get("effects") or []
    e = next((e for e in mine if e["id"] == eid), None)
    if e is None:                                         # (a text's 文字節點: another text's own)
        own, its = textnodes.of(c.get("text")), textnodes.of(other.get("text"))
        return f"{kind}:{its['id']}{colon}{name}" if own and its and own["id"] == eid else None
    n = [x["id"] for x in mine if x["filter"] == e["filter"]].index(eid)
    theirs = [x for x in other.get("effects") or [] if x["filter"] == e["filter"]]
    return f"{kind}:{theirs[n]['id']}{colon}{name}" if n < len(theirs) else None


def many(clips):
    """"（N 個片段）" for an undo label of an edit of several clips."""
    return tr("（{n} 個片段）").format(n=len(clips)) if len(clips) > 1 else ""


def static_label(comp):
    """轉為靜態複合片段, or 轉為靜態元件 for a component."""
    return tr("轉為靜態元件") if components.is_component(comp) else tr("轉為靜態複合片段")


def _adds_clips(fn):
    """A MainWindow method that adds clips at once (from a list, a drop): with 加入片段後播放頭 移到新片段的結尾 the playhead goes
    to their end (MainWindow.watch_added); nothing is waited for after it returns."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        watch = getattr(self, "watch_added", None)      # (tests run these methods on stand-ins of the window)
        if watch is not None:
            watch()
        try:
            return fn(self, *a, **k)
        finally:
            if watch is not None:
                self.added_watch = None
    return run


def _changes_open(fn):
    """A MainWindow method that changes what is open, and writes files (or asks) before it does: not begun where that can only be looked at
    (page_rules.py; an edit alone needs none of this, MainWindow.apply sees to it)."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        rules = getattr(self, "page_rules", None)       # (tests run these methods on stand-ins of the window)
        return None if rules is not None and rules.refuse() else fn(self, *a, **k)
    return run


def _unplaced(graph):
    return dict(graph, nodes={nid: {k: v for k, v in n.items() if k not in ("x", "y")} for nid, n in graph["nodes"].items()})


def unplaced(c):
    """Clip c as far as its picture goes: its node effects without where each node sits in the editor (a node moved there
    changed nothing of the picture, and drawing the layer's small picture again made letting go of a node take half a second)."""
    own = textnodes.of(c.get("text"))
    if own is not None:
        c = dict(c, text=dict(c["text"], nodes=dict(own, graph=_unplaced(own["graph"]))))
    es = c.get("effects")
    if not es or not any(isinstance(e.get("graph"), dict) for e in es):
        return c
    return dict(c, effects=[dict(e, graph=_unplaced(e["graph"]))
        if isinstance(e.get("graph"), dict) and isinstance(e["graph"].get("nodes"), dict) else e for e in es])


class _Transport:
    """The preview's playback, for a dialog that lets it go on (sounddialog.py)."""

    def __init__(self, win):
        self.win = win

    def playing(self):
        return self.win.player.worker.playing

    def time_us(self):
        return self.win.playhead_us()

    def toggle(self):
        w = self.win.player.worker
        if w.playing:                   # (where it is, whatever 播放模式 says: it is being looked at)
            w.set_playing(False)
        else:
            self.win.toggle_play()

    def seek(self, us):
        w = self.win.player.worker
        w.request_seek(round(us / US * self.win.fps))      # (not MainWindow.seek, which stops playing)

    def alone(self, samples):
        self.win.player.worker.set_alone(samples)


class _ClipNumber(followmenu.Follower):
    """Number prop of clips ids of the open level, for the menu of what it can follow."""

    def __init__(self, win, ids, prop, have):
        self.win, self.ids, self.prop, self.have = win, ids, prop, have

    def put(self, what, label="綁定全局參數"):
        self.win.set_prop_exprs(label, self.ids, self.prop, what)

    def bind(self, name):
        self.win.bind_rack(self.ids, self.prop, name)

    def bind_new(self):
        self.win.new_rack_and_bind(self.ids, self.prop)

    def ask_expression(self):
        self.win.ask_prop_expr(self.ids, self.prop)

    def ask_lfo(self):
        self.win.ask_prop_lfo(self.ids, self.prop)

    def copy_lfo(self):
        self.win.copy_prop_lfo(self.ids[0], self.prop)

    def paste_lfo(self):
        self.win.paste_prop_lfo(self.ids, self.prop)


def group_holder(c, group, create=False):
    """The dict of clip c that holds the parameters of `group` ("transform", "mask", "clip", ...,
    or "fx:<effect id>" / "fxmask:<effect id>" / "fxmix:<effect id>" for a filter's own,
    "place:<param id>" for where a component's picture sits)."""
    if group.startswith("place:") and not create:
        return (c.get("places") or {}).get(group[6:]) or {}
    if group.startswith(("fx:", "fxon:", "fxmask:", "fxmix:", "fxsrc:", "fxnode:", "place:", "tvar:", "sfx:", "sfxon:")):
        try:
            return edit.holder(c, group)
        except edit.EditError:
            return {}
    if group == "clip":
        return c
    return c.setdefault(group, {}) if create else (c.get(group) or {})


def too_new_box(parent, path, exc):
    """A project file this KiaseCut cannot read (project.TooNew): it needs a newer one."""
    who = tr("儲存它的是 {who}。").format(who=exc.written_by) if exc.written_by else ""
    QMessageBox.warning(parent, tr("需要更新 KiaseCut"),
                        tr("這個專案需要較新版本的 KiaseCut 才能開啟，請先更新 KiaseCut。{who}\n\n{path}\n（專案格式 {v}，至少要能讀格式 {need}；這個 KiaseCut 能讀到格式 {mine}）")
                        .format(who=who, path=path, v=exc.version, need=exc.min_reader, mine=project.VERSION))


def newer_note(parent, proj):
    """Once, as a project saved by a newer KiaseCut opens: it is edited here, what this one does not know is kept."""
    if not project.newer(proj):
        return
    who = proj.get("written_by")
    QMessageBox.information(parent, tr("較新版本的專案"),
                            (tr("這個專案是用較新版本的 KiaseCut（{who}）儲存的。").format(who=who) if who else
                             tr("這個專案是用較新版本的 KiaseCut 儲存的。"))
                            + tr("\n\n可以照常開啟和編輯，但新版加入的部分內容在這裡可能不會顯示。儲存時這些內容會原樣保留。"))


def repaired_note(parent, path):
    """Once, as a project opens whose canvas size or frame rate could not be used (project.repair_canvas): what was put in
    their place (saved so when the project is saved)."""
    if not project.repaired:
        return
    lines = "\n".join(tr("{field}：{was} → {now}").format(field=field, was=was, now=now) for field, was, now in project.repaired)
    QMessageBox.warning(parent, tr("專案檔已修正"),
                        tr("這個專案檔的畫布大小或影格速率不能用（檔案可能被手動改過或已損壞），已經換成可以用的值：\n\n{lines}\n\n{path}\n\n儲存專案時會存成新的值。")
                        .format(lines=lines, path=path))


EXPORT_PICTURE_S = 0.25        # an export drawn here shows its picture at most this often (a scaled copy: ~1.5 ms each)
BLANK_PREFIX = "new:"           # blank tab id ("new:1", ...) for picking a timeline or compound to open


RETOUCH = "design"              # the built-in layout the 製圖 page shows (layouts.BUILTIN)


OVERFLOW = 0.5                 # 顯示畫布外: how much round the canvas is drawn too, as a fraction of the canvas on each side
