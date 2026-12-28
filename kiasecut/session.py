"""The editing session (編輯工作階段): one project being edited, without any widget.

What was MainWindow's own state (kiasecut/ui/main_window.py) and is the same for every program of the family
(KiaseCut, KiaseDesign, ...):

- the project (`proj`) and its undo history (`history`, edit.History);
- the open level: `path_ids` (the compound clips opened, outermost first; or OPEN_PREFIX + a compound id first, that
  compound opened by itself), `container()` (the tracks owner open), `view()` (the project-like dict the timeline, the
  preview and the renderer are given for it), `editing_static()`, `open_kid()`;
- the edit pipeline: `run()` puts an edit through the history (a static compound is one frame: what comes in is made
  to fill it, `edit.flatten_static`; a compound's content may outgrow it), `undo()`, `redo()`;
- the selection: `Selection`, a model of its own. KiaseCut's Timeline keeps its selection in the session's (its
  selected_id / selected_ids are that model's); KiaseDesign's canvas, layer list and property cards watch it.

Signals tell the views: `projectChanged` (another project), `levelChanged` (another level opened), `edited(label)`
(an edit, an undo or a redo went through run() / undo() / redo()), and the selection's `changed`.

Core (LIB.md): QtCore only, no widget. A window that does more round an edit (KiaseCut: its live values, the status
bar, every panel refreshed) wraps run() / undo() / redo() and does it there.
"""
import contextlib

from PySide6.QtCore import QObject, Signal

from . import camera, components, edit, project

OPEN_PREFIX = "cmp:"            # path_ids[0] = OPEN_PREFIX + compound id: that compound opened by itself


# -- levels: functions of (project, path) - MainWindow's helpers call these with its own state ------------------------
def walk_path(root, path):
    """[(compound clip or None, the content it shows, that content's id)] along a path of open
    levels (see the module notes); raises EditError / KeyError when a step is gone."""
    out, node = [], root
    for i, cid in enumerate(path):
        if cid.startswith(OPEN_PREFIX):
            if i:
                raise edit.EditError("a compound opened by itself comes first")
            kid = cid[len(OPEN_PREFIX):]
            node = root["compounds"][kid]
            out.append((None, node, kid))
        else:
            c = edit.find(node, cid)[1]
            node = c["compound"]
            out.append((c, node, project.ref_of(c)))
    return out


def container_of(root, path):
    """The tracks owner that is open: the project or a compound's content."""
    steps = walk_path(root, path)
    return steps[-1][1] if steps else root


def level_view(proj, path, node):
    """Project-like dict for the open level (node = its container), for the timeline and the preview build."""
    if not path:
        return proj
    return {"width": node.get("width") or proj["width"], "height": node.get("height") or proj["height"], "fps": proj["fps"],
            "master_gain": proj.get("master_gain", 1.0),
            "duration_us": max(project.end_us(node["tracks"]), node.get("duration_us") or 0, 1),
            "tracks": node["tracks"], "compounds": proj.get("compounds", {}),
            "buses": node.get("buses") or [], "master": node.get("master") or {},
            "markers": node.get("markers") or [], "guides": node.get("guides"), "rack": proj.get("rack") or [],
            "open_component": node if components.is_component(node) else None,
            "camera": (walk_path(proj, path)[-1][0] or {}).get("camera")}


def copy_through(holder, ids):
    """holder (a level, a group) with the clips of ids - wherever they are in its groups - copied, and the tracks and the
    groups they are in; every other clip shared, not copied. (The whole level was copied for each mouse move of a drag:
    70 ms of a thousand layers.)"""
    import copy
    tracks = []
    for t in holder["tracks"]:
        clips = None
        for i, c in enumerate(t["clips"]):
            if c["id"] in ids:
                new = copy.deepcopy(c)
            elif not (c.get("compound") or project.is_group(c)) or \
                    not any(k["id"] in ids for k in project.walk_clips([{"clips": [c]}])):
                continue                                  # (a clip with nothing inside it is not gone into: 5000 layers, 12 ms)
            else:                                         # (one of them is inside: a group's tracks, a compound clip's own)
                new = copy_through(c, ids) if project.is_group(c) else copy.deepcopy(c)
            if clips is None:
                clips = list(t["clips"])
            clips[i] = new
        tracks.append(t if clips is None else dict(t, clips=clips))
    out = dict(holder, tracks=tracks)
    if project.is_group(holder) and holder.get("compound") is not None:     # (a group's tracks are its compound's: link_clip)
        out["compound"] = dict(holder["compound"], tracks=tracks)
    return out


