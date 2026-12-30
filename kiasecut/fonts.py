"""The fonts installed on this computer, for the text font picker, and the font map.

Text is drawn with the font *file* (textlayout.py), so the list holds files: for each the
family and style names read from it. A collection (.ttc / .otc) holds several fonts (faces):
each is listed. A font is named by a string - the file's path for its first face, as projects
have always saved it, and "path|N" for face N (split, join). An older KiaseCut sees "path|N"
as a font this computer does not have.

Reading a few hundred fonts takes a moment, so the program does it in the background and keeps
the result (CACHE_FILE in its data folder) with the date and size of every font file: the saved
list is shown at once, and read again when the files are no longer the same (refresh).

Font map: a project made on Windows names Windows font files, which Linux does not have (and
the other way round). project["font_map"] = {os_key(): {font file: font file to use}} says,
for each operating system on its own, which installed font stands in for a missing one;
clips keep the font they name, so each system draws with its own. use_map() makes this
system's part current; resolve() is what text drawing asks (textlayout.font), and map_key()
goes into every cache of drawn text, so a new choice is drawn at once.
"""
import json
import os
import re
import struct
import sys

from PIL import ImageFont

EXTS = {".ttf", ".otf", ".ttc", ".otc"}
CACHE_FILE = "fonts2.json"      # (not fonts.json: an older KiaseCut sharing the folder cannot draw "path|N")
MAX_FACES = 64
REGISTRY_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
_FACE = re.compile(r"(.*\.(?:ttc|otc))\|(\d+)", re.I | re.S)


def split(name):
    """(file, face number) of a font's name ("path" or "path|N")."""
    m = _FACE.fullmatch(name) if isinstance(name, str) else None
    return (m.group(1), int(m.group(2))) if m else (name, 0)


def join(file, face):
    """The name of face number face of a font file (the first is the file's path alone)."""
    return f"{file}|{face}" if face else file


def exists(name):
    """Whether this computer has the file of a font's name."""
    return bool(name) and os.path.exists(split(name)[0])


def font_dirs():
    out = []
    if sys.platform == "win32":
        out.append(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
        local = os.environ.get("LOCALAPPDATA")
        if local:
            out.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    elif sys.platform == "darwin":
        out += ["/System/Library/Fonts", "/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
    elif sys.platform == "android":
        out.append("/system/fonts")
    else:
        out += ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"),
                os.path.expanduser("~/.local/share/fonts")]
    return [d for d in out if os.path.isdir(d)]


def registry_files(winreg=None):
    """The font files Windows has registered, for everyone (HKLM) and for this user (HKCU):
    also those a font manager installed outside the font folders."""
    if winreg is None:
        if sys.platform != "win32":
            return []
        import winreg
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    out = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, REGISTRY_KEY) as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    value = winreg.EnumValue(key, i)[1]
                    if isinstance(value, str) and value:
                        out.append(value if os.path.isabs(value) else os.path.join(folder, value))
        except OSError:
            continue
    return out


def font_files(dirs=None, winreg=None):
    """{font file: [date, size]} of every font file this computer has (dirs: only under those):
    what tells whether the fonts changed since the list was read."""
    found = []
    for d in dirs if dirs is not None else font_dirs():
        for base, _, names in os.walk(d):
            found += [os.path.join(base, n) for n in sorted(names)]
    if dirs is None:
        found += registry_files(winreg)
    out, seen = {}, set()
    for p in found:
        key = os.path.normcase(os.path.abspath(p))       # (one in a folder and in the registry)
        if key in seen or os.path.splitext(p)[1].lower() not in EXTS:
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        seen.add(key)
        out[p.replace("\\", "/")] = [int(st.st_mtime), st.st_size]
    return out


def describe(path, face=0):
    """{path, family, style, name} of a face of a font file ("path" is its name: join), or None
    when there is no such face or it cannot be read."""
    try:
        family, style = ImageFont.truetype(path, 20, index=face).getname()
    except (OSError, ValueError):
        return None
    style = style or ""
    name = family if style.lower() in ("", "regular", "normal") else f"{family} {style}"
    return {"path": join(path.replace("\\", "/"), face), "family": family, "style": style, "name": name}


def scan(dirs=None, progress=None, cancelled=lambda: False, files=None):
    """All fonts of the font files (font_files), sorted by name (worker thread). Of two with one
    name the first is listed, first faces before the others of collections."""
    files = list(font_files(dirs) if files is None else files)
    out, seen = [], set()

    def add(info):
        if info and info["name"].lower() not in seen:
            seen.add(info["name"].lower())
            out.append(info)

    for i, p in enumerate(files):
        if cancelled():
            break
        add(describe(p))
        if progress and i % 20 == 0:
            progress((i + 1) / len(files))
    for p in files:
        if os.path.splitext(p)[1].lower() not in (".ttc", ".otc"):
            continue
        for face in range(1, MAX_FACES):
            info = None if cancelled() else describe(p, face)
            if info is None:
                break
            add(info)
    return sorted(out, key=lambda f: f["name"].lower())


