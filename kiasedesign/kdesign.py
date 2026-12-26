"""The .kdesign file: reading and writing a document (document.py) - core, no widget.

A zip container:

    manifest.json     {"format": "kdesign", "version", "min_reader", "written_by",
                       "document": "document.json", "preview": "preview.png",
                       "embedded": [{"kind": "image", "hash": <sha256>, "size": bytes, "file": "assets/<sha256>.png"}, ...]}
    document.json     {"frame": 0,                                  the frame time-varying effects are frozen at
                       "pages": [{"id", "name",
                                  "artboards": [{"id", "name", "x", "y", "width", "height",
                                                 "fill": "#rrggbb" or null (transparent), "clip": true,
                                                 "paint": {the rest of its paint as a 矩形's: gradient / picture fill,
                                                           stroke..., radius}, "opacity": 0 - 1, "blend": mode,
                                                 "effects": [its effects, as a layer's],      (each only when it has one)
                                                 "layers": [...]}],
                                  "pasteboard": {the same, without x / y / fill / clip}}],    (only when it holds something)
                       "variables": [...],                          the colour variables (KiaseCut's 全局參數架)
                       "project": {...}}                            what the layers share: the groups' content, VFX Nodes, fps
    assets/           the files the layers use, each named by the sha256 of its content (+ its extension), stored
                      uncompressed; the same picture used twice is there once
    preview.png       the first artboard, small

The layers are KiaseCut clips, written as KiaseCut writes them (project.dumps): "layers" is a static compound's tracks, one
layer each, and a layer's "id" never changes. Every path in them is "assets/<name>": an opened file never looks for the
pictures where they were when they were placed.

Versions: KiaseCut's rule (project.Rule, project.py). The manifest's version / min_reader are this format's (VERSION,
MIN_READER below): a file whose min_reader is past VERSION is refused (TooNew); one only newer in version opens, and what
this program does not know of it - manifest keys, document keys, page and artboard keys, files in the zip, embedded items
of other kinds (fonts) - is kept (Kept) and written back, its version numbers too. "project" carries KiaseCut's own
version numbers for the layers: a file whose layers need a newer KiaseCut than the one this KiaseDesign is built on is
refused the same way, and older layers are brought up to date as KiaseCut's projects are (project.load).

Writing is atomic: the zip is written beside the file and then put in its place (os.replace); a failure leaves the file as
it was.
"""
import hashlib
import json
import os
import re
import tempfile
import zipfile
import zlib

from kiasecut import __version__, library, project, upright

from . import document

EXT = ".kdesign"
FORMAT = "kdesign"
VERSION = 1
MIN_READER = 1
RULE = project.Rule(VERSION, MIN_READER, "KiaseDesign", f"KiaseDesign {__version__}")
TooNew = project.TooNew

MANIFEST, DOCUMENT, PREVIEW, ASSETS = "manifest.json", "document.json", "preview.png", "assets/"
ASSET_NAME = re.compile(r"^assets/([0-9a-f]{64})(\.[A-Za-z0-9]{1,10})?$")
KINDS = {"image": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".tif", ".tiff", ".avif", ".heic", ".exr"),
         "video": (".mp4", ".mov", ".mkv", ".webm", ".avi"), "font": (".ttf", ".otf", ".ttc", ".otc", ".woff", ".woff2")}
ARTBOARD_KEYS = {"design_fill": None, "design_fill_on": None, "design_clip": None, "static": None, "tracks": None}
BOARD_OWN = {"design_paint": "paint", "design_opacity": "opacity", "design_blend": "blend", "design_effects": "effects",
             "design_grids": "layout_grids", "design_slices": "slices"}


class Damaged(ValueError):
    """The file is not a .kdesign, or is one that cannot be read (cut short, a part missing or of the wrong shape)."""


ZIP_ERRORS = (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, UnicodeDecodeError)
# (what a damaged or unusual zip raises as it is read: a bad compressed stream, cut short, a method or encryption zipfile
#  has not - none of them OSError)


