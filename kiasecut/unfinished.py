"""Copies that were cut off: a file is copied into a project's Media folder or the Library under a name of its own (library._copied) and
renamed once it is whole, so a program that ends half way leaves that file there - gigabytes, maybe. They are found here and never
removed: the media library lists them (ui/unfinished_copies.py), and what becomes of them is up to the user.

While a copy is made, a note says what it is going to be: a small file of the program's own (notes_dir), named after the copy's file and
locked (onlyone) until the copy is done. A note that is locked is a copy being made right now, by this program or another one; one that
is not says what a cut off copy was. One copy is a folder, right in the Library: that of the sound presets (userlib.bring_sound_presets).
Without a note (a program from before them, another computer) nothing is known but the time it was last written to."""
import contextlib
import dataclasses
import json
import os
import re
import stat
import tempfile
import time

from . import crashreport, onlyone

PREFIX, SUFFIX = ".kc-", ".part"
NAME = re.compile(re.escape(PREFIX) + r"[a-z0-9_]{8}" + re.escape(SUFFIX))         # (tempfile's names)
RECENT_S = 60                    # written to this lately, and no note: somebody may be at it
WAIT_S = 0.5                     # somebody else only looking at a note has it for less than this


@dataclasses.dataclass(frozen=True)
class Unfinished:
    path: str
    size: int
    at: float                    # when the copy was begun; without a note when it was last written to
    name: str                    # what the file was going to be called; "": not known
    source: str                  # the file it is a copy of; "": not known


def left_by_copy(path, folders=False):
    """Whether path is what a copy that was cut off - or is being made - is called and is: a file (folders: or a folder), not a link."""
    if not NAME.fullmatch(os.path.basename(path)):
        return False
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return False
    return stat.S_ISREG(mode) or folders and stat.S_ISDIR(mode)


def notes_dir():
    """The same one for every program of the family, whatever it calls itself."""
    from PySide6.QtCore import QStandardPaths
    base = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation) or os.path.expanduser("~/.local/share")
    return os.path.join(base, "KiaseCut", "copying")


def _note_of(part):
    return os.path.join(notes_dir(), os.path.basename(part) + ".json")


def new_file(folder):
    """The file a copy is written to: nobody else has its name."""
    fd, part = tempfile.mkstemp(dir=folder, prefix=PREFIX, suffix=SUFFIX)
    os.close(fd)
    return part


@contextlib.contextmanager
def noted(part, src, name):
    """While part is being made: a copy of src that is going to be called name. A copy is made all the same when that cannot be noted."""
    path, lock = _note_of(part), None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lock = onlyone.wait(path, WAIT_S)
        if lock is not None:
            lock.write(json.dumps({"part": os.path.abspath(part), "source": os.path.abspath(src), "name": name, "at": time.time()}).encode())
            lock.flush()
    except OSError as exc:
        crashreport.event(f"no note of the copy {os.path.basename(part)}: {exc}")
    try:
        yield
    finally:
        if lock is not None:
            lock.close()
            with contextlib.suppress(OSError):               # (somebody is looking at it: tidy() takes it later)
                os.remove(path)


def _read(lock):
    """What a note says: {"part", "source", "name", "at"}, or None when it says nothing (the power went)."""
    lock.seek(0)
    try:
        said = json.loads(lock.read())
        return said if all(isinstance(said[k], str) for k in ("part", "source", "name")) and isinstance(said["at"], (int, float)) else None
    except (ValueError, KeyError, TypeError):
        return None


def _look(part, folder=False):
    """The Unfinished at part (folder: it may be one); None when it is no such file, or one being written right now."""
    try:
        if not left_by_copy(part, folder):
            return None
        st = os.lstat(part)
        said = None
        try:
            lock = onlyone.wait(_note_of(part), WAIT_S, make=False)
        except FileNotFoundError:
            pass
        else:
            if lock is None:
                return None
            with lock:
                said = _read(lock)
        if said is None and abs(time.time() - st.st_mtime) < RECENT_S:
            return None
        size = st.st_size
        if stat.S_ISDIR(st.st_mode):
            size = sum(os.lstat(os.path.join(d, n)).st_size for d, _dirs, names in os.walk(part) for n in names)
    except OSError as exc:                                   # (gone meanwhile, or done)
        crashreport.event(f"{os.path.basename(part)} was not looked at: {exc}")
        return None
    said = said or {"name": "", "source": "", "at": st.st_mtime}
    return Unfinished(part.replace("\\", "/"), size, said["at"], said["name"], said["source"])


def find(folder, library=False):
    """The cut off copies in folder and the folders below it (the hidden ones too: compounds/.media), the newest first. library: folder is
    the Library, where one may be a folder."""
    found, top = [], library
    for d, dirs, names in os.walk(folder):
        found += [_look(os.path.join(d, n)) for n in names if NAME.fullmatch(n)]
        if top:
            found += [_look(os.path.join(d, n), True) for n in dirs if NAME.fullmatch(n)]
            top = False                                      # (right in it only)
    return sorted(filter(None, found), key=lambda f: -f.at)


def tidy():
    """Take away the notes (never the files) of copies that are not there any more. One whose whole folder is away stays: a drive that is
    not plugged in."""
    try:
        names = os.listdir(notes_dir())
    except FileNotFoundError:
        return
    for name in names:
        path = os.path.join(notes_dir(), name)
        try:
            lock = onlyone.claim(path, make=False)
            if lock is None:
                continue
            with lock:
                said = _read(lock)
                recent = abs(time.time() - os.fstat(lock.fileno()).st_mtime) < RECENT_S          # (one being begun says nothing yet)
            if not recent if said is None else os.path.isdir(os.path.dirname(said["part"])) and not os.path.lexists(said["part"]):
                os.remove(path)
        except OSError as exc:
            crashreport.event(f"the note {name} stays: {exc}")