def is_static_level(proj, path):
    """Whether the open level is a static compound (edited as layers)."""
    try:
        steps = walk_path(proj, path) if proj else []
    except (edit.EditError, KeyError):
        return False
    return bool(steps) and bool(steps[-1][1].get("static"))


def open_kid_of(proj, path):
    """The id of the open compound (None: a timeline is open)."""
    try:
        steps = walk_path(proj, path) if proj else []
    except (edit.EditError, KeyError):
        return None
    return steps[-1][2] if steps else None


class Selection(QObject):
    """Which clips of the open level are selected, and the primary one (the one the inspector shows).

    `ids` is a set kept as given (a view may change it in place; assigning it again tells the watchers). `changed`
    is emitted whenever ids or primary are set; set() changes both and tells once."""
    changed = Signal()

    def __init__(self, ids=None, primary=None):
        super().__init__()
        self._ids = set() if ids is None else ids
        self._primary = primary

    @property
    def ids(self):
        return self._ids

    @ids.setter
    def ids(self, ids):
        same = ids is not self._ids and ids == self._ids
        self._ids = ids
        if not same:
            self.changed.emit()

    @property
    def primary(self):
        return self._primary

    @primary.setter
    def primary(self, cid):
        if cid != self._primary:
            self._primary = cid
            self.changed.emit()

    def set(self, ids, primary=None):
        """Select ids (primary: one of them, else the first by id; nothing selected: None)."""
        ids = set(ids or ())
        primary = primary if primary in ids else next(iter(sorted(ids)), None)
        if ids == self._ids and primary == self._primary:
            return False
        self._ids, self._primary = ids, primary
        self.changed.emit()
        return True

    def clear(self):
        return self.set(())

    def prune(self, there):
        """Clips that went away (an undo of an add, a delete) leave the selection; the primary moves to one that is
        left. Whether it changed."""
        if self._ids <= there:
            return False
        ids = self._ids & there
        primary = self._primary if self._primary in ids else next(iter(sorted(ids)), None)
        self._ids, self._primary = ids, primary
        self.changed.emit()
        return True


