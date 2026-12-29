"""The user's own Library: one folder shared by every project.

    <Library>/              default: Documents/KiaseCut/Library (the user can move it in the settings)
        videos/  images/  sounds/     media the user keeps for reuse
        filters/                       filter files (.glsl, see filters/FORMAT.md)
        textstyles/                    saved text looks (.json)
        compounds/                     saved compounds (.kccomp): transitions, titles, …
            .media/                    files they use that were not in the Library (hidden)
        shapes/                        saved pen paths and lines (.kcpath): the 基礎物件 of the Library
        presets/                       效果預設: chains of effects made up already (.kcfx), a few to start
        soundpresets/                  聲音效果預設: chains of sound effects (.kcsfx)

Inside a category the user can make folders as they like. A file inside the Library is not
copied into a project's Media folder: clips use it where it is (the project file stores it
as "@library/videos/x.mp4", so it follows the Library when that is moved or lives elsewhere
on another computer). Every category is a library mirror (see library.py): its folders are
directories, its items are files.
"""
import json
import os
import secrets
import shutil

from . import library, project, unfinished, upright, workspace
from .i18n import N_, tr

APP_FOLDER = "KiaseCut"
CATEGORIES = (("videos", "影片"), ("images", "圖片"), ("sounds", "音效"), ("filters", "效果"),
              ("textstyles", "文字樣式"), ("compounds", "複合片段"), ("presets", "效果預設"), ("soundpresets", "聲音效果預設"),
              ("shapes", "向量圖形"))
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".ts", ".mts"}
SOUND_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
EXTS = {"videos": VIDEO_EXT, "images": library.IMAGE_EXT, "sounds": SOUND_EXT,
        "filters": {".glsl"}, "textstyles": {".json"}, "compounds": {".kccomp"}, "presets": {".kcfx"},
        "shapes": {".kcpath"}, "soundpresets": {".kcsfx"}}
COMPOUND_EXT = ".kccomp"
PRESET_EXT = ".kcfx"
SHAPE_EXT = ".kcpath"
STARTER_PRESETS = (                 # (name, [(filter, its params)]): put in a new Library's presets/
    (N_("復古錄影帶"), [("builtin:vhs", {}), ("builtin:grain", {}), ("builtin:vignette", {})]),
    (N_("電影感"), [("builtin:split_tone", {}), ("builtin:grain", {"amount": 0.15}), ("builtin:letterbox", {})]),
    (N_("夢幻光暈"), [("builtin:glow", {}), ("builtin:light_leak", {})]),
    (N_("老電視"), [("builtin:crt", {}), ("builtin:rgb_shift", {}), ("builtin:scanlines", {})]),
    (N_("黑白老片"), [("builtin:grayscale", {}), ("builtin:old_film", {})]),
)
COMPOUND_MEDIA = ".media"       # (a hidden folder: not listed in the Library)
INDEX = ".index.json"


def default_root(documents):
    return os.path.join(documents, APP_FOLDER, "Library").replace("\\", "/")


def category_dir(root, key):
    return library.norm(os.path.join(root, key))


EXAMPLE = "Example.glsl.txt"     # not .glsl, so the example is not listed (and used) as a filter


def in_the_way(root):
    """The names of the folders a Library needs (its categories) that something else has in folder root: it cannot be used as one."""
    names = [key for key, _ in CATEGORIES] + [TRANSITIONS]
    return [name for name in names if os.path.lexists(os.path.join(root, name)) and not os.path.isdir(os.path.join(root, name))]


def ensure_layout(root):
    """Create the category folders, and put the filter format notes and an example filter
    where people look for them. What is there already stays as it is - the example that older versions put in
    as a filter (filters/Example.glsl) too: a clip may use it."""
    brought = bring_sound_presets(root)
    for key, _ in CATEGORIES:
        if key == "soundpresets" and not brought:        # (no empty folder made: it would pass for a Library that has been brought over)
            continue
        new = not os.path.isdir(category_dir(root, key))
        os.makedirs(category_dir(root, key), exist_ok=True)
        if new and key == "presets":                     # (once: the user may delete them)
            for name, chain in STARTER_PRESETS:
                save_preset(category_dir(root, key), tr(name, "name"), [{"filter": ref, "params": params} for ref, params in chain],
                            root)
    from . import fx
    folder = category_dir(root, "filters")
    for name, src in (("FORMAT.md", fx.doc_path()), (EXAMPLE, fx.template_path())):
        dst = os.path.join(folder, name)
        if not os.path.lexists(dst) and os.path.exists(src):         # (a link that leads nowhere: copyfile would write where it leads)
            shutil.copyfile(src, dst)
    os.makedirs(transitions_dir(root), exist_ok=True)


