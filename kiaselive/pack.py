"""One scene as a file (.klive), to keep or for another computer: 匯出場景… and 匯入場景… in the editor (window.py).

A zip:
    manifest.json    {"format", "version", "min_reader", "scene": its compound's id, "name", "files": [{"name", "in"}]}
    project.json     a KiaseCut project of the scene, what it shows and the global parameters it reads (so an old one is brought up to
                     date as any project is); a file is written in it as TAG + its number + "/" + its name
    files/0 …        the files, by their number in the manifest. "in": where one goes in the project's folder - "" beside the scene's
                     others in Media, FONTS, or the folder of Media the built-in assets' own files are in (assets.FOLDER, MODEL_FOLDER)

The fonts Windows comes with are left out: every Windows has them, they are large, and they are not to be handed on.
"""
import copy
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
import zlib

from kiasecut import assets, edit, fonts, library, project, rack, userlib, workspace
from kiasecut.i18n import tr

from . import scenes

EXT = ".klive"
FORMAT, VERSION, MIN_READER = "kiaselive-scene", 1, 1
TAG = "@klive/"
FONTS = "Fonts"
OWN_FOLDERS = (assets.FOLDER, assets.MODEL_FOLDER)
CHUNK = 1 << 20
# the font files of Windows 10 and 11 (the start of their names)
WINDOWS_FONTS = ("arial", "ariblk", "bahnschrift", "calibri", "cambria", "candara", "cascadia", "comic", "consola", "constan", "corbel",
                 "cour", "ebrima", "framd", "gabriola", "gadugi", "georgia", "holomdl2", "impact", "inkfree", "javatext", "kaiu", "l_10646",
                 "leelawui", "leeluisl", "lucon", "malgun", "marlett", "meiryo", "micross", "mingliu", "mmrtext", "monbaiti", "msgothic",
                 "msjh", "msyh", "msyi", "mvboli", "nirmala", "ntailu", "pala", "phagspa", "segmdl2", "segoe", "seguibl", "seguiemj",
                 "seguihis", "seguili", "seguisb", "seguisli", "seguisym", "seguivar", "simfang", "simhei", "simkai", "simsun", "sitka",
                 "sylfaen", "symbol", "tahoma", "taile", "times", "trebuc", "verdana", "webdings", "wingding", "yugoth")


class PackError(ValueError):
    pass


