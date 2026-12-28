"""What was worked out for a clip behind the window (防手震, 動態追蹤: seconds to minutes, and the user goes on editing meanwhile) is put into
that clip: in the timeline or compound it is in, whichever is open by then, and only while it still shows what was looked at."""
from .. import edit, project
from ..i18n import tr


def level_of(root, kid):
    """The tracks owner with the id kid (MainWindow.level_key) in project root: the project itself for the open timeline, else the
    timeline's or compound's entry; None when it is gone."""
    return root if kid == root["active_timeline"] else root["compounds"].get(kid)


def put(win, kid, then, label, fn, gone, changed):
    """fn(level) as one undo step called label, for the clip that was `then` (a copy) as the work began, on level kid. -> (whether it was
    done, what to say if not: gone - the clip is not there any more, changed - it shows other pictures now; "" - the edit says it itself)."""
    level = level_of(win.proj, kid) if win.proj else None
    try:
        now = edit.find(level or {"tracks": []}, then["id"])[1]
    except edit.EditError:
        return False, gone
    if not project.shows_the_same(then, now, win.proj["fps"]):
        return False, changed
    with win.page_rules.allowed():                       # (it was begun where the clip could be changed)
        return win.apply_root(label, lambda root: fn(level_of(root, kid))) is not None, ""


def into(win, kid, label, fn, select=None):
    """fn(project, level kid) as one undo step, for what was on its way when the user went on (files being read, a photo being developed): into
    the timeline or compound it was asked for in, whichever page or level is open by then. Its result, or None (it is not there any more, or
    the edit says why). select: as MainWindow.apply_root's, while that level is the open one."""
    if not win.proj or level_of(win.proj, kid) is None:
        return None
    here = kid == win.level_key()
    if not here:                                         # (where a drop on the picture or on a group is to go: that is in the other level)
        win.layer_drop_at = win.centre_drop = win.group_drop_at = None

    def run(root):
        level = level_of(root, kid)
        out = fn(root, level)
        if level.get("static") and not here:             # (as Session.run does for the open one)
            edit.flatten_static(level, root["fps"])
        elif level is not root:
            level["duration_us"] = max(level.get("duration_us") or 0, project.end_us(level["tracks"]))
        return out
    with win.page_rules.allowed():
        return win.apply_root(label, run, select=select if here else None)


def where(win, kid):
    """The name of level kid, to say where it went; None: it is the open one."""
    return None if kid == win.level_key() else project.timeline(win.proj, kid).get("name") or tr("複合片段")