def readable(root):
    """Whether a Library that was at root is there still: a drive that was unplugged may leave the empty folder it was mounted on."""
    return any(os.path.isdir(category_dir(root, key)) for key, _ in CATEGORIES)


def make(root):
    """Folder root as a Library that can be used, made when it is not there. OSError: it cannot be."""
    os.makedirs(root, exist_ok=True)
    ensure_layout(root)


def category_of(path, root):
    """Which category folder of the Library a path is in: its key, "" for elsewhere in the
    Library, None when it is not in the Library at all."""
    if not root or not library.within(path, library.norm(root)):
        return None
    rel = library.slash(library.norm(path))[len(library.norm(root)) + 1:]
    top = rel.split("/")[0]
    return top if top in dict(CATEGORIES) else ""


def inside(path, root):
    return category_of(path, root) is not None


# -- what is known about the files (probing a video takes a moment, so remember it) ---------------
class Prober:
    """probe() with a memory kept in <Library>/.index.json (path, size and time decide)."""

    def __init__(self, root):
        self.file = os.path.join(root, INDEX)
        try:
            with open(self.file, encoding="utf-8") as fh:
                self.cache = json.load(fh)
        except (OSError, ValueError):
            self.cache = {}
        self.dirty = False

    def __call__(self, path):
        st = os.stat(path)
        key = [st.st_size, round(st.st_mtime, 2)]
        hit = self.cache.get(path)
        if hit and hit["key"] == key and ("width" not in hit["info"] or "turn" in hit["info"]):       # (else: from before turns were looked at)
            return dict(hit["info"])
        ext = os.path.splitext(path)[1].lower()
        if ext == ".glsl":
            info = {"kind": "filter"}
        elif ext == ".json":
            info = {"kind": "textstyle"}
        elif ext == COMPOUND_EXT:
            info = {"kind": "compound"}
        elif ext == PRESET_EXT:
            info = {"kind": "preset"}
        elif ext == SOUND_EXT_PRESET:
            info = {"kind": "soundpreset"}
        elif ext == SHAPE_EXT:
            info = {"kind": "shape"}
        else:
            info = library.probe(path)
        self.cache[path] = {"key": key, "info": info}
        self.dirty = True
        return dict(info)

    def save(self):
        if self.dirty:
            try:
                with open(self.file, "w", encoding="utf-8") as fh:
                    json.dump(self.cache, fh)
            except OSError:
                pass
            self.dirty = False


class UserLibrary:
    """The Library as the program sees it: one mirror (library dict) per category."""

    def __init__(self, root):
        self.root = library.norm(root)
        self.cats = {}
        for key, _ in CATEGORIES:
            self.cats[key] = {"library": {"folders": [], "items": [], "prefix": "mu"}, "tracks": []}

    def mirror(self, key):
        return library.Mirror(category_dir(self.root, key))

    def lib(self, key):
        return self.cats[key]["library"]

    def proj(self, key):
        return self.cats[key]

    def find(self, item_id):
        """(category key, item) for an item id of any category, or (None, None)."""
        for key, _ in CATEGORIES:
            for it in self.lib(key)["items"]:
                if it["id"] == item_id:
                    return key, it
        return None, None

    def find_path(self, path):
        path = library.norm(path)
        for key, _ in CATEGORIES:
            for it in self.lib(key)["items"]:
                if it["path"] == path:
                    return key, it
        return None, None

    def scan(self, key, prober=None, known=None):
        """Worker thread: read a category's folder (`known`: paths already listed, taken on the UI thread)."""
        known = library.known_paths(self.cats[key]) if known is None else known
        prober = prober or Prober(self.root)
        res = library.scan(self.mirror(key), known, prober, EXTS[key])
        prober.save()
        return res

    def apply(self, key, res):
        return library.apply_scan(self.cats[key], self.mirror(key), res)

    def item_for_path(self, path):
        """An item dict for a file in the Library (probed now when it is not listed)."""
        key, it = self.find_path(path)
        if it is not None:
            return it
        info = Prober(self.root)(library.norm(path))
        return {"id": "mu" + library._id(""), "name": os.path.basename(path), "path": library.norm(path),
                "folder": None, **info}


