"""What was worked out for a clip behind the window (防手震, 動態追蹤: seconds to minutes, and the user goes on editing meanwhile) is put into
that clip: in the timeline or compound it is in, whichever is open by then, and only while it still shows what was looked at."""
import os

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


def where(win, kid):
    """The name of level kid, to say where it went; None: it is the open one."""
    return None if kid == win.level_key() else project.timeline(win.proj, kid).get("name") or tr("複合片段")


def say_other_project(win, files):
    """What was begun in a project is done after another one was opened, or none is: nothing of it goes in there. The files are where they
    were (a recording: where that project keeps them)."""
    if files:
        folder = os.path.dirname(files[0]).replace("\\", "/")
        win.statusBar().showMessage(tr("原本的專案已經關了，沒有放進時間線；檔案還在「{folder}」").format(folder=folder), 12000)