def _strings(obj, fn, key=None):
    """obj with fn(text) for every text in it but the words of a text layer; the lists and dicts are changed in place."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            obj[k] = _strings(v, fn, k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = _strings(v, fn, key)
    elif isinstance(obj, str) and key not in ("content", "name"):
        return fn(obj)
    return obj


def _windows_font(path):
    here = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    return library.within(library.norm(path), library.norm(here)) and os.path.basename(path).lower().startswith(WINDOWS_FONTS)


# -- out -----------------------------------------------------------------------------------------------------
def _alone(proj, kid):
    """A project with nothing but compound kid, what it shows, and the global parameters they read."""
    p = project.new(proj["width"], proj["height"], proj["fps"])
    comps = userlib.own_compounds(proj, kid)
    for comp in comps.values():
        for k in ("kdesign", "library_source", "folder"):            # (what ties one to this project and this computer)
            comp.pop(k, None)
    while p["active_timeline"] in comps:                             # (its own empty timeline is none of them)
        old = p["active_timeline"]
        p["active_timeline"] = old + "x"
        p["compounds"][old + "x"] = p["compounds"].pop(old)
    p["compounds"].update(comps)
    p["rack"] = copy.deepcopy(rack.params(proj))
    project.link(p)
    nodes = {n.get("value") for n in edit._rack_nodes(p)}
    want = {q["name"] for q in p["rack"] if q["name"] in nodes or rack.users(p, q["name"]) or _component_reads(comps, q["name"])}
    while True:                                                      # (and what those read in turn)
        more = {n for q in p["rack"] if q["name"] in want for n in rack.refs(p, q)} - want
        if not more:
            break
        want |= more
    p["rack"] = [q for q in p["rack"] if q["name"] in want]
    if not p["rack"]:
        del p["rack"]
    return p


def _component_reads(comps, name):
    return any(name in rack._names(x) for comp in comps.values() for q in comp.get("params") or () for x in (q.get("exprs") or {}).values())


def gather(proj, kid):
    """What export writes: (manifest, project, [file]) and the names of the files that are not there (left out)."""
    data = project.stamp_version(json.loads(project.dumps(_alone(proj, kid))))
    data.pop("written_by", None)
    files, entries, number, missing = [], [], {}, []

    def there(s):
        ext = os.path.splitext(fonts.split(s)[0])[1].lower()
        path, face = fonts.split(fonts.resolve(s) if ext in fonts.EXTS else s)          # (its stand-in, where it has one: 字體對應)
        if not project.is_abs(path) or not os.path.isfile(path):
            return gone(s) if ext in fonts.EXTS else s
        ext = os.path.splitext(path)[1].lower()
        if ext in fonts.EXTS and _windows_font(path):
            return s
        key = library.norm(path)
        if key not in number:
            number[key] = len(files)
            files.append(path)
            up = os.path.basename(os.path.dirname(key))
            entries.append({"name": os.path.basename(key), "in": FONTS if ext in fonts.EXTS else up if up in OWN_FOLDERS else ""})
        return f"{TAG}{number[key]}/" + fonts.join(os.path.basename(key), face)

    def gone(path):                                                  # (its name only: the rest says how this computer's folders are called)
        if path and project.is_abs(path):
            missing.append(os.path.basename(path.replace("\\", "/")))
            return missing[-1]
        return path
    _strings(data["compounds"], there)
    _strings(data.get("vfx_nodes") or {}, there)
    _strings(data.get("rack") or [], there)
    project._map_paths(data, gone)
    manifest = {"format": FORMAT, "version": VERSION, "min_reader": MIN_READER, "scene": kid,
                "name": proj["compounds"][kid].get("name") or "", "files": entries}
    return (manifest, data, files), sorted(set(missing))


def write(gathered, path, progress=lambda p: None):
    """gather's scene as the file path."""
    manifest, data, files = gathered
    total, done = sum(os.path.getsize(f) for f in files) or 1, 0
    tmp = f"{path}.{uuid.uuid4().hex[:6]}.tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
            z.writestr("project.json", json.dumps(data, ensure_ascii=False))
            for i, f in enumerate(files):
                info = zipfile.ZipInfo(f"files/{i}")                 # (as it is: pictures and videos do not get smaller)
                info.file_size = os.path.getsize(f)
                with open(f, "rb") as src, z.open(info, "w") as dst:
                    while chunk := src.read(CHUNK):
                        dst.write(chunk)
                        done += len(chunk)
                        progress(min(1.0, done / total))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# -- in ------------------------------------------------------------------------------------------------------
def _file_name(name):
    """A packed file's name as one that is safe in this project's folder."""
    name = workspace.safe_name(os.path.basename(str(name).replace("\\", "/")), "file")
    return "_" + name if re.match(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name) else name


def _same(path, info):
    """Whether the file at path is the packed one."""
    if os.path.getsize(path) != info.file_size:
        return False
    crc = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            crc = zlib.crc32(chunk, crc)
    return crc == info.CRC


