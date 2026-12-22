"""What the parts of the main window (window_*.py) share."""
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
