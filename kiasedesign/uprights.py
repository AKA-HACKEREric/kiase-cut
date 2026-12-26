"""Photos that are stored turned (kiasecut/upright.py) in KiaseDesign: those of a file from before their turn was looked at stay as
they were; 選取沒轉正的圖層 finds them, 照原檔方向修正 puts them upright (圖層 menu; there only while the document has any)."""
from kiasecut import edit, project, upright
from kiasecut.i18n import tr


def add_to(menu, topbar, win):
    """The two entries of the 圖層 menu."""
    menu.addSeparator()
    acts = [topbar.act(menu, tr("選取沒轉正的圖層"), lambda: pick(win)), topbar.act(menu, tr("照原檔方向修正"), lambda: fix(win))]

    def showing():
        there = win.doc is not None and bool(upright.kept(win.doc.session.root))
        for a in acts:
            a.setVisible(there)
    menu.aboutToShow.connect(showing)


def _here(win):
    """The ids of the open artboard's layers that were left as they were (those in groups too)."""
    return [c["id"] for t in project.all_tracks(win.session.level()["tracks"]) for c in t["clips"] if upright.is_kept(c)]


def pick(win):
    ids = _here(win)
    if ids:
        win.session.select(ids, ids[-1])
    more = len(upright.kept(win.session.root)) - len(ids)
    if more:
        win.toast(tr("其他畫板還有 {n} 個沒轉正的圖層").format(n=more))


def fix(win):
    ids = set(_here(win)) & set(win.session.selected_ids)
    if ids:
        win.session.run("照原檔方向修正", lambda root: edit.fix_upright(root, ids))


def tell(win, root):
    """A document was opened."""
    n = len(upright.kept(root))
    if n:
        win.toast(tr("{n} 個圖層的照片沒轉正（圖層 → 選取沒轉正的圖層）").format(n=n))