def read(path, root, progress=lambda p: None):
    """The scene of file path: (its project, its compound's id), its files put in the project folder root (one that is there already is
    used). PackError when it is no scene, project.TooNew when it needs a newer program."""
    made = []
    try:
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            if manifest.get("format") != FORMAT:
                raise PackError(tr("不是 KiaseLive 場景檔"))
            if int(manifest.get("min_reader", 1)) > VERSION:
                raise PackError(tr("這個場景檔需要較新版本的 KiaseLive"))
            entries = [(_file_name(e.get("name")), e.get("in") or "") for e in manifest["files"]]
            infos = [z.getinfo(f"files/{i}") for i in range(len(entries))]
            total = sum(i.file_size for i in infos)
            if total > shutil.disk_usage(root).free:
                raise PackError(tr("磁碟空間不夠：這個場景的檔案要 {size}").format(size=workspace.show_size(total)))
            with tempfile.TemporaryDirectory() as tmp:
                held = os.path.join(tmp, "project.json")
                away = library.norm(tmp) + "/"
                with open(held, "wb") as fh:
                    fh.write(z.read("project.json"))
                proj = project.load(held, keep_original=False)
            kid = manifest["scene"]
            if kid not in proj["compounds"] or not proj["compounds"][kid].get("static"):
                raise PackError(tr("場景檔壞了"))
            media, installed = workspace.media_dir(root), None
            beside = os.path.join(media, workspace.safe_name(manifest.get("name"), "KiaseLive"))
            at, done = [], 0
            for (name, where), info in zip(entries, infos):
                if where == FONTS:
                    if installed is None:
                        installed = {}
                        for f in fonts.font_files():
                            installed.setdefault(os.path.basename(f).lower(), f)
                    have = installed.get(name.lower())
                    if have and _same(have, info):                   # (this computer has the font)
                        at.append(library.norm(have))
                        continue
                folder = os.path.join(root, FONTS) if where == FONTS else os.path.join(media, where) if where in OWN_FOLDERS else beside
                os.makedirs(folder, exist_ok=True)
                (stem, ext), n = os.path.splitext(name), 1
                dst = os.path.join(folder, name)
                while os.path.exists(dst) and not (os.path.isfile(dst) and _same(dst, info)):
                    n += 1                                           # (another file of that name; one brought in before is used again)
                    dst = os.path.join(folder, f"{stem} ({n}){ext}")
                if not os.path.exists(dst):
                    made.append(dst)
                    with z.open(info) as src, open(dst, "wb") as out:
                        while chunk := src.read(CHUNK):
                            out.write(chunk)
                            done += len(chunk)
                            progress(min(1.0, done / (total or 1)))
                at.append(library.norm(dst))

        def put(s):                                                  # (project.load took it for a path inside its own folder)
            i = s.find(TAG)
            if i < 0:                                                # (one that was lost already: where it can be put back)
                return library.norm(os.path.join(beside, os.path.basename(s))) if library.norm(s).startswith(away) else s
            n, _, name = s[i + len(TAG):].partition("/")
            return fonts.join(at[int(n)], fonts.split(name)[1]) if n.isdigit() and int(n) < len(at) else s
        data = json.loads(project.dumps(proj))
        for k in ("compounds", "vfx_nodes", "rack"):
            _strings(data.get(k) or {}, put)
        return project.link(data), kid
    except (KeyError, TypeError, ValueError, AttributeError, zipfile.BadZipFile, OSError, zlib.error) as exc:
        for f in made:
            try:
                os.remove(f)
            except OSError:
                pass
        if isinstance(exc, (PackError, project.TooNew, OSError)):
            raise
        raise PackError(tr("場景檔壞了")) from exc


def is_empty(proj, kid):
    """Whether kid is a scene with nothing in it."""
    comp = proj["compounds"].get(kid)
    return bool(comp and comp.get("static") and not any(t["clips"] for t in project.all_tracks(comp["tracks"])))


def merge(root, got, kid, into=None):
    """The scene kid of project got (read) into project root: in the place of scene into while that is empty (what shows it shows this one
    then), else as a scene of its own. Returns its id."""
    got = copy.deepcopy(got)                                         # (an edit may be run again: redo)
    project.link(got)
    for p in list(rack.params(got)):
        other = rack.by_name(root, p["name"])
        same = other is not None and {k: v for k, v in other.items() if k != "id"} == {k: v for k, v in p.items() if k != "id"}
        if other is not None and not same:                           # (a name that is another thing here)
            n = 2
            while rack.name_problem(root, f"{p['name']}{n}") or rack.name_problem(got, f"{p['name']}{n}", p["id"]):
                n += 1
            edit.rename_rack_param(got, p["id"], f"{p['name']}{n}")
        if not same:
            mine = edit.add_rack_param(root, p["name"], kind=rack.kind_of(p), items=p.get("items"))
            mine.update({k: v for k, v in p.items() if k not in ("id", "name", "kind", "items")})
    names = {n for k, n in scenes.listed(root) if k != into or not is_empty(root, into)}
    comps = project.inline_vfx(json.loads(project.dumps(got))["compounds"], got)
    first = comps[kid].get("name") or tr("靜態片段")
    name, n = first, 2
    while name in names:
        name, n = f"{first} {n}", n + 1
    new = edit.add_library_compound(root, {"compounds": {k: comps[k] for k in userlib.compound_deps(got, kid)}, "root": kid, "name": name,
                                           "source": uuid.uuid4().hex})
    comp = root["compounds"][new]
    del comp["library_source"]                                       # (each time it is brought in it is a copy of its own)
    if into and is_empty(root, into):
        del root["compounds"][new]
        there = root["compounds"][into]
        there.clear()
        there.update(comp)
        new = into
    project.link(root)
    return new