# -- text styles ------------------------------------------------------------------------------------
STYLE_FIELDS = ("font_path", "size", "color", "fill", "stroke_on", "stroke_color", "stroke", "stroke_align",
                "stroke_dash", "stroke_dash_len", "stroke_dash_gap", "stroke_dash_offset", "stroke_cap", "stroke_join", "stroke_feather", "borders", "letter_spacing", "line_spacing", "italic_deg", "italic_each", "bold", "align", "shadow_on", "shadow_color", "shadow_x",
                "shadow_y", "shadow_blur", "bg_on", "bg_color", "bg_pad", "bg_pad_l", "bg_pad_r", "bg_pad_t", "bg_pad_b", "bg_radius")


def style_from_clip(clip):
    """The look of a text clip as a dict that can be saved and applied again."""
    tx = clip["text"]
    return {"format": "kiasecut-textstyle", "text": {k: tx[k] for k in STYLE_FIELDS if k in tx},
            "transform": {k: v for k, v in (clip.get("transform") or {}).items()
                          if k in ("scale", "scale_y")}}


def save_style(folder, name, clip):
    name = workspace.safe_name(name, "文字樣式")
    dst = os.path.join(folder, library.unique_name(folder, name + ".json"))
    os.makedirs(folder, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(style_from_clip(clip), fh, ensure_ascii=False, indent=1)
    return dst


def load_style(path):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    if d.get("format") not in ("kiasecut-textstyle", "tesetoa-textstyle") or not isinstance(d.get("text"), dict):
        raise ValueError(tr("不是文字樣式檔"))
    project.legacy_text_padding(d["text"])
    return d


# -- vector shapes (向量圖形): a pen path or line clip's drawing, in shapes/ --------------------------
SHAPE_FORMAT = "kiasecut-shape"


def save_shape(folder, name, params):
    """A path clip's asset parameters (assets.path_params) as a file; its path."""
    import copy
    name = workspace.safe_name(name, "向量圖形")
    dst = os.path.join(folder, library.unique_name(folder, name + SHAPE_EXT))
    os.makedirs(folder, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump({"format": SHAPE_FORMAT, "asset": copy.deepcopy(params)}, fh, ensure_ascii=False, indent=1)
    return dst


def load_shape(path):
    """The asset parameters in a shape file."""
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    a = d.get("asset") if isinstance(d, dict) else None
    if not isinstance(d, dict) or d.get("format") != SHAPE_FORMAT or not isinstance(a, dict) or a.get("family") != "path" \
            or not a.get("paths"):
        raise ValueError(tr("不是向量圖形檔"))
    return a


# -- sound presets (聲音效果預設): whole chains ------------------------------------------------------
SOUND_EXT_PRESET = ".kcsfx"


def bring_sound_presets(root):
    """The sound presets were in a hidden folder (presets/.sound) before 2026-12-23: what is there is copied into the category of their
    own when the Library has none yet, and left where it was. False: that failed (a full disk; tried again next time).
    Whole or not at all: they are copied into a folder of a name nobody has (as library.py's copies are, .kc-*.part), which is renamed.
    Only that folder is removed when it comes to nothing; one left by a program that was cut off stays (unfinished.py
    finds it), and the next time makes its own."""
    new, old = category_dir(root, "soundpresets"), os.path.join(category_dir(root, "presets"), ".sound")
    if os.path.exists(new) or not os.path.isdir(old):
        return True
    try:
        part = _new_folder(library.norm(root))
    except OSError:
        return False
    with unfinished.noted(part, old, os.path.basename(new)):
        try:
            shutil.copytree(old, part, dirs_exist_ok=True)
            os.rename(part, new)
        except BaseException as exc:
            shutil.rmtree(part, ignore_errors=True)
            if not isinstance(exc, OSError):
                raise
            return os.path.isdir(new)                    # (somebody else made it meanwhile: theirs stays)
    return True


def _new_folder(root):
    """A folder in root under a name nobody else has, to be renamed. (Not tempfile.mkdtemp: it is for this user alone, and stays so.)"""
    while True:
        path = os.path.join(root, f".kc-{secrets.token_hex(4)}.part")
        try:
            os.mkdir(path)
            return path
        except FileExistsError:
            continue


def sound_preset_dir(root):
    """Where the sound presets are: still the hidden folder while they could not be brought over (a new folder made for a save would
    pass for one that was, without the old ones)."""
    if not bring_sound_presets(root):
        return os.path.join(category_dir(root, "presets"), ".sound")
    return category_dir(root, "soundpresets")


def sound_preset_path(root, name):
    safe = "".join("_" if ch in '\\/:*?"<>|' or ord(ch) < 32 else ch for ch in name).strip().lstrip(".")
    if not safe:
        raise ValueError(tr("預設要有名稱"))
    return os.path.join(sound_preset_dir(root), safe + SOUND_EXT_PRESET)


def sound_presets(root):
    """[(name, path)] of the saved chains, by name; one in a folder is called "folder/name"."""
    top, out = sound_preset_dir(root), []
    for folder, dirs, names in os.walk(top):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        rel = library.slash(os.path.relpath(folder, top))
        out += [(("" if rel == "." else rel + "/") + n[:-len(SOUND_EXT_PRESET)], os.path.join(folder, n))
                for n in names if n.endswith(SOUND_EXT_PRESET) and not n.startswith(".")]
    return sorted(out)


def save_sound_preset(root, name, chain):
    """Keep a chain under name (one of that name is replaced); entries: soundedit.preset_entries."""
    dst = sound_preset_path(root, name)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump({"format": "kiasecut-sound-preset", "effects": chain}, fh, ensure_ascii=False, indent=1)
    return dst


def load_sound_preset(path):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    if d.get("format") != "kiasecut-sound-preset" or not isinstance(d.get("effects"), list):
        raise ValueError(tr("不是聲音效果預設"))
    return d["effects"]


# -- compounds ---------------------------------------------------------------------------------------
def compound_deps(proj, kid):
    """kid and every compound it shows, inside it as deep as they go (each once, kid first)."""
    out, todo = [], [kid]
    while todo:
        k = todo.pop(0)
        if k in out:
            continue
        out.append(k)
        for c in project.walk_clips(proj["compounds"][k]["tracks"]):
            todo += [h["compound_id"] for h in project.compound_holders(c)
                     if h["compound_id"] in proj["compounds"]]          # (masks and effect sources too)
    return out


def own_compounds(proj, kid):
    """{id: stored copy} of compound kid and those it shows, counting on nothing else of the project (its VFX Nodes)."""
    stored = project.inline_vfx(json.loads(project.dumps(proj))["compounds"], proj)
    comps = {k: stored[k] for k in compound_deps(proj, kid)}
    for comp in comps.values():                          # (a fit one - what a timeline was - keeps the length it has now)
        if comp.pop("fit", None):
            comp["duration_us"] = project.end_us(comp["tracks"]) or comp.get("duration_us") or 0
    return comps


def scene_camera(proj, kid, clip=None):
    """The camera of a 3D 場景 that compound kid is: clip's (the clip it is saved from), else the first clip's that shows it with
    one on - a scene's camera is its clip's (c["camera"]), not its compound's. None: no camera."""
    import copy
    uses = [clip] if clip is not None else [c for _tl, _path, c in project.compound_uses(proj).get(kid, ())]
    cam = next((c["camera"] for c in uses if (c.get("camera") or {}).get("on")), None)
    return copy.deepcopy(cam) if cam else None


def save_compound(root, folder, name, proj, kid, clip=None):
    """Save compound kid of proj (with the compounds it shows) as a .kccomp file in folder of
    the Library's compounds. Files it uses that are not in the Library are copied into
    compounds/.media, so it works in any project and on another computer with the Library.
    A 3D 場景 keeps its camera (scene_camera; clip: the clip it is saved from): the clip it is put back with gets it."""
    import hashlib
    root = library.norm(root)
    comps = own_compounds(proj, kid)
    store = os.path.join(category_dir(root, "compounds"), COMPOUND_MEDIA)
    copied = {}

    def keep(path):
        p = library.norm(path)
        if library.within(p, root) or not os.path.isfile(p):
            return p                                     # (in the Library already, or missing)
        if p not in copied:
            st = os.stat(p)
            tag = hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:10]
            dst = os.path.join(store, tag, os.path.basename(p))
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                dst = library.copy_whole(p, dst)
            copied[p] = library.norm(dst)
        return copied[p]

    def portable(p):                                     # "@library/…" inside the Library
        p = library.norm(p)
        return project.LIB_TAG + p[len(root) + 1:] if library.within(p, root) else p
    pack = {"format": "kiasecut-compound", "version": project.VERSION, "root": kid, "name": name, "compounds": comps}
    camera = scene_camera(proj, kid, clip)
    if camera:
        pack["camera"] = camera
    project._map_paths(pack, lambda p: portable(keep(p)))
    name = workspace.safe_name(name, "複合片段")
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, library.unique_name(folder, name + COMPOUND_EXT))
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(pack, fh, ensure_ascii=False, indent=1)
    return dst


