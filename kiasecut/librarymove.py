"""The user's Library copied into another folder (設定 → Library 位置). Nothing in either folder is ever replaced or removed here.

Clips follow the Library by relative path, so a file keeps its name - and one of that name in the new folder is in its way. Move.check()
lists those before anything is written; Move.keep() notes that the user knows them to stay as they are; Move.copy() copies the rest, and
gives back what turned up in the new folder meanwhile, left alone too. check() and copy() are for a worker thread.

Files whose content is the same, byte for byte, are not in each other's way: the one there stays, and nobody is asked.

A folder that cannot be the Library is refused at the start (CannotMove). So are two that lie in one another, however they are spelled or
linked: what is copied would be found again as something to copy, without end."""
import json
import os
import re

from . import library, project, relink, userlib
from .i18n import tr

CHUNK = 1 << 20


class Stopped(Exception):
    """check() was told to stop."""


def _stamp(path):
    """(size, time in ns) of a file (a link that leads nowhere: the link's own)."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        st = os.lstat(path)
    return st.st_size, st.st_mtime_ns


class CannotMove(Exception):
    """Why the Library cannot become that folder, in words for the user. Nothing has been written."""


def real(path):
    return library.slash(os.path.realpath(path))


def same_place(a, b):
    """Whether two paths real() gave are one folder (mounted twice, or in a file system that does not care for case: by its number too)."""
    if project._fold(a) == project._fold(b):
        return True
    try:
        x, y = os.stat(a), os.stat(b)
    except OSError:
        return False
    return bool(x.st_ino) and os.path.samestat(x, y)


def holds(folder, path):
    """Whether path (real() gave both) is folder or somewhere in it."""
    while not same_place(folder, path):
        up = os.path.dirname(path)
        if up == path:
            return False
        path = up
    return True


class Clash:
    """Something of the old Library whose place in the new folder is taken. ours, theirs: (size, time in ns), None for a folder - with a
    file in the way of a folder, nothing below that folder is copied."""

    def __init__(self, rel, ours, theirs):
        self.rel, self.ours, self.theirs = rel, ours, theirs


class Move:
    def __init__(self, old, new):
        self.old, self.new = old, new
        self.stop = False                                # (set from the window's thread: check() raises Stopped)
        self.kept = set()                                # the relative paths the user knows of
        self.same = {}                                   # {relative path: the stamp of the file there that was found to be the same}

    def check(self):
        """The clashes there are; writes nothing. CannotMove: this folder it cannot be."""
        self.fits()
        self._apart()
        out = []
        self._folder("", False, out)
        return out

    def fits(self):
        """CannotMove when files in the new folder have the names of folders a Library needs: it could be moved there but not used."""
        if os.path.lexists(self.new) and not os.path.isdir(self.new):
            raise CannotMove(tr("這個位置是一個檔案，請選擇資料夾。"))
        names = userlib.in_the_way(self.new)
        if names:
            raise CannotMove(tr("新位置有檔案佔用了 Library 要用的資料夾名稱：{names}。\n請先把它們移走或改名，或選別的位置。").format(
                names=tr("、").join(f"「{name}」" for name in names)))

    def _apart(self):
        old, new = real(self.old), real(self.new)
        if same_place(old, new):
            raise CannotMove(tr("新的位置和目前的 Library 是同一個資料夾：\n{path}").format(path=old))
        for inner, outer in ((new, old), (old, new)):
            if holds(outer, inner):
                raise CannotMove(tr("新的位置和目前的 Library 不能一個在另一個裡面：\n{inner}\n在這個資料夾裡面：\n{outer}").format(inner=inner, outer=outer))
        self._links("", old, new, [old])

    def _links(self, rel, old, new, above):
        """The same for the folders in them that are links, and for one that leads back to a folder it is in. old, new: folder rel of each
        as real() has it; above: the old ones on the way to it."""
        with os.scandir(old) as found:
            names = sorted(e.name for e in found if e.is_dir())
        for name in names:
            if self.stop:
                raise Stopped()
            r = f"{rel}/{name}" if rel else name
            a, b = real(f"{old}/{name}"), real(f"{new}/{name}")
            if project._fold(a) != project._fold(f"{old}/{name}") or project._fold(b) != project._fold(f"{new}/{name}"):
                if any(holds(a, folder) for folder in above):
                    raise CannotMove(tr("Library 裡的「{name}」是連結，會繞回它自己所在的資料夾，沒辦法複製：\n{path}").format(name=r, path=a))
                if not same_place(a, b) and (holds(a, b) or holds(b, a) or holds(above[0], b)):
                    raise CannotMove(tr("「{name}」是連結，讓新的位置和目前的 Library 一個在另一個裡面：\n{inner}\n{outer}").format(name=r, inner=a, outer=b))
            self._links(r, a, b, [*above, a])

    def keep(self, clashes):
        self.kept |= {clash.rel for clash in clashes}

    def copy(self):
        """Copy what is not there yet; the clashes that are not among those kept."""
        out = []
        os.makedirs(self.new, exist_ok=True)
        self._folder("", True, out)
        return out

    def _folder(self, rel, write, out):
        with os.scandir(os.path.join(self.old, rel)) as found:
            entries = sorted(found, key=lambda e: e.name)
        for e in entries:
            if self.stop:
                raise Stopped()
            r = f"{rel}/{e.name}" if rel else e.name
            if r == userlib.INDEX:                       # (what was found out about the files, by their full paths: no use elsewhere)
                continue
            dst = os.path.join(self.new, r)
            if not e.is_dir():
                self._file(e.path, dst, r, write, out)
                continue
            if write and not os.path.lexists(dst):
                os.makedirs(dst, exist_ok=True)
            if os.path.isdir(dst):
                self._folder(r, write, out)
            elif os.path.lexists(dst) and r not in self.kept:
                out.append(Clash(r, None, _stamp(dst)))

    def _file(self, src, dst, rel, write, out):
        if not os.path.lexists(dst):
            if not write:
                return
            try:
                library.copy_new(src, dst)
                return
            except FileExistsError:                      # (it came while ours was being copied)
                pass
        if rel in self.kept:
            return
        there = None if os.path.isdir(dst) else _stamp(dst)
        if there is not None:
            if self.same.get(rel) == there:              # (compared a moment ago)
                return
            if self._equal(src, dst):
                self.same[rel] = there
                return
        out.append(Clash(rel, _stamp(src), there))

    def _equal(self, a, b):
        """Whether two files hold the same, byte for byte."""
        try:
            if os.path.getsize(a) != os.path.getsize(b):
                return False
            with open(a, "rb") as fa, open(b, "rb") as fb:
                while True:
                    if self.stop:
                        raise Stopped()
                    x, y = fa.read(CHUNK), fb.read(CHUNK)
                    if x != y:
                        return False
                    if not x:
                        return True
        except FileNotFoundError:                        # (a link that leads nowhere)
            return False


def used(proj, texts, root):
    """The files under root that a project, or its undo history (texts: edit.History.texts()), holds: {relative path}."""
    found = set(relink.paths(proj))
    head = json.dumps(library.slash(root) + "/", ensure_ascii=False)[:-1]
    held = re.compile(re.escape(head) + r'(?:[^"\\]|\\.)*"', re.IGNORECASE)
    for text in texts:
        found.update(map(json.loads, held.findall(text)))
    return {library.slash(p)[len(root) + 1:] for p in found if library.within(p, root)}


def measured(new, rels):
    """What the files at rels in folder new are: ({path: library.probe()'s}, [those that could not be read]). One that is not there, or
    has no size or length, is left out."""
    infos, failed = {}, []
    for rel in sorted(rels):
        path = f"{library.slash(new)}/{rel}"
        if relink.kind_of(path) == "other" or not os.path.isfile(path):
            continue
        try:
            infos[path] = library.probe(path)
        except Exception:                                # (whatever a reader says of a broken file: the user is told which)
            failed.append(path)
    return infos, failed