class Kept:
    """What a file held that this program does not know (see the module notes), carried from read() to write():
    manifest (the manifest as read), document (document.json's unknown top-level keys), members ({name in the zip: its
    bytes, or the path of its copy in the cache})."""

    def __init__(self, manifest=None, extra=None, members=None, source=None):
        self.manifest, self.document, self.members = dict(manifest or {}), dict(extra or {}), dict(members or {})
        self.source = source            # (the file read: its assets copied again when the cache lost them)


def kind_of(name):
    ext = os.path.splitext(name)[1].lower()
    return next((k for k, exts in KINDS.items() if ext in exts), "file")


def assets_dir():
    """Where an opened file's assets/ are copied to, by their names (the cache; one copy for every file that has it)."""
    d = os.path.join(document.cache_dir(), "assets")
    os.makedirs(d, exist_ok=True)
    return d


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _slash(s):
    return s.replace("\\", "/")


# -- writing -----------------------------------------------------------------------------------------------------------
def _artboard_out(kid, comp, place=None):
    """A static compound as the file's artboard (place: its {"kid", "x", "y"} on the page; None: a pasteboard)."""
    out = {"id": kid}
    if place is not None:
        out.update({k: v for k, v in place.items() if k != "kid"})          # x, y (and what a newer program put there)
    out.update({k: v for k, v in comp.items() if k not in ARTBOARD_KEYS and k not in BOARD_OWN})
    if place is not None:
        for k, name in BOARD_OWN.items():
            if comp.get(k) not in (None, {}, []):
                out[name] = comp[k]
        on = comp.get("design_fill_on", True)
        out["fill"] = comp.get("design_fill", document.ARTBOARD_FILL) if on else None
        if not on and comp.get("design_fill"):
            out["last_fill"] = comp["design_fill"]                          # (the colour it comes back with when switched on)
        out["clip"] = bool(comp.get("design_clip", True))
    out["layers"] = comp.get("tracks") or []
    return out


def _stored(data, kept, frame):
    """document.json's content for data: the document as KiaseCut stores a project (project.dumps), its paths the zip's."""
    project.stamp_version(data)
    comps = data.get("compounds") or {}
    pages = []
    for pg in data.pop("pages", None) or []:
        page = {k: v for k, v in pg.items() if k not in ("artboards", "pasteboard")}
        page["artboards"] = [_artboard_out(a["kid"], comps.pop(a["kid"]), a) for a in pg.get("artboards") or () if a["kid"] in comps]
        pb = pg.get("pasteboard")
        if pb in comps:
            page["pasteboard"] = _artboard_out(pb, comps.pop(pb))
        pages.append(page)
    data.pop("design", None)
    doc = dict(kept.document)
    doc.update(frame=frame, pages=pages, variables=data.pop("rack", None) or [], project=data)
    return doc


def _png(img):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(data)