TRANSITIONS = "transitions"     # <Library>/transitions/: saved transitions (.kccomp, as compounds are), the 轉場 panel's 我的 Library


def transitions_dir(root):
    return category_dir(root, TRANSITIONS)


def transition_files(root):
    """The saved transitions in the Library (any folder under transitions/, hidden ones left out), by path."""
    top = transitions_dir(root)
    out = []
    for here, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        out += [library.norm(os.path.join(here, f)) for f in sorted(files) if f.endswith(COMPOUND_EXT) and not f.startswith(".")]
    return out


def save_transition(root, name, proj, kid):
    """Transition compound kid of proj into the Library's transitions/ (save_compound: what it uses goes with it). Returns
    the file."""
    if (proj.get("compounds") or {}).get(kid, {}).get("kind") != "transition":
        raise ValueError(tr("這不是轉場"))
    return save_compound(root, transitions_dir(root), name, proj, kid)


def load_compound(path):
    """A saved compound (save_compound) with its paths made absolute again; "source" says
    which file (and version of it) it came from."""
    with open(path, encoding="utf-8") as fh:
        pack = json.load(fh)
    if pack.get("format") != "kiasecut-compound" or pack.get("root") not in (pack.get("compounds") or {}):
        raise ValueError(tr("不是複合片段檔"))
    if pack.get("version", 7) < 8:                       # (saved before 8: its packs did not say)
        _keep_old_glare([t for comp in pack["compounds"].values() for t in comp.get("tracks") or []])
    project._map_paths(pack, lambda p: project.to_abs(p, os.path.dirname(path)))
    pack["turned"] = upright.plan(pack, old=pack.get("version", 7) < project.UPRIGHT_READER).apply()
    st = os.stat(path)
    pack["source"] = f"{library.norm(path)}|{st.st_size}|{round(st.st_mtime, 2)}"
    return pack