def load_cache(file):
    """(fonts, font_files() as they were) saved last time, else None."""
    try:
        with open(file, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data["fonts"], list) and data["fonts"] and isinstance(data["files"], dict):
            return data["fonts"], data["files"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def save_cache(file, fonts, files):
    try:
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(file, "w", encoding="utf-8") as fh:
            json.dump({"fonts": fonts, "files": files}, fh, ensure_ascii=False)
    except OSError:
        pass


def refresh(file, known=None, dirs=None, cancelled=lambda: False):
    """The installed fonts read again and saved in file (worker thread), or None when the font
    files are still as known (font_files() of the list in use; None: read them whatever)."""
    files = font_files(dirs)
    if files == known:
        return None
    found = scan(cancelled=cancelled, files=files)
    if cancelled():
        return None
    save_cache(file, found, files)
    return found, files


# -- one face of a collection, for Qt --------------------------------------------------------------
def face_data(file, face):
    """Face number face of a collection as the bytes of a font file of its own, or None. For Qt
    (vector.py, mesh.py), which only opens the first face of a file."""
    try:
        with open(file, "rb") as fh:
            data = fh.read()
        if data[:4] != b"ttcf" or not 0 <= face < struct.unpack_from(">I", data, 8)[0]:
            return None
        at = struct.unpack_from(">I", data, 12 + 4 * face)[0]
        version, n = struct.unpack_from(">4sH", data, at)
        entries = [struct.unpack_from(">4sIII", data, at + 12 + 16 * i) for i in range(n)]
        shift = max(0, n.bit_length() - 1)
        head = [struct.pack(">4sHHHH", version, n, 16 << shift, shift, n * 16 - (16 << shift))]
        body, offset = [], 12 + 16 * n
        for tag, checksum, start, length in entries:
            head.append(struct.pack(">4sIII", tag, checksum, offset, length))
            table = data[start:start + length]
            table += b"\0" * (-len(table) % 4)
            body.append(table)
            offset += len(table)
        return b"".join(head + body)
    except (OSError, struct.error):
        return None


_changes = 0


def changed():
    """The installed fonts are not what they were: whatever was drawn with a stand-in, or from
    a file since replaced, is drawn again."""
    global _changes
    _changes += 1


def changes():
    """How many times they did (changed)."""
    return _changes


# -- font map ----------------------------------------------------------------------------------------
_map = {}
_map_key = ""


def os_key():
    """This operating system's part of project["font_map"]."""
    return "windows" if sys.platform == "win32" else "mac" if sys.platform == "darwin" else "linux"


def norm(path):
    return path.replace("\\", "/") if isinstance(path, str) else path


def use_map(mapping):
    """Make {font file: stand-in file} this system's font map (resolve, map_key)."""
    global _map, _map_key
    clean = {norm(k): norm(v) for k, v in (mapping or {}).items() if isinstance(k, str) and isinstance(v, str) and v}
    _map, _map_key = clean, json.dumps(clean, sort_keys=True, ensure_ascii=False)


def map_key():
    """Text drawn with the current map and installed fonts (for cache keys)."""
    return f"{_map_key}#{_changes}" if _changes else _map_key


def resolve(path):
    """The font file to draw with: path itself when this system has it, else its stand-in
    from the font map, else path (textlayout then falls back to a default font)."""
    if not path or exists(path):
        return path
    return _map.get(norm(path), path)


def node_fonts(proj):
    """Where node graphs name a font file, as (dict or list, key): a text node's own font (its source's font_path), a
    font node's value and what the effects' own font parameters hold and start at - of every clip's effects and of the
    shared VFX Nodes."""
    from . import project
    seen = set()
    holders = [(e.get("graph"), e.get("sources"), e.get("params")) for c in project.all_clips(proj) for e in c.get("effects") or ()]
    holders += [(m.get("graph"), m.get("sources"), m.get("params")) for m in (proj.get("vfx_nodes") or {}).values()]
    for graph, sources, params in holders:
        if not graph:
            continue
        for x in graph.get("exposed") or ():                  # (each use of a shared node has values of its own)
            if x.get("type") != "font":
                continue
            key = "expose." + x["name"]
            v = (params or {}).get(key)
            if isinstance(v, str) and v:
                yield params, key
            elif isinstance(v, dict):
                for k in v.get("keys") or ():
                    if isinstance(k[1], str) and k[1]:
                        yield k, 1
        if id(graph) in seen:
            continue
        for x in graph.get("exposed") or ():
            if x.get("type") == "font" and isinstance(x.get("default"), str) and x["default"]:
                yield x, "default"
        seen.add(id(graph))
        for src in (sources or {}).values():
            if isinstance(src.get("font_path"), str) and src["font_path"]:
                yield src, "font_path"
        for n in graph["nodes"].values():
            if n.get("type") == "font" and isinstance(n.get("value"), str) and n["value"]:
                yield n, "value"


def rack_fonts(proj):
    """Where the global parameters (rack.py) name a font file, as (dict or list, key)."""
    for p in proj.get("rack") or ():
        if p.get("kind") != "font":
            continue
        v = p.get("value")
        if isinstance(v, str) and v:
            yield p, "value"
        elif isinstance(v, dict):
            for k in v.get("keys") or ():
                if isinstance(k[1], str) and k[1]:
                    yield k, 1


def named_fonts(proj):
    """node_fonts and rack_fonts: the fonts named outside text clips."""
    yield from node_fonts(proj)
    yield from rack_fonts(proj)


def of_clip(c):
    """The font files a text clip names (keyframes and styled ranges too), as written with
    forward slashes."""
    from . import curves
    tx = c.get("text")
    if not tx:
        return set()
    p = tx.get("font_path")
    vals = [k[1] for k in p["keys"]] if curves.is_animated(p) else [p]
    vals += [st.get("font_path") for st in tx.get("styles") or []]
    return {norm(v) for v in vals if isinstance(v, str) and v}


def used(proj):
    """Every font file the project's texts name."""
    from . import project
    return set().union(*map(of_clip, project.all_clips(proj))) | {norm(d[k]) for d, k in named_fonts(proj)}


def usage(proj):
    """{font file: how many texts use it}."""
    from . import project
    out = {}
    for c in project.all_clips(proj):
        for f in of_clip(c):
            out[f] = out.get(f, 0) + 1
    for d, k in named_fonts(proj):
        out[norm(d[k])] = out.get(norm(d[k]), 0) + 1
    return out


def missing(proj, mapping):
    """The fonts the project names that this system cannot draw with: not here and without a
    stand-in in mapping (one that is here)."""
    m = {norm(k): v for k, v in (mapping or {}).items()}
    return sorted(p for p in used(proj)
                  if not exists(p) and not exists(m.get(p)))


def _words(s):
    return [w for w in re.split(r"[^0-9a-z\u3400-\u9fff]+", s.lower()) if len(w) > 1]


# common fonts of one system and what usually stands in for them on the others (by file
# name stem -> font names to look for, in order)
KNOWN = {
    "msjh": ["noto sans cjk tc", "noto sans tc", "source han sans tc", "microsoft jhenghei", "noto sans cjk"],
    "msjhbd": ["noto sans cjk tc bold", "noto sans tc bold", "microsoft jhenghei bold", "noto sans cjk"],
    "msyh": ["noto sans cjk sc", "noto sans sc", "source han sans sc", "microsoft yahei", "noto sans cjk"],
    "msyhbd": ["noto sans cjk sc bold", "noto sans sc bold", "microsoft yahei bold", "noto sans cjk"],
    "mingliu": ["noto serif cjk tc", "noto serif tc", "ar pl uming", "mingliu", "noto serif cjk"],
    "simsun": ["noto serif cjk sc", "noto serif sc", "ar pl uming", "simsun", "noto serif cjk"],
    "simhei": ["noto sans cjk sc", "wenquanyi zen hei", "simhei", "noto sans cjk"],
    "kaiu": ["ar pl ukai", "tw-kai", "dfkai-sb", "noto serif cjk"],
    "arial": ["liberation sans", "arimo", "dejavu sans", "arial"],
    "times": ["liberation serif", "tinos", "dejavu serif", "times new roman"],
    "cour": ["liberation mono", "cousine", "dejavu sans mono", "courier new"],
    "segoeui": ["noto sans", "dejavu sans", "segoe ui"],
    "notosanscjk-regular": ["microsoft jhenghei", "microsoft yahei", "noto sans cjk"],
    "notoserifcjk-regular": ["mingliu", "simsun", "noto serif cjk"],
    "dejavusans": ["segoe ui", "arial", "dejavu sans"],
    "liberationsans-regular": ["arial", "liberation sans"],
}


def guess(path, installed, remembered=None):
    """An installed font (path) to stand in for the missing font file path: the one chosen for
    it before on this computer, one with the same file name, a usual stand-in (KNOWN), or one
    whose name shares most words with it; None when nothing fits."""
    have = {f["path"] for f in installed}
    old = (remembered or {}).get(norm(path))
    if old in have:
        return old
    base = os.path.basename(norm(path)).lower()
    for f in installed:
        if os.path.basename(f["path"]).lower() == base:
            return f["path"]
    for want in KNOWN.get(os.path.splitext(base)[0], ()):
        hit = next((f["path"] for f in installed if f["name"].lower() == want), None) or \
            next((f["path"] for f in installed if f["name"].lower().startswith(want)), None)
        if hit:
            return hit
    want = set(_words(os.path.splitext(base)[0]))
    best, score = None, 0
    for f in installed:
        n = len(want & set(_words(f["name"]) + _words(os.path.splitext(os.path.basename(f["path"]))[0])))
        if n > score:
            best, score = f["path"], n
    return best
