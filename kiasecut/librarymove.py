"""The user's Library copied into another folder (設定 → Library 位置). Nothing in either folder is ever replaced or removed here.

Clips follow the Library by relative path, so a file keeps its name - and one of that name in the new folder is in its way. Move.check()
lists those before anything is written; Move.keep() notes that the user knows them to stay as they are; Move.copy() copies the rest, and
gives back what turned up in the new folder meanwhile, left alone too. check() and copy() are for a worker thread.

Files whose content is the same, byte for byte, are not in each other's way: the one there stays, and nobody is asked."""
import os

from . import library, userlib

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
        """The clashes there are; writes nothing."""
        out = []
        self._folder("", False, out)
        return out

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