def _keep_old_glare(tracks):
    """project.keep_old_glare on every effect of the stored tracks and what they hold."""
    for t in tracks:
        for c in t.get("clips") or []:
            for e in c.get("effects") or []:
                project.keep_old_glare(e)
            for inner in (c, c.get("compound") or {}):
                _keep_old_glare(inner.get("tracks") or [])


# -- 效果預設 ---------------------------------------------------------------------------------------
def _effect_holder(effects):
    """effects in the shape project._map_paths walks (one clip's)."""
    return {"tracks": [{"id": "t", "kind": "video", "clips": [{"id": "x", "type": "image", "effects": effects}]}]}


def save_preset(folder, name, effects, root=None):
    """A chain of effects (as clips keep them: filter, params, mask, mix, sources) as a .kcfx file
    in folder; files inside the Library (root) are stored as @library/… so it moves with it. One that uses a VFX Node is kept
    as an effect of its own: another project's VFX Node of that id is another one."""
    effects = json.loads(json.dumps([{k: v for k, v in e.items() if k not in ("id", "vfx")} for e in effects]))
    if root:
        root = library.norm(root)
        project._map_paths(_effect_holder(effects), lambda p: project.LIB_TAG + library.norm(p)[len(root) + 1:]
                           if library.within(library.norm(p), root) else p)
    name = workspace.safe_name(name, "效果預設")
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, library.unique_name(folder, name + PRESET_EXT))
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump({"format": "kiasecut-preset", "version": project.VERSION, "effects": effects}, fh, ensure_ascii=False, indent=1)
    return dst