def write(path, root, kept=None, preview=True, embed=True, missing=None):
    """Save document root as the .kdesign file path (kept: what read() gave for the file it came from, or None).
    preview: preview.png drawn now (True), a QImage to use, or False for none. embed False (KiaseCut's export, asked):
    the pictures are not put in the file - their paths are kept as they are and listed in the manifest ("linked"). The file
    is replaced only once the new one is whole; raises OSError (the old file untouched) when it cannot be written - also
    when it is read-only (a link: the file it links to is written). missing: a list given the pictures the document uses
    that are nowhere (the cache emptied, and not in the file it was read from either): not in the file written."""
    kept = kept or Kept()
    path = os.path.realpath(os.path.abspath(path))
    if os.path.exists(path) and not os.access(path, os.W_OK):
        raise PermissionError(13, os.strerror(13), path)
    cache = os.path.abspath(document.cache_dir())
    files, names = {}, {}                       # {file: its name in the zip}, {name: file}
    linked = set()

    def into(p, _role=None, _clip=None):
        """The zip name of file p (hashed once); what is not a file there stays as it is."""
        if not isinstance(p, str) or not p:
            return p
        key = os.path.abspath(p)
        if not embed:
            if os.path.isfile(key):
                linked.add(key.replace("\\", "/"))
            return p
        name = files.get(key)
        if name is None:
            if not os.path.isfile(key) and not _again(key, kept):
                if key.startswith(cache + os.sep) and missing is not None and p not in missing:
                    missing.append(p)              # (the cache's copy is gone: what the file would point at is nowhere)
                return p
            m = ASSET_NAME.match(ASSETS + os.path.basename(key)) if os.path.dirname(key) == os.path.abspath(assets_dir()) else None
            digest = m.group(1) if m else file_hash(key)         # (a copy made by read() is named by its hash already)
            name = files[key] = ASSETS + digest + os.path.splitext(key)[1].lower()
            names[name] = key
        return name

    data = json.loads(project.dumps(root))      # (a copy, as stored: the open document keeps its own paths)
    library.map_paths(data, into)
    document.map_board_paths(data, into)
    doc = _stored(data, kept, document.frame(root))
    picture = preview
    if preview is True:
        try:
            picture = document.preview(root)
        except Exception:                       # (a save never fails for its small picture)
            picture = None

    manifest = dict(kept.manifest)
    manifest["format"] = FORMAT
    project.stamp_version(manifest, rule=RULE)
    manifest["document"] = DOCUMENT
    embedded = [{"kind": kind_of(name), "hash": ASSET_NAME.match(name).group(1), "size": os.path.getsize(src), "file": name}
                for name, src in sorted(names.items())]
    others = {}
    for name, data in kept.members.items():
        if name in names:
            continue
        if isinstance(data, str) and not os.path.isfile(data) and not _again(data, kept, name):
            if missing is not None:
                missing.append(name)
            continue
        others[name] = data
    for item in kept.manifest.get("embedded") or []:                        # (fonts, and what a newer program embeds)
        if isinstance(item, dict) and item.get("file") in others:
            embedded.append(item)
    manifest["embedded"] = embedded
    if linked:
        manifest["linked"] = sorted(linked)       # (not in the file: where they were when it was written)
    else:
        manifest.pop("linked", None)
    if picture:
        manifest["preview"] = PREVIEW
    else:
        manifest.pop("preview", None)

    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "wb") as fh:
            with zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:   # (a file from before 1980)
                z.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
                z.writestr(DOCUMENT, json.dumps(doc, ensure_ascii=False, indent=1))
                for name, src in sorted(names.items()):
                    z.write(src, name, compress_type=zipfile.ZIP_STORED)
                for name, data in sorted(others.items()):
                    stored = zipfile.ZIP_STORED if name.startswith(ASSETS) else zipfile.ZIP_DEFLATED
                    if isinstance(data, bytes):
                        z.writestr(zipfile.ZipInfo(name), data, compress_type=stored)
                    else:
                        z.write(data, name, compress_type=stored)
                if picture:
                    z.writestr(zipfile.ZipInfo(PREVIEW), _png(picture), compress_type=zipfile.ZIP_STORED)
            fh.flush()
            os.fsync(fh.fileno())               # (on the handle that wrote it: Windows cannot flush one opened to read)
        os.replace(tmp, path)                   # never leave a half-written file behind
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return path


def _again(dest, kept, name=None):
    """Whether the cache's copy dest of an asset (zip name: its name under assets/) could be taken from the file it was read
    from again (kept.source) - it is there now."""
    src = kept.source if kept is not None else None
    if not src or not os.path.isfile(src):
        return False
    name = name or ASSETS + os.path.basename(dest)
    if not ASSET_NAME.match(name) or os.path.dirname(os.path.abspath(dest)) != os.path.abspath(assets_dir()):
        return False
    try:
        with zipfile.ZipFile(src) as z:
            _extract(z, z.getinfo(name), assets_dir())
    except (KeyError, OSError, Damaged) + ZIP_ERRORS:
        return False
    return os.path.isfile(dest)


