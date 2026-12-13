"""Shortcut sets (快速鍵的組), Premiere's "Set": the built-in one is the default keys of shortcuts.py;
the user's own are files

    <root>/preset/shortcut/<name>.json
        {"kiasecut_shortcuts": 1, "name": ..., "keys": {"edit.split": ["Ctrl+B"], "edit.copy": [], ...}}

keys: only the commands whose keys differ from the default (an empty list: no key at all). A set
is named by its key: "builtin", "preset:<id>" (another editor's keys, keypresets.py: built in too, they cannot be
changed) or "user:<name>"; the active one is remembered in the settings
("shortcut_set"). A set file can be exported / imported anywhere (the same format).
"""
import json
import os

from . import keypresets, shortcuts
from .i18n import N_, tr

SUBDIR = os.path.join("preset", "shortcut")
EXT = ".json"
FORMAT = 1
BUILTIN = "builtin"
BUILTIN_NAME = N_("預設")
SETTING = "shortcut_set"
BAD_CHARS = '\\/:*?"<>|'


def folder_in(root):
    return os.path.join(root, SUBDIR)


def user_key(name):
    return "user:" + name


def preset_key(pid):
    return "preset:" + pid


PRESET_KEYS = tuple(preset_key(pid) for pid, _title, _changes in keypresets.PRESETS)


def built_in(key):
    """Whether the set is one of the program's (they cannot be changed: a change makes a set of the user's)."""
    return key == BUILTIN or key in PRESET_KEYS


def preset_changes(key):
    """The changes of a built-in set ({} for the default)."""
    if key.startswith("preset:") and key[7:] in keypresets.BY_KEY:
        return {cid: list(ks) for cid, ks in keypresets.BY_KEY[key[7:]][1].items()}
    return {}


def title(key):
    kind, _, rest = key.partition(":")
    if kind == "preset" and rest in keypresets.BY_KEY:
        return tr(keypresets.BY_KEY[rest][0])
    return tr(BUILTIN_NAME) if kind == BUILTIN else rest


def clean_name(name):
    """A set name fit for a file name, or ValueError."""
    name = "".join("_" if ch in BAD_CHARS or ord(ch) < 32 else ch for ch in name).strip().strip(".")
    if not name:
        raise ValueError(tr("名稱不能是空的"))
    if name in _built_in_names():
        raise ValueError(tr("「{name}」是內建的組的名稱").format(name=name))
    return name


def _built_in_names():
    return {BUILTIN_NAME, tr(BUILTIN_NAME)} | {t for _pid, t, _c in keypresets.PRESETS} | {tr(t) for _pid, t, _c in keypresets.PRESETS}


def path_of(where, name):
    return os.path.join(where, name + EXT)


def list_user(where):
    try:
        names = [f[:-len(EXT)] for f in os.listdir(where) if f.lower().endswith(EXT) and not f.startswith(".")]
    except OSError:
        return []
    return sorted(names, key=str.casefold)


def differences(keys):
    """The part of a full map (id -> keys) that differs from the default, as it is stored."""
    return {cid: list(ks) for cid, ks in keys.items()
            if cid in shortcuts.BY_ID and tuple(shortcuts.norm(k) for k in ks) != shortcuts.BY_ID[cid].keys}


def parse(data):
    """(changes, notes) of a set's stored form; ValueError when it is not one or a key is malformed.
    The keys of commands this program does not know (the other program's: KiaseCut and KiaseDesign keep their keys in the
    same sets) are kept as they are - written back with the set - and not used here."""
    if not isinstance(data, dict) or "kiasecut_shortcuts" not in data:
        raise ValueError(tr("不是 KiaseCut 的快速鍵檔"))
    if data["kiasecut_shortcuts"] != FORMAT:
        raise ValueError(tr("這個快速鍵檔的版本（{v}）這個程式讀不了").format(v=data["kiasecut_shortcuts"]))
    keys = data.get("keys")
    if not isinstance(keys, dict):
        raise ValueError(tr("快速鍵檔裡沒有 keys"))
    changes, notes = {}, []
    for cid, ks in keys.items():
        if not isinstance(ks, list):
            raise ValueError(tr("「{cid}」的快速鍵格式不對").format(cid=cid))
        if cid not in shortcuts.BY_ID:
            changes[cid] = [k for k in ks if isinstance(k, str)]
            notes.append(tr("「{cid}」不是這個程式的命令：留在組裡，這裡不用").format(cid=cid))
            continue
        fixed = []
        for k in ks:
            n = shortcuts.norm(k) if isinstance(k, str) else ""
            if not n:
                raise ValueError(tr("「{cid}」的快速鍵「{k}」不是有效的按鍵").format(cid=cid, k=k))
            if n not in fixed:
                fixed.append(n)
        if tuple(fixed) != shortcuts.BY_ID[cid].keys:
            changes[cid] = fixed
    return changes, notes


def others(changes):
    """The part of changes for commands this program does not know (kept for the other program)."""
    return {cid: list(ks) for cid, ks in changes.items() if cid not in shortcuts.BY_ID}


def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise ValueError(tr("讀不到快速鍵檔：{exc}").format(exc=exc)) from exc


def read(where, name):
    """(changes, notes) of the user's set."""
    return parse(_load(path_of(where, name)))


def _write_file(path, name, changes):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = {"kiasecut_shortcuts": FORMAT, "name": name, "keys": {c: list(k) for c, k in sorted(changes.items())}}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


def write(where, name, changes):
    return _write_file(path_of(where, name), name, changes)


def rename(where, old, new):
    if os.path.exists(path_of(where, new)):
        raise ValueError(tr("已經有叫「{new}」的組").format(new=new))
    changes, _ = read(where, old)
    write(where, new, changes)
    os.remove(path_of(where, old))


def remove(where, name):
    os.remove(path_of(where, name))


def free_name(where, base):
    """base, or base 2, base 3 ... the first not used by a set."""
    taken = {n.casefold() for n in list_user(where)}
    name, i = base, 1
    while name.casefold() in taken or name in _built_in_names():
        i += 1
        name = f"{base} {i}"
    return name


def export_to(path, name, changes):
    _write_file(path, name, changes)


def import_from(where, path):
    """Copy the set file at path into the user's sets under its own name (made free); (name, notes)."""
    data = _load(path)
    changes, notes = parse(data)
    base = clean_name(str(data.get("name") or os.path.splitext(os.path.basename(path))[0]))
    name = free_name(where, base)
    write(where, name, changes)
    return name, notes


def load_active(where, settings):
    """Use the set the settings remember (the default when it is gone or broken): its key."""
    key = str(settings.value(SETTING, BUILTIN) or BUILTIN)
    changes = {}
    if key.startswith("user:"):
        try:
            changes, _ = read(where, key[5:])
        except (ValueError, OSError):
            key = BUILTIN
    elif key in PRESET_KEYS:
        changes = preset_changes(key)
    else:
        key = BUILTIN
    shortcuts.set_changes(changes)
    return key