def _whole(e):
    """Whether node effect e has an 輸出. A VFX Node that is a group was saved without its 輸入 and 輸出 (until 2026-12-30: only the nodes
    inside it): they are put back when there is but one way, the one end that gives and the one input, if any, that is open, and nothing is
    wrong with the graph then. What takes outlines there and gives them is a 路徑效果's group: the effect is one."""
    from . import fx, nodegraph as ng, vfxtree
    graph = e.get("graph")
    if not graph or any(n["type"] == ng.OUTPUT for n in graph["nodes"].values()):
        return True
    nodes = {i: n for i, n in graph["nodes"].items() if not n.get("group") and n["type"] != ng.FRAME}
    if any(n["type"] == ng.GROUP and n.get("vfx") and not any(m.get("group") == i for m in graph["nodes"].values()) for i, n in nodes.items()):
        return False                                         # (a group inside it, whose nodes are nowhere)
    fed, giving = {(l["to"], l["socket"]) for l in graph["links"]}, {l["from"] for l in graph["links"]}
    ends = [(i, name) for i, n in nodes.items() if i not in giving for name, _label in ng.outputs(n)]
    open_ = [] if any(n["type"] == ng.INPUT for n in nodes.values()) else [
        (i, s) for i, n in nodes.items() for s, _label in ng.sockets(n)
        if not s.startswith(ng.PARAM) and (i, s) not in fed and ng.takes_picture(graph, i, s)]
    if len(ends) != 1 or len(open_) > 1:
        return False
    ends_of = ng.new_graph()["nodes"]
    xs = [n.get("x", 0.0) for n in nodes.values()]
    if open_:
        graph["nodes"]["input"] = dict(ends_of["input"], x=min(xs) - 240.0)
        ng.connect(graph, "input", *open_[0])
    graph["nodes"]["output"] = dict(ends_of["output"], x=max(xs) + 240.0)
    ng.connect(graph, ends[0][0], "output", "src", ends[0][1] or None)
    if ng.validate.problems(graph, e.get("sources")) and all(vfxtree.works_on_paths(n) for n in nodes.values()):
        e["filter"], graph["path"] = fx.PATHFX, True
    return not ng.validate.problems(graph, e.get("sources"))


def load_preset(path):
    """The effects of a .kcfx file, ready to go on a clip: every one complete (a filter's
    parameters it leaves out at their defaults) and its paths absolute."""
    from . import fx
    with open(path, encoding="utf-8") as fh:
        pack = json.load(fh)
    if pack.get("format") != "kiasecut-preset" or not isinstance(pack.get("effects"), list):
        raise ValueError(tr("不是效果預設檔"))
    effects = pack["effects"]
    project._map_paths(_effect_holder(effects), lambda p: project.to_abs(p, os.path.dirname(path)))
    if pack.get("version", 7) < project.UPRIGHT_READER:
        upright.plan({"compounds": {"x": _effect_holder(effects)}}, old=True).apply()
    out = []
    for e in effects:
        if not e.get("filter"):
            continue
        if pack.get("version", 7) < 8:                   # (before the defaults go in below)
            project.keep_old_glare(e)
        full = fx.new_effect(e["filter"], "")
        full["params"].update(e.get("params") or {})
        full.update({k: v for k, v in e.items() if k not in ("params", "id", "vfx")})     # (vfx: in files from before 2026-12-30)
        if not _whole(full):
            raise ValueError(tr("這個檔案存壞了，缺輸入和輸出節點，沒辦法補：請在原本的專案重新存一次"))
        out.append(full)
    if not out:
        raise ValueError(tr("這個預設沒有效果"))
    return out


# -- sorting files into categories ------------------------------------------------------------------
def category_for(path, prefer=None):
    """Which category a file belongs to by its extension (None: not for the Library). `prefer`
    wins when the file fits it, and is the only way a .json file counts (as a text style)."""
    ext = os.path.splitext(path)[1].lower()
    if prefer and ext in EXTS[prefer]:
        return prefer
    for key in ("videos", "images", "sounds", "filters", "compounds", "presets", "soundpresets"):
        if ext in EXTS[key]:
            return key
    return None


def expand(paths):
    """The files among dropped paths: folders are searched (hidden files left out)."""
    out = []
    for p in paths:
        if os.path.isdir(p):
            for d, dirs, files in os.walk(p):
                dirs[:] = sorted(x for x in dirs if not x.startswith("."))
                out += [os.path.join(d, f) for f in sorted(files) if not f.startswith(".")]
        elif os.path.isfile(p):
            out.append(p)
    return out