class Session(QObject):
    """One project being edited: its history, the open level, the selection (see the module notes)."""
    projectChanged = Signal()
    levelChanged = Signal()
    edited = Signal(str)                 # the label of an edit done, or of one undone / redone
    liveChanged = Signal()               # values being dragged changed (set_live): not in the project yet

    def __init__(self, proj=None, path_ids=None, undo_limit=200, selection=None):
        super().__init__()
        self._proj = proj
        self.history = edit.History(proj, undo_limit) if proj is not None else None
        self._path_ids = list(path_ids or [])
        self.selection = selection if selection is not None else Selection()
        self.live = None                 # values being dragged on a canvas (set_live), drawn by shown_view(); an edit ends them

    # -- the project ------------------------------------------------------------------------------
    @property
    def proj(self):
        return self._proj

    @proj.setter
    def proj(self, proj):
        if proj is not self._proj:
            self._proj = proj
            self.projectChanged.emit()

    def open(self, proj, undo_limit=200):
        """Edit proj from now on: a fresh history, its main level open."""
        self.proj = proj
        self.history = edit.History(proj, undo_limit)
        self.path_ids = []

    # -- the open level ---------------------------------------------------------------------------
    @property
    def path_ids(self):
        return self._path_ids

    @path_ids.setter
    def path_ids(self, path):
        if path != self._path_ids or path is self._path_ids:
            self._path_ids = path
            self.levelChanged.emit()

    def container(self, root=None):
        return container_of(self._proj if root is None else root, self._path_ids)

    @contextlib.contextmanager
    def within(self, kid):
        """Compound (or timeline) kid as the open level for an edit that is not of the open one: nobody is told, nothing shows it."""
        path, self._path_ids = self._path_ids, [OPEN_PREFIX + kid]
        try:
            yield
        finally:
            self._path_ids = path

    def view(self):
        return level_view(self._proj, self._path_ids, self.container() if self._path_ids else None)

    def editing_static(self):
        return is_static_level(self._proj, self._path_ids)

    def open_kid(self):
        return open_kid_of(self._proj, self._path_ids)

    def keep_level(self):
        """After an undo (or a delete) that removed an open compound: back to the main level. Whether it was."""
        try:
            self.container()
        except (edit.EditError, KeyError):
            self.path_ids = []
            return True
        return False

    # -- edits ------------------------------------------------------------------------------------
    def run(self, label, fn, args=(), merge=None, at=None):
        """fn(project, *args) as one undo step; raises what the edit raises (the history has put the project back).
        A static compound is one frame: what comes in fills it. A compound's content may outgrow it.
        at: the id of the compound (or timeline) it is for, when that is not the open one."""
        with self.within(at) if at is not None else contextlib.nullcontext():
            result = self._run(label, fn, args, merge)
        self.edited.emit(label)
        return result

    def _run(self, label, fn, args, merge):
        static = self.editing_static()
        if static:
            inner = fn

            def fn(root, *a):
                level = self.container(root)
                if not any(edit.is_still_frame(level["tracks"], us) for us in (max(1, round(edit.US / self._proj["fps"])), level.get("duration_us"))):
                    # (made before stills were one frame from the start: what did not show in it goes on not showing)
                    edit.still_frame(root, level["tracks"], 0, (level.get("width") or 1920, level.get("height") or 1080), keep=True)
                out = inner(root, *a)
                try:
                    level = self.container(root)
                except (edit.EditError, KeyError):       # (the edit removed it: keep_level goes back up)
                    return out
                edit.flatten_static(level, self._proj["fps"])
                return out
        result = self.history.do(label, fn, *args, merge=merge)
        self.live = None
        try:
            node = self.container() if self._path_ids and not self.editing_static() else None
        except (edit.EditError, KeyError):               # (the edit removed the open compound itself: keep_level goes back up.
            node = None                                  #  The error said the edit had failed and nothing was changed)
        if node is not None:
            node["duration_us"] = max(node.get("duration_us") or 0, project.end_us(node["tracks"]))
        return result

    def apply(self, label, fn, *args, merge=None):
        """fn(open level, *args) through run()."""
        return self.run(label, lambda root, *a: fn(self.container(root), *a), args, merge)

    def undo(self):
        """The label undone (None: nothing to undo)."""
        label = self.history.undo() if self.history else None
        if label:
            self.edited.emit(label)
        return label

    def redo(self):
        label = self.history.redo() if self.history else None
        if label:
            self.edited.emit(label)
        return label

    # -- values being dragged (KiaseCut's window keeps its own: livesync.py) -------------------------
    def set_live(self, live):
        """Values a canvas is dragging, not in the project yet: (clip id, group, {key: value}) as Preview.paramsLive
        says them (group "multi": {group: {key: value}}), ({clip id: {x, y}},) as movesLive does, or None."""
        self.live = live
        self.liveChanged.emit()

    def live_ids(self):
        """The ids of the clips whose values are being dragged (set_live), or an empty set."""
        if not self.live:
            return set()
        return set(self.live[0]) if len(self.live) == 1 else {self.live[0]}

    def shown_view(self, t_us=0):
        """view() with the values being dragged in place (on a private copy of the open level then), to be drawn."""
        v = self.view()
        if not self.live:
            return v
        lvl = copy_through(self.container(), self.live_ids())
        try:
            if len(self.live) == 1:
                for cid, vals in self.live[0].items():
                    for k, val in vals.items():
                        edit.set_param(lvl, cid, "transform", k, val, t_us)
            else:
                cid, group, vals = self.live
                for g, gv in (vals.items() if group == "multi" else [(group, vals)]):
                    for k, val in gv.items():
                        edit.set_param(lvl, cid, g, k, val, t_us)
        except (edit.EditError, KeyError, TypeError, ValueError):
            return v
        return dict(v, tracks=lvl["tracks"])

    def level_clips(self):
        """Every clip of the open level, those inside groups too."""
        return list(project.walk_clips(self.container()["tracks"]))

    def selected_clips(self):
        """The selected clips of the open level, the primary first."""
        sel = self.selection
        out = [c for c in self.level_clips() if c["id"] in sel.ids]
        out.sort(key=lambda c: c["id"] != sel.primary)
        return out

    def prune_selection(self):
        """Clips that went away leave the selection."""
        return self.selection.prune({c["id"] for c in self.level_clips()})