# -- reading -----------------------------------------------------------------------------------------------------------
def name_of(path):
    """A file's name as the tab shows it: without its folder and ".kdesign" (or a Lunacy file's ".free")."""
    name = os.path.basename(str(path))
    for ext in (EXT, ".free"):
        if name.lower().endswith(ext):
            return name[:-len(ext)]
    return name


def read_manifest(path):
    """The manifest of file path (Damaged when it is not a .kdesign)."""
    try:
        with zipfile.ZipFile(path) as z:
            return _manifest(z, path)
    except (OSError, KeyError) + ZIP_ERRORS as exc:
        raise Damaged(f"{path}: not a KiaseDesign file ({exc})") from exc


def _manifest(z, path):
    try:
        manifest = json.loads(z.read(MANIFEST).decode("utf-8"))
    except (KeyError, ValueError) + ZIP_ERRORS as exc:
        raise Damaged(f"{path}: not a KiaseDesign file ({exc})") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise Damaged(f"{path}: not a KiaseDesign file")
    return manifest


def read_preview(path):
    """preview.png's bytes of file path (a Lunacy file's preview.webp), or None."""
    try:
        with zipfile.ZipFile(path) as z:
            return z.read("preview.webp" if str(path).lower().endswith(".free") else PREVIEW)
    except (OSError, KeyError) + ZIP_ERRORS:
        return None


def _extract(z, info, folder):
    """Zip member info (an asset named by its hash) copied to folder under its name, unless it is there already. Its
    path. Damaged when its content is not what its name says."""
    name = os.path.basename(info.filename)
    dest = os.path.join(folder, name)
    if os.path.isfile(dest) and os.path.getsize(dest) == info.file_size:
        return dest
    h = hashlib.sha256()
    tmp = f"{dest}.{os.getpid()}.tmp"
    try:
        with z.open(info) as src, open(tmp, "wb") as out:
            for chunk in iter(lambda: src.read(1 << 20), b""):
                h.update(chunk)
                out.write(chunk)
        if h.hexdigest() != ASSET_NAME.match(info.filename).group(1):
            raise Damaged(f"{info.filename} is not the file its name says (the file is damaged)")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


def _artboard_in(ab, comps, where):
    """An artboard of the file as a static compound in comps; its ({"kid", "x", "y"} for the page, compound id)."""
    if not isinstance(ab, dict) or not isinstance(ab.get("id"), str) or not isinstance(ab.get("layers", []), list):
        raise Damaged(f"{where} is not an artboard")
    comp = dict(ab)
    kid = comp.pop("id")
    if kid in comps:
        raise Damaged(f"{where}: two things are called {kid}")
    place = {"kid": kid, "x": comp.pop("x", 0), "y": comp.pop("y", 0)}
    comp["tracks"] = comp.pop("layers", [])
    comp["static"] = True
    fill = comp.pop("fill", document.ARTBOARD_FILL)
    last = comp.pop("last_fill", None)
    comp["design_fill_on"] = fill is not None
    if fill is not None or last:
        comp["design_fill"] = fill if fill is not None else last
    comp["design_clip"] = bool(comp.pop("clip", True))
    for k, name in BOARD_OWN.items():
        if name in comp:
            comp[k] = comp.pop(name)
    comps[kid] = comp
    return place, kid


