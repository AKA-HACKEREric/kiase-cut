"""What the parts of the main window (window_*.py) share."""
import functools

from .. import components
from ..i18n import tr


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
    if e is None:
        return None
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


def unplaced(c):
    """Clip c as far as its picture goes: its node effects without where each node sits in the editor (a node moved there
    changed nothing of the picture, and drawing the layer's small picture again made letting go of a node take half a second)."""
    es = c.get("effects")
    if not es or not any(isinstance(e.get("graph"), dict) for e in es):
        return c
    return dict(c, effects=[dict(e, graph=dict(e["graph"], nodes={
        nid: {k: v for k, v in n.items() if k not in ("x", "y")} for nid, n in e["graph"]["nodes"].items()}))
        if isinstance(e.get("graph"), dict) and isinstance(e["graph"].get("nodes"), dict) else e for e in es])
