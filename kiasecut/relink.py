"""素材找不到: which files a project names are not there, where they are used, finding them
again and pointing everything that held an old path at the new one. The window is ui/relink_dialog.py.

Every file a project holds counts (library.map_paths): media, mask and effect pictures and
videos, models, user filter files. A built-in asset's or Audio Visualizer's own picture does
not: they are drawn from their settings. Fonts have a window of their own (fonts.py)."""
import json
import os
import posixpath

from . import library, project, upright

KINDS = {"image": library.IMAGE_EXT,
         "audio": {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}}
KINDS["video"] = library.MEDIA_EXT - KINDS["image"] - KINDS["audio"]


def kind_of(path):
    """"image", "video", "audio" or "other", by the file's extension."""
    ext = os.path.splitext(path)[1].lower()
    return next((k for k, exts in KINDS.items() if ext in exts), "other")


def accepted(old):
    """The extensions a file standing in for old may have (a sound may come out of a video)."""
    kind = kind_of(old)
    if kind == "audio":
        return KINDS["audio"] | KINDS["video"]
    return KINDS.get(kind) or {os.path.splitext(old)[1].lower()}


def key(path):
    """A path as compared: slashes, and case where the system does not care."""
    return project._fold(library.slash(path))


def _drawn(role, clip):
    return role == "media" and bool(clip.get("asset") or clip.get("viz") or clip.get("obs"))


def paths(proj):
    """{path: None} of every file the project needs, in the order met."""
    out = {}

    def see(p, role, c):
        if p and not _drawn(role, c):
            out.setdefault(p)
        return p
    library.map_paths(proj, see)
    return out


def missing(proj):
    """The files of paths() that are not there."""
    found = paths(proj)
    return set(found) - library.there(found)


def entries(proj, gone):
    """One entry per file of gone, by name: {path, name, kind, library (it is in the media
    library), vfx (a shared VFX Node holds it), mix (a track's, bus's or master's sound effect does), clips: [(compound id, clip)], duration_us (as
    recorded, or None)}."""
    found = {}
    home = {c["id"]: k for k, comp in (proj.get("compounds") or {}).items()
            for t in project.all_tracks(comp["tracks"], inline=False) for c in t["clips"]}

    def see(p, role, c):
        if p in gone and not (c is not None and _drawn(role, c)):
            e = found.get(p)
            if e is None:
                e = found[p] = {"path": p, "name": os.path.basename(library.slash(p)), "kind": kind_of(p),
                                "library": False, "vfx": False, "mix": False, "clips": [], "duration_us": None, "_ids": set()}
            if role == "library":
                e["library"] = True
            elif role == "vfx":
                e["vfx"] = True
            elif c is None:                                  # (a sound effect on a track, bus or master)
                e["mix"] = True
            elif c["id"] not in e["_ids"]:
                e["_ids"].add(c["id"])
                e["clips"].append((home.get(c["id"]), c))
            if role == "media" and c.get("media", {}).get("duration_us"):
                e["duration_us"] = c["media"]["duration_us"]
        return p
    library.map_paths(proj, see)
    for it in library.lib(proj)["items"]:
        if it["path"] in found and it.get("duration_us"):
            found[it["path"]]["duration_us"] = it["duration_us"]
    for e in found.values():
        del e["_ids"]
    return sorted(found.values(), key=lambda e: (e["name"].lower(), e["path"]))


def broken(proj, gone):
    """(ids of the clips that hold a file of gone, ids of the compound clips and groups that
    have such a clip somewhere inside)."""
    own = set()
    if not gone:
        return own, set()

    def see(p, role, c):
        if c is not None and p in gone and not _drawn(role, c):
            own.add(c["id"])
        return p
    library.map_paths(proj, see)
    comps = proj.get("compounds") or {}
    memo = {}

    def bad(cid):
        """Whether compound cid has a broken clip somewhere inside."""
        if cid not in memo:
            memo[cid] = False                                # (a loop ends here)
            memo[cid] = any(c["id"] in own or ("compound_id" in c and bad(c["compound_id"]))
                            for t in project.all_tracks(comps.get(cid, {}).get("tracks", []), inline=False)
                            for c in t["clips"])
        return memo[cid]
    holding = {c["id"] for c in project.all_clips(proj) if "compound_id" in c and bad(c["compound_id"])}
    return own, holding