def read(path):
    """Open the .kdesign file path: (root, Kept). TooNew when it needs a newer program, Damaged when it is not a
    readable .kdesign; OSError when the file cannot be read. Nothing is written to the file."""
    path = os.path.abspath(path)
    cache = document.cache_dir()
    folder = assets_dir()
    try:
        with zipfile.ZipFile(path) as z:
            manifest = _manifest(z, path)
            project.check_readable(manifest, path, RULE)
            keep_all = project.newer(manifest, RULE)
            try:
                doc = json.loads(z.read(manifest.get("document") or DOCUMENT).decode("utf-8"))
            except (KeyError, ValueError) + ZIP_ERRORS as exc:
                raise Damaged(f"{path}: the file is damaged ({exc})") from exc
            members = {}
            listed = {i.get("file"): i for i in manifest.get("embedded") or [] if isinstance(i, dict)}
            for info in z.infolist():
                name = info.filename
                if name in (MANIFEST, DOCUMENT, PREVIEW, manifest.get("document")) or name.endswith("/"):
                    continue
                if ASSET_NAME.match(name):
                    copy = _extract(z, info, folder)
                    if keep_all or (listed.get(name) or {}).get("kind") not in (None, "image", "video", "file"):
                        members[name] = copy            # (a font, or anything of a newer file: written back whoever uses it)
                else:
                    members[name] = z.read(info)       # (a part this program does not know)
    except ZIP_ERRORS as exc:
        raise Damaged(f"{path}: the file is damaged ({type(exc).__name__}: {exc})") from exc

    if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list) or not isinstance(doc.get("project", {}), dict):
        raise Damaged(f"{path}: the file is damaged (document.json)")
    doc = dict(doc)
    proj = dict(doc.pop("project", None) or {})
    comps = proj["compounds"] = dict(proj.get("compounds") or {})
    pages = []
    for i, pg in enumerate(doc.pop("pages")):
        if not isinstance(pg, dict):
            raise Damaged(f"{path}: page {i + 1} is not a page")
        page = {k: v for k, v in pg.items() if k not in ("artboards", "pasteboard")}
        page.setdefault("id", document._new_page_id())
        page.setdefault("name", "頁面 {n}".format(n=i + 1))
        page["artboards"] = [_artboard_in(ab, comps, f"{path}: page {i + 1}")[0] for ab in pg.get("artboards") or []]
        if pg.get("pasteboard") is not None:
            _place, kid = _artboard_in(pg["pasteboard"], comps, f"{path}: page {i + 1}")
            comps[kid].update(design_fill_on=False, design_clip=False)
            page["pasteboard"] = kid
        pages.append(page)
    proj.setdefault("format", project.FORMAT)
    proj["pages"] = pages
    proj["rack"] = doc.pop("variables", None) or []
    frame = doc.pop("frame", 0)
    proj["design"] = {"frame": frame}

    # the layers are a KiaseCut project: read as one (older ones brought up to date; paths "assets/…" are files beside it)
    fd, tmp = tempfile.mkstemp(prefix="open-", suffix=".json", dir=cache)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(proj, fh, ensure_ascii=False)
        try:
            # (a .kdesign is written over when it is saved, with no copy of how it was: its old photos stay as they are, 照原檔方向修正 turns them)
            root = project.load(tmp, keep_original=False, put_upright=False)
            project.turned = None                                   # (what there is to tell: upright.kept)
        except project.TooNew as exc:
            engine = project.Rule(project.VERSION, project.MIN_READER, RULE.app, RULE.written_by)
            raise TooNew(path, exc.version, exc.min_reader, exc.written_by or manifest.get("written_by"), engine) from exc
        except ValueError as exc:
            raise Damaged(str(exc).replace(tmp, path)) from exc
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    back = lambda p, _role, _clip: _slash(os.path.join(cache, p)) if ASSET_NAME.match(p) else p      # noqa: E731
    library.map_paths(root, back)                                   # (a shape's own pictures)
    upright.plan(root, keep_all=True).apply()                       # (... whose files were not found before)
    document.map_board_paths(root, back)
    project.shown_name = name_of(path)
    document.set_frame(root, frame if isinstance(frame, int) else 0)
    return root, Kept(manifest, doc, members, path)
