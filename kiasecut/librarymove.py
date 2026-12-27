"""The user's Library copied into another folder (設定 → Library 位置): nothing that is there already is replaced without having been asked about.

Clips follow the Library by relative path, so a file keeps its name - and one of that name in the new folder is in its way. Move.check()
lists those before anything is written, Move.answer() takes what the user says of each, Move.copy() does it, and gives back what turned
up in the new folder meanwhile: to be asked about as well, and copy() again. All but answer() are for a worker thread.

Two files are the same - no question, and the one there stays - when their size and time are (library._same_file, as for imports), or
when their size is and every byte is (a copy that did not keep the time: a cloud folder, the presets every new Library starts with)."""
import filecmp
import os

from . import library, userlib

REPLACE, KEEP = "replace", "keep"
_SAME = "same"


def _stamp(path):
    """What tells whether a file is still the one that was looked at (a link that leads nowhere: the link's own)."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        st = os.lstat(path)
    return st.st_size, st.st_mtime_ns


def _same(a, b):
    try:
        return library._same_file(a, b) or os.path.getsize(a) == os.path.getsize(b) and filecmp.cmp(a, b, shallow=False)
    except FileNotFoundError:                            # (a link that leads nowhere)
        return False


class Clash:
    """Something of the old Library whose place in the new folder is taken. ours, theirs: (size, time in ns), None for a folder - a file
    in the way of a folder, or a folder in the way of a file, can only stay (nothing below that folder is copied then)."""

    def __init__(self, rel, ours, theirs):
        self.rel, self.ours, self.theirs = rel, ours, theirs

    @property
    def replaceable(self):
        return self.ours is not None and self.theirs is not None


class Move:
    def __init__(self, old, new, trash):
        """trash(path): puts a file that is replaced away, or raises OSError (then the copying ends there, and the file stays)."""
        self.old, self.new, self.trash = old, new, trash
        self.settled = {}                                # {relative path: (REPLACE, KEEP or _SAME, the stamp of the file there it was said of)}

    def check(self):
        """The clashes there are; writes nothing."""
        out = []
        self._folder("", False, out)
        return out

    def answer(self, answers):
        """answers: [(clash, REPLACE or KEEP)]"""
        for clash, what in answers:
            self.settled[clash.rel] = (what if clash.replaceable else KEEP, clash.theirs)

    def copy(self):
        """Copy what is not there yet and replace what was said to be; the clashes nothing was said of, which were left alone."""
        out = []
        os.makedirs(self.new, exist_ok=True)
        self._folder("", True, out)
        return out

    def _folder(self, rel, write, out):
        with os.scandir(os.path.join(self.old, rel)) as found:
            entries = sorted(found, key=lambda e: e.name)
        for e in entries:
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
            elif os.path.lexists(dst) and r not in self.settled:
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
        what, of = self.settled.get(rel, ("", None))
        if what == KEEP:
            return
        there = None if os.path.isdir(dst) else _stamp(dst)
        if what and there == of:
            if what == _SAME or not write or self._replace(src, dst, there):
                return
            there = None if os.path.isdir(dst) else _stamp(dst)
        if there is not None and _same(src, dst):
            self.settled[rel] = (_SAME, there)
            return
        self.settled.pop(rel, None)                      # (what was said was said of another file)
        out.append(Clash(rel, _stamp(src), there))

    def _replace(self, src, dst, there):
        """Whether src took the place of dst; not when dst is another file by the time the copy is ready."""
        def put_away():
            if os.path.isdir(dst) or _stamp(dst) != there:
                raise FileExistsError(dst)
            self.trash(dst)

        try:
            library.copy_new(src, dst, put_away)
        except FileExistsError:
            return False
        return True