def _shared_tail(old, new):
    """How many folder names old and new end with alike (the files' own names aside)."""
    a, b = library.slash(old).lower().split("/")[:-1], library.slash(new).lower().split("/")[:-1]
    n = 0
    while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n


def search(folder, wanted, tick=None):
    """Look under folder for files with the names of the wanted paths: {old: new}. Among
    several of one name, the one whose folders are most like the old one's, then the least
    deep. tick(directory) is called for each folder walked; False stops the search."""
    names = {}
    for old in wanted:
        names.setdefault(os.path.basename(library.slash(old)).lower(), []).append(old)
    hits = {}
    for d, dirs, files in os.walk(folder):
        if tick is not None and tick(d) is False:
            break
        dirs.sort()
        for f in files:
            if f.lower() in names:
                hits.setdefault(f.lower(), []).append(library.norm(os.path.join(d, f)))
    return {old: min(hits[name], key=lambda new: (-_shared_tail(old, new), new.count("/"), new.lower()))
            for name, olds in names.items() if name in hits for old in olds}


def nearby(old, new, others):
    """old was found at new: where that puts others, {path: new path} for those that are there.
    Looked for beside new; at the same place from it as from old; and, when a whole tree moved,
    under the folder that took the old one's place."""
    old, new = library.slash(old), library.slash(new)
    od, nd = posixpath.dirname(old), posixpath.dirname(new)
    a, b = od.split("/"), nd.split("/")
    while len(a) > 1 and len(b) > 1 and project._fold(a[-1]) == project._fold(b[-1]):
        a.pop()
        b.pop()
    old_base, new_base = "/".join(a), "/".join(b)
    out = {}
    for path in others:
        p = library.slash(path)
        name = posixpath.basename(p)
        tries = [nd + "/" + name]
        if p.split("/")[0].lower() == od.split("/")[0].lower():
            tries.append(posixpath.normpath(nd + "/" + posixpath.relpath(posixpath.dirname(p) or ".", od or ".") + "/" + name))
        if key(p).startswith(key(old_base) + "/"):
            tries.append(new_base + p[len(old_base):])
        hit = next((t for t in tries if os.path.isfile(t)), None)
        if hit is not None:
            out[path] = library.norm(hit)
    return out


_SIZES = (("image", "img_w", "img_h", None), ("video", "vid_w", "vid_h", "vid_dur"))   # of a mask or a colour's source


def _measure(proj, infos):
    """The size and length kept beside a path follow a file that stands in for another:
    infos {new path: library.probe()'s}."""
    def media(m, info):
        if "duration_us" in info and "duration_us" in m:
            m["duration_us"] = info["duration_us"]
        if "width" in info and "width" in m:
            upright.stands_in(m, info)

    def picture(holder):
        for k, w, h, dur in _SIZES:
            info = infos.get(holder.get(k))
            if info and "width" in info:
                upright.stands_in(holder, info, (w, h))
                if dur:
                    holder[dur] = info.get("duration_us") or 0
    for it in (proj.get("library") or {}).get("items", []):
        if it["path"] in infos:
            media(it, infos[it["path"]])
    for m in (proj.get("vfx_nodes") or {}).values():
        for src in (m.get("sources") or {}).values():
            picture(src)
    for c in project.all_clips(proj):
        m = c.get("media")
        if m and m.get("path") in infos:
            media(m, infos[m["path"]])
        if c.get("mask"):
            picture(c["mask"])
        for e in c.get("effects") or []:
            for src in (e.get("sources") or {}).values():
                picture(src)


def apply(proj, mapping, infos=None):
    """Point everything that holds a path of mapping {old: new} at the new one. infos: probes of
    new files whose size or length may differ from what is recorded."""
    table = {key(old): library.slash(new) for old, new in mapping.items()}
    library.map_paths(proj, lambda p, _role, _c: table.get(key(p), p))
    if infos:
        _measure(proj, {library.slash(k): v for k, v in infos.items()})
    if "library" in proj:
        library.dedupe(proj)


def apply_text(text, mapping, infos=None):
    """The same for an undo snapshot (JSON text): relinking is not a step of the edit, so
    undoing an earlier one must not bring a lost path back."""
    low = text.lower()
    if not any(json.dumps(library.slash(old), ensure_ascii=False)[1:-1].lower() in low
               or json.dumps(old, ensure_ascii=False)[1:-1].lower() in low for old in mapping):
        return text
    data = json.loads(text)
    apply(data, mapping, infos)
    return json.dumps(data, ensure_ascii=False)
