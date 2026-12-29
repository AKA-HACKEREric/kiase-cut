"""Project model: plain JSON-able dicts, saved as *.kiasecut.json.

project  {format, version, width, height, fps, duration_us, active_timeline, tracks,
          compounds: {id: compound}, master_gain}
         Every container is a compound (複合片段, version 6): what were timelines are compounds with
         fit (their length follows their content, they have the project's canvas) - one of them,
         active_timeline, is edited as the root: "tracks" is its track list (the very list in
         compounds), so every edit works on it; the others open in tabs like any compound
         (a "timeline" is only the code's word for a fit one).  master_gain (optional, 1) scales the
         whole output  tracks[0] is the bottom layer; later tracks draw on top
         (as in Jianying).  font_map (optional): {"windows" | "linux" | "mac": {font file:
         installed font file}} - per operating system, the font that stands in for one
         the texts name but that system does not have (fonts.py); not part of undo.
track    {id, kind: video | audio, name, clips: [clip],      (video: any picture - texts too; "text" ones load as video)
          muted, solo, hidden, locked, gain, reference}     optional: muted / solo tracks
                     make no sound (solo silences the others), hidden ones draw nothing,
                     locked ones cannot have their clips picked (locked()), gain
                     multiplies the track's sound; a reference (參考) track shows and sounds
                     only while its level is edited, in the editor's preview - not in an
                     export, nor where its timeline or compound is used (level_tracks())
                     home: in a group, the id of the track its clips came from; made_for: the id of the group the track
                     was made for (edit.make_group, for edit.ungroup); stood: which one that group was on before, and what the tracks
                     in it did then (edit._off_its_track, for edit._on_its_track)
clip     {id, type: image | video | audio | text | compound, name,
          start_us, duration_us, source_start_us,
          media: {path, width, height, duration_us}         image / video / audio
          transform: {x, y, scale, rotation, opacity}       visual clips, Jianying units:
                     x, y in half-canvas units (y up), clockwise degrees; scale is the
                     X scale, optional scale_y the Y one (absent: same as X), optional
                     scale_link (default true): X and Y change together, keeping their ratio;
                     optional pivot_x, pivot_y (中心點, animated like the rest): the point it
                     turns and scales about, in its own frame (half-canvas units from its
                     centre, y up, unscaled: it moves, turns and scales with it). x / y still
                     place its centre while it is not turned or scaled (pivot_shift); optional anchor_x,
                     anchor_y (錨點, the same units and frame): the point of the clip that x / y
                     place - moving the anchor moves the clip the other way, not x / y; a text clip
                     with pivot_rel: true keeps these four in widths / heights of its box instead
                     (±0.5: its edges, however big the words make it; placed_tf)
          camera: {on, fov, x, y, z, tx, ty, tz}            groups and compound clips, optional (camera.py): the clips
                     inside are planes in space seen by the camera (their transform's z, rot_x, rot_y), drawn far to near
                     with perspective; the project (and a compound's open level) can have one too
          asset: {key, family, w, h, color, ...}            built-in assets (assets.py): an
                     image clip drawn from these parameters, at its own size (picture_size)
          (switches: mask enabled / hair_on / matte, transform flip_h / flip_v / path_rotate / path_loop / path_reverse,
                     backdrop on / hide, fx_through, camera, solid and shade ones, a light's shadow: true / false or, like the
                     numbers, {"keys": [...]} that hold until the next (edit.SWITCHES). An effect's is `disabled` without keyframes
                     and `on` with them (effect_on); a group's 遮罩 is the compound's `matte`, and over it the keyframes the
                     clip has of its own, `matte_keys` (group_matte))
          mask: {kind, invert, cx, cy, w, h, rotation, feather, enabled} or None;
                a mask with enabled: false keeps its settings but cuts nothing. kind
                "compound" (no keyframes) cuts with a compound's picture, stretched over the
                w x h frame: + compound_id (an entry of project.compounds; none chosen or
                gone: nothing is cut), matte "alpha" | "luma" (its opacity or its brightness
                lets the clip through); a live compound plays at clip time + t_off (編輯區域,
                optional, us; held at its first / last frame), a static one shows its still;
                no feather. kind "image" cuts the same way with a picture file: image (its
                path), img_w / img_h (its size, for its proportions); kind "video" with a
                video file playing: video (its path), vid_w / vid_h, vid_dur (us), t_off as a
                compound's (its time at the clip's start)
          text: {content, font_path, size, color, fill, stroke_on, stroke_color, stroke, stroke_align,
                 letter_spacing, line_spacing, italic_deg, styles, align, valign, box_w, box_h}
                                                                  text clips; fill defaults on,
                 stroke_on defaults off, stroke is the outline width in 1080-high canvas px;
                 stroke_align: inside | center | outside, defaults inside;
                 stroke_dash...: a dashed outline (dashes.py, textlayout.DECOR);
                 stroke_join (round | miter | bevel) and stroke_feather (px: the edge fades out) of that outline; borders: more
                 outlines under it, [{on, color, width, align, join, feather, dash..., below}] (textlayout.BORDER_DEFAULTS);
                 color, stroke_color: [r, g, b(, a)], a = 1 when not there;
                box_w / box_h: the 文字框 (textlayout.py; absent or 0: as big as the words)
          volume, fade_in_us, fade_out_us                   clips with sound
          sound_effects                                     optional: the clip's 聲音效果 (soundfx.py,
                     which also says what pan, routes and sound_effects a track
                     has, and the buses and master a compound keeps for its level)
          backdrop: {on, hide}                              visual clips with effects, optional:
                     套用至背景 - the effects work on what is under the clip, inside its
                     shape (its alpha, mask and opacity; a built-in asset's: where it is
                     and its mask, not its colours' alpha nor opacity), like CSS
                     backdrop-filter; hide
                     (隱藏本體) leaves the clip itself undrawn - always so but for built-in
                     assets (backdrop_of())
          speed                                             videos, sounds and (not static)
                     compound clips, optional (1): how fast the source plays - clip time t
                     shows source time source_start_us + t * speed (source_time())
          speed_curve: {points, reverse, window}            the same clips, optional: 曲線變速 (see
                     curve_table), "speed" then holds its extent; window (optional): the part of the curve the
                     clip plays, of one that was cut or trimmed (curve_window)
          frame_interp                                      videos, optional: 補格 between frames
                     ("nearest", "blend", "flow"; FRAME_INTERPS)
          media.keep_fields                                 videos, optional: 不去交錯 - an
                     interlaced file's pictures as they are stored
          freeze: {on, src_us}                              the same clips, optional: with on,
                     the source holds at source time src_us for the whole clip (凍結幀; a
                     frozen clip makes no sound)
          beat: {on, bpm, offset_us, div}                   sound clips, optional: BPM alignment
                     (節拍): with on, its beats, split into div (1, 2, 3, 4, 6) lines per
                     beat or thinned to one line every 2 / 4 beats (div 0.5 / 0.25: BPM
                     ÷2 / ÷4), are snap targets; offset_us is the first beat's time in the
                     source. Off keeps the numbers.
          compound_id                                       compound clips: which entry of
                     project.compounds they show; clip.source_start_us selects the window
          fx_through                                        compound clips, optional: 效果穿透 -
                     the 套用至背景 clips and filter clips inside also work on what is under
                     the clip, inside its frame (passes_through())
          params: {param id: value}                         clips of a component (元件), optional:
                     their own values of its parameters (absent: the component's), animated
                     like any parameter}
          tracks, matte: {on, show}                         group clips (type "group", 群組):
                     clips of their own on tracks of their own (tracks[0] the bottom one), in
                     the same canvas space as the level they are on, their times counted
                     from the group's start (like a compound's, but not shared and not a
                     canvas of its own: moving the group moves them, keeping their places).
                     The group is drawn as one layer through its own transform, effects and
                     mask; with matte on, its bottom track's clips (matte_tracks) cut the clips above them
                     (their alpha), and show draws them too (else only their shape counts);
                     anchor (中心點跟隨最下層物件): the clips above the bottom track's are placed
                     from the bottom object's centre (anchor_of), so it carries them along
compound {name, width, height, duration_us, tracks}   reusable content: any number of compound
         (optional fit: the length follows the content - what timelines were - and it can be the root)
         clips (anywhere, nested too) show the same one, so editing it changes all of them.
         Its children use compound time. optional: static - a static compound (靜態片段)
         is like a picture: it only ever shows its content's first frame (time 0); its clips
         can be any length and make no sound. (Older projects kept a still_us; loading
         re-times their content so that moment is the first frame.) One named _thumbnail
         is the project's thumbnail (thumbnail_compound). optional (with static): component,
         params - a component (元件, components.py): its layers' words, colours, pictures and
         visibility are parameters that each clip showing it sets for itself (in its params).
Numbers that animate are curve dicts, see curves.py.

view     {vzoom, timelines: {timeline id: {pos, path, scroll_s, px_per_s, scroll_y, heights}}}
         optional: where the editor was looking when the project was saved (playhead frame,
         open compound clips, timeline scroll and zoom, track heights by track id). It is
         not part of the edit: undo leaves it alone.

In memory every compound clip also has "compound": the very dict in project.compounds (so
code can walk into it). On disk, and in undo snapshots, only compound_id is kept: dumps()
leaves the links out and link() puts them back.
"""
import copy
import filecmp
import json
import math
import os
import re
import shutil

from kiasecut import curves
from kiasecut.i18n import tr

FORMAT = "kiasecut"
OLD_FORMATS = ("tesetoa",)        # the program's earlier name: those projects still open
VERSION = 24                     # 2: shared compounds; 3: several timelines; 4: project folder; 5: Glare 光源位置 y up; 6: timelines are compounds; 7: sound effects and buses; 8: Glare 光散到透明區域; 9: 自動寬度文字的框貼緊文字; 10: 群組是 VFX Node（節點樹資料塊，群組節點只存 ID）; 11: 靜態片段的 LFO 只在讀取時間打開時擺動; 12: 轉場 (transitions.py); 13: 連結到 KiaseDesign 設計檔的複合片段 (importers/kdesign.py); 14: 靜態片段圖層的表達式讀的時間 (expr_clock); 15: LFO 的節拍單位、平滑、交給全局參數; 16: 開關的關鍵幀（遮罩啟用、效果開關、翻轉、群組遮罩…）; 17: 切過的曲線變速 (speed_curve 的 window); 18: 滾動的捲動範圍、文字變數的時間來源 (source); 19: 路徑的線條端點 (stroke_line_cap); 20: 文字節點 (textnodes.py); 21: KiaseCut 的自動排版 (layoutrun.py); 22: 直拍的影片和照片是正的 (upright.py); 23: 標成隔行的影片不去交錯 (keep_fields); 24: 路徑效果的 VFX Node，路徑效果裡做的群組記著自己是哪一種 (vfx_nodes 的 path)
# The rule for the two numbers every saved project carries ("version", "min_reader"):
#   adding optional data (a new key an older program can leave alone) bumps only VERSION;
#   changing the meaning of existing data (an older program would misread it) also bumps MIN_READER to the new VERSION.
# A file whose min_reader is past this program's VERSION is refused (TooNew); one only newer in version opens, and what
# this program does not know of it is kept and written back (its version and min_reader too). Files without min_reader
# (before this rule) count as min_reader = version.
MIN_READER = 11                  # 11: 靜態片段的 LFO 的意思改了 (an older program would swing them)
TRANSITION_READER = 12           # ... but a project that uses a transition needs 12: an older program would show a plain cut and,
                                 # saving, keep transitions its edits had parted from their clips (stamp_version)
WINDOW_READER = 17               # ... and one with a cut or trimmed 曲線變速 needs 17: an older program would play the whole curve in it
TEXT_NODES_READER = 20           # ... and one with 文字節點 on needs 20: an older program would show the words before the nodes
LAYOUT_READER = 21               # ... and one with 自動排版 made here needs 21: an older program would show the layers where they were last put
UPRIGHT_READER = 22              # ... and one with a photo or video that is stored turned, shown upright, needs 22: an older program would
                                 # draw it on its side or squeezed
APP_NAME = "KiaseCut"


class TooNew(ValueError):
    """A project file needs a newer KiaseCut than this one (its min_reader is past VERSION).
    rule: another program's Rule (KiaseDesign's .kdesign) - the message then names that program and its numbers."""

    def __init__(self, path, version, min_reader, written_by=None, rule=None):
        self.path, self.version, self.min_reader, self.written_by = path, version, min_reader, written_by
        who = tr("（由 {who} 儲存）").format(who=written_by) if written_by else ""
        if rule is not None:
            super().__init__(tr("這個檔案需要較新版本的 {app} 才能開啟{who}：檔案格式 {v}，最低需要 {need}，這個 {app} 只到 {mine}。")
                             .format(app=rule.app, who=who, v=version, need=min_reader, mine=rule.version))
            return
        super().__init__(tr("這個專案需要較新版本的 KiaseCut 才能開啟{who}：檔案格式 {v}，最低需要 {need}，這個 KiaseCut 只到 {mine}。")
                         .format(who=who, v=version, need=min_reader, mine=VERSION))


class Rule:
    """The version rule above for another file format of the family (KiaseDesign's .kdesign): its own VERSION and
    MIN_READER, the program's name (TooNew's message) and what its files say wrote them. versions(), check_readable(),
    newer() and stamp_version() take one as `rule`; without it they are KiaseCut's project rule."""

    def __init__(self, version, min_reader, app, written_by):
        self.version, self.min_reader, self.app, self.written_by = version, min_reader, app, written_by


def written_by():
    """What saved projects say wrote them: the program and its version."""
    from . import __version__
    return f"{APP_NAME} {__version__}"


def _number(v, default):
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):       # (1e999 in a hand-edited file: infinity)
        return default


def versions(p, rule=None):
    """(version, min_reader) of a project as stored (no version: this program's; no min_reader: the version)."""
    version = _number(p.get("version"), VERSION if rule is None else rule.version)
    return version, _number(p.get("min_reader"), version)


def check_readable(p, path=None, rule=None):
    """Raise TooNew when this program cannot safely read project p."""
    version, min_reader = versions(p, rule)
    if min_reader > (VERSION if rule is None else rule.version):
        who = p.get("written_by")
        raise TooNew(path, version, min_reader, who if isinstance(who, str) and who else None, rule)


def newer(p, rule=None):
    """Whether p was saved by a newer KiaseCut (readable here, but parts of it this one does not know are kept, not shown)."""
    return versions(p, rule)[0] > (VERSION if rule is None else rule.version)


DEFAULT_FONT = next((f for f in (r"C:\Windows\Fonts\msjh.ttc",
                                 "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
                                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                                 "/system/fonts/NotoSansCJK-Regular.ttc")                 # (Android)
                     if os.path.exists(f)), None)


def new(width=1920, height=1080, fps=60.0):
    global turned
    turned = None                              # (it is of the one last loaded)
    p = {"format": FORMAT, "version": VERSION, "min_reader": MIN_READER, "width": width, "height": height,
         "fps": fps, "duration_us": 0, "compounds": {},
         "active_timeline": "tl1"}
    p["compounds"]["tl1"] = {"name": tr("時間線 {n}").format(n=1), "tracks": [], "width": width, "height": height, "duration_us": 0, "fit": True}
    return link(p)


shown_name = ""                   # the name of the project file last loaded or saved, as a 名稱 node gives it (its file's name without ".kiasecut.json")


def _note_name(path):
    global shown_name
    name = os.path.basename(str(path))
    for end in (".json", ".kiasecut"):
        if name.lower().endswith(end):
            name = name[:-len(end)]
    shown_name = name


def load(path, keep_original=True, put_upright=True, stands_for=None):
    """Read a project file. TooNew when it needs a newer KiaseCut (nothing is opened or written); an older one is
    brought up to this version - its file first copied to Backup/ (keep_original, original_copy). put_upright False: photos and videos
    whose turn was not looked at when they were put in all keep the look they had (upright.plan). stands_for: the project file that
    path is an autosave of: that one will be written over, so it is the one that is copied."""
    from . import clipstore
    with clipstore.no_gc():                               # (millions of objects made at once: see no_gc)
        return _load(path, keep_original, put_upright, stands_for)


def _keep(path, was, stands_for):
    """original_copy() of path, or of the project file it stands for when an older program wrote that (else there is nothing to keep)."""
    if stands_for is None:
        return original_copy(path, was)
    was = stored_version(stands_for, was)
    return original_copy(stands_for, was) if was < VERSION else stands_for


def stored_version(path, default=VERSION):
    """The version the project file at path says it is (default: it cannot be read)."""
    try:
        with open(path, encoding="utf-8") as fh:
            return versions(json.load(fh))[0]
    except (OSError, ValueError, AttributeError):          # (damaged: kept as it is all the same)
        return default


def _load(path, keep_original, put_upright=True, stands_for=None):
    with open(path, encoding="utf-8") as fh:
        p = json.load(fh)
    if not isinstance(p, dict) or (p.get("format") != FORMAT and p.get("format") not in OLD_FORMATS):
        raise ValueError(f"{path} is not a KiaseCut project")
    check_readable(p, path)
    damage = _damage(p)
    if damage:
        raise ValueError(f"{path}: {damage} (the file is damaged)")
    _note_name(path)
    p["version"], p["min_reader"] = versions(p)            # (as numbers: "abc", None, "99", [] were compared with ints)
    was, kept = p["version"], None
    if keep_original and was < VERSION:
        kept = _keep(path, was, stands_for)
    p["format"] = FORMAT
    global repaired
    repaired = repair_canvas(p)
    root = os.path.dirname(os.path.abspath(path))
    try:
        _map_paths(p, lambda s: to_abs(s, root))          # media paths are stored relative to the project folder
        p = normalize(p)
        from . import transitions
        transitions.settle(p)                             # (轉場: track["transitions"] is worked out, never trusted)
        from . import upright
        todo = upright.plan(p, old=was < UPRIGHT_READER, keep_all=not put_upright)
    except (TypeError, AttributeError, KeyError, IndexError) as exc:   # (a structure _damage does not look into)
        raise ValueError(f"{path}: the file is damaged ({type(exc).__name__}: {exc})") from exc
    loop = shows_itself(p)
    if loop is not None:                                   # (drawing it never ended: the program crashed)
        raise ValueError(f"{path}: compound {loop} shows itself (the file is damaged)")
    if todo and keep_original:
        kept = kept or _keep(path, was, stands_for)
    global turned
    turned = Turned(p, *((todo.leave(), True) if todo and keep_original and not kept else (todo.apply(), False)))
    return p


class Turned:
    """What became of the photos and videos of the project last loaded that were put in before their turn was looked at
    (upright.py). up, kept: the ids of the clips put upright and of those left as they were; no_copy: none was, as the file as it was
    could not be kept in Backup/ first."""

    def __init__(self, p, plan, no_copy):
        self.of, self.up, self.kept, self.no_copy = id(p), plan.up, plan.kept, no_copy      # (not p: nobody may ever ask)


turned = None


def _damage(p):
    """What is wrong with the shape of a loaded file's timelines (compounds, tracks, clips not of the kinds they must be), or
    "" - looked at before anything walks them, so that a damaged file is said to be damaged, not a bare TypeError."""
    comps = p.get("compounds")
    if comps is not None and not isinstance(comps, dict):
        return "compounds is not a table"
    holders = [("compound " + str(k), c) for k, c in (comps or {}).items()]
    holders += [("timeline " + str(i), t) for i, t in enumerate(p.get("timelines") or [])] if isinstance(p.get("timelines"), list) \
        else []
    if "tracks" in p:
        holders.append(("project", p))

    def tracks_of(where, holder, depth=0):
        if not isinstance(holder, dict):
            return f"{where} is not a table"
        tracks = holder.get("tracks", [])
        if not isinstance(tracks, list):
            return f"the tracks of {where} are not a list"
        for t in tracks:
            if not isinstance(t, dict) or not isinstance(t.get("clips", []), list):
                return f"a track of {where} is not a track"
            for c in t.get("clips", []):
                if not isinstance(c, dict):
                    return f"a clip of {where} is not a clip"
                if "tracks" in c and depth < 64:                 # (an old group: its clips inside it)
                    bad = tracks_of(f"group {c.get('id')}", c, depth + 1)
                    if bad:
                        return bad
                if isinstance(c.get("compound"), dict) and depth < 64:   # (version 1: a compound's content inside its clip)
                    bad = tracks_of(f"compound clip {c.get('id')}", c["compound"], depth + 1)
                    if bad:
                        return bad
        return ""
    for where, holder in holders:
        bad = tracks_of(where, holder)
        if bad:
            return bad
    return ""


repaired = []                     # [(field, what the file said, what it is now)] of the project last loaded: repair_canvas


def _size(v):
    """A canvas side of a file as a whole number of pixels, or None when it is none (0, negative, NaN, infinity, not a number)."""
    try:
        v = float(v) if not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None
    return int(round(v)) if v is not None and math.isfinite(v) and v >= 1 else None


def _rate(v):
    try:
        v = float(v) if not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None
    return v if v is not None and math.isfinite(v) and v > 0 else None


def repair_canvas(p):
    """The canvas size and frame rate of a loaded file put right where they cannot be used (a hand-edited or damaged file:
    0, negative, NaN, infinity, not a number - every frame would fail): fps 30; the size 1920 x 1080, or the bad side 16:9 of
    the good one; a compound's own canvas, the project's. Returns [(field, what the file said, what it is now)] (missing
    ones are filled in without a word)."""
    out = []
    w, h = _size(p.get("width")), _size(p.get("height"))
    if w is None and h is None:
        w, h = 1920, 1080
    elif w is None:
        w = max(2, int(round(h * 16 / 9 / 2)) * 2)
    elif h is None:
        h = max(2, int(round(w * 9 / 16 / 2)) * 2)
    for key, now, good in (("width", w, _size), ("height", h, _size), ("fps", 30.0, _rate)):
        if key not in p:
            p[key] = now
        elif good(p[key]) is None:
            out.append((key, p[key], now))
            p[key] = now
        elif isinstance(p[key], str):                      # ("1920" typed with quotes: the number - every frame failed on it)
            p[key] = good(p[key])
    for kid, comp in (p.get("compounds") or {}).items():
        if not isinstance(comp, dict) or comp.get("fit"):
            continue                                       # (a timeline has the project's canvas: link gives it)
        for key, now in (("width", w), ("height", h)):
            if key in comp and _size(comp[key]) is None:
                out.append((f"{kid}.{key}", comp[key], now))
                comp[key] = now
            elif isinstance(comp.get(key), str):
                comp[key] = _size(comp[key])
    return out


def shows_itself(p):
    """A compound of p that shows itself at some depth (only a damaged file has one: the editor refuses it), or None."""
    comps = p.get("compounds") or {}
    refs = {k: {ref_of(c) for t in all_tracks(comp.get("tracks") or [], inline=False) for c in t["clips"] if ref_of(c) in comps}
            for k, comp in comps.items()}
    done, path = set(), set()

    def visit(k):
        path.add(k)
        for r in refs[k]:
            if r in path or (r not in done and visit(r) is not None):
                return r if r in path else k
        path.discard(k)
        done.add(k)
        return None
    for k in comps:
        if k not in done and visit(k) is not None:
            return k
    return None


def original_copy(path, version):
    """Before an older project file is brought up to this version: a copy of it as it was, in the project folder's
    Backup/ as "<name>.v<version>.kiasecut.json"; when that is there already and is another state of the file (an older program went on
    with it meanwhile), as "<name>.v<version> <date and time>.kiasecut.json". The backups' limit leaves them alone. The path of the copy
    that is as the file is now, or None: it could not be written (the project still opens)."""
    from . import workspace
    folder = workspace.sub(workspace.root_of(path), workspace.BACKUP)
    stem = f"{workspace.project_name(path)}.v{version}"
    own = re.compile(re.escape(stem) + r"( \d{4}-\d\d-\d\d \d\d-\d\d-\d\d)?" + re.escape(workspace.EXT))
    try:
        os.makedirs(folder, exist_ok=True)
        there = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if own.fullmatch(f)]
        same = next((f for f in there if filecmp.cmp(path, f, shallow=False)), None)
        if same is not None:
            return same
        dest = os.path.join(folder, stem + (workspace.now().strftime(" %Y-%m-%d %H-%M-%S") if there else "") + workspace.EXT)
        shutil.copy2(path, dest + ".tmp")
        os.replace(dest + ".tmp", dest)                      # (never half a copy under its name)
    except OSError:
        return None
    return dest


def _any_clip(p, test):
    """Whether test(clip) holds for any clip of project p (in memory or as stored)."""
    def inside(tracks):
        return any(test(c) or ("tracks" in c and "compound_id" not in c and inside(c["tracks"])) for t in tracks for c in t.get("clips") or ())
    return any(inside(comp.get("tracks") or ()) for comp in (p.get("compounds") or {}).values())


def _cut_curves(p):
    """Whether any clip of project p plays only a part of its 曲線變速 (curve_window)."""
    return _any_clip(p, lambda c: "window" in (c.get("speed_curve") or ()))


def _text_nodes(p):
    """Whether any text of project p is drawn through its nodes (textnodes.py)."""
    return _any_clip(p, lambda c: bool(((c.get("text") or {}).get("nodes") or {}).get("on")))


def stamp_version(data, who=True, rule=None):
    """The version numbers and program a stored project (dumps' form) is written with: this program's, unless it came
    from a newer one - then its own (never downgraded: what this one does not know is still in it)."""
    mine, need = (VERSION, MIN_READER) if rule is None else (rule.version, rule.min_reader)
    version, min_reader = versions(data, rule)
    if version > mine:
        data["version"], data["min_reader"] = version, max(min_reader, need)
    else:
        data["version"], data["min_reader"] = mine, need
    if rule is None:                            # (KiaseCut's own projects: another format's rule has its own numbers)
        from . import layoutrun, transitions, upright
        if transitions.used(data):
            data["min_reader"] = max(data["min_reader"], TRANSITION_READER)
        if _cut_curves(data):
            data["min_reader"] = max(data["min_reader"], WINDOW_READER)
        if _text_nodes(data):
            data["min_reader"] = max(data["min_reader"], TEXT_NODES_READER)
        if layoutrun.used(data):
            data["min_reader"] = max(data["min_reader"], LAYOUT_READER)
        if upright.used(data):
            data["min_reader"] = max(data["min_reader"], UPRIGHT_READER)
    if who:
        data["written_by"] = written_by() if rule is None else rule.written_by
    return data


def save(p, path):
    """Write the project. Media inside the project folder (the file's own folder) are stored
    with paths relative to it, so the whole folder can be moved or copied."""
    root = os.path.dirname(os.path.abspath(path))
    _note_name(path)
    data = stamp_version(json.loads(dumps(p)))            # a private copy to rewrite
    for comp in (data.get("compounds") or {}).values():
        comp.pop("given_back", None)                      # (edit._noted: only for what is on the clipboard now)
    _map_paths(data, lambda s: to_rel(s, root))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)          # never leave a half-written project behind


# -- media paths ------------------------------------------------------------------------------------
def _slash(s):
    return s.replace("\\", "/")


def is_abs(s):
    s = _slash(s)
    return s.startswith("/") or (len(s) > 2 and s[1] == ":" and s[0].isalpha() and s[2] == "/")


def _fold(s):
    return s.lower() if os.name == "nt" else s


LIBRARY_ROOT = None            # the user's Library folder (set by the program from its settings)
LIB_TAG = "@library/"


def to_rel(path, root):
    """path relative to root when it is inside it; "@library/…" when it is in the user's
    Library; else unchanged."""
    p, r = _slash(path), _slash(root).rstrip("/")
    if is_abs(p) and _fold(p).startswith(_fold(r) + "/"):
        return p[len(r) + 1:]
    if LIBRARY_ROOT and is_abs(p):
        lr = _slash(LIBRARY_ROOT).rstrip("/")
        if _fold(p).startswith(_fold(lr) + "/"):
            return LIB_TAG + p[len(lr) + 1:]
    return path


def to_abs(path, root):
    if not path:
        return path
    if path.startswith(LIB_TAG):
        return _slash(LIBRARY_ROOT).rstrip("/") + "/" + path[len(LIB_TAG):] if LIBRARY_ROOT else path
    return _slash(path) if is_abs(path) else _slash(root).rstrip("/") + "/" + _slash(path)


def _map_sources(sources, fn):
    for src in (sources or {}).values():
        for k in ("image", "video"):
            if src.get(k):
                src[k] = fn(src[k])


SOUND_FILE_KEYS = ("ir_file",)                          # what a sound effect (or a graph's effect node) keeps a file under


def map_chain_paths(chain, fn):
    """Replace the files a chain of sound effects holds (a 捲積混響's impulse response) with fn(path)."""
    for e in chain or ():
        for h in [e, *((e.get("graph") or {}).get("nodes") or {}).values()]:
            for k in SOUND_FILE_KEYS:
                if isinstance(h.get(k), str) and h[k]:
                    h[k] = fn(h[k])


def map_mix_paths(comp, fn):
    """The same for the chains of a compound (a timeline) that are no clip's: its tracks', buses' and master's."""
    for t in all_tracks(comp.get("tracks") or [], inline=False):
        map_chain_paths(t.get("sound_effects"), fn)
    for b in comp.get("buses") or ():
        map_chain_paths(b.get("sound_effects"), fn)
    map_chain_paths((comp.get("master") or {}).get("sound_effects"), fn)


def map_clip_paths(c, comps, fn):
    """Replace every file path clip c holds with fn(path, role): role "media", "solid", "mask",
    "filter", "source" (an effect colour's picture or video), "param" (a component's picture) or "sound" (a sound
    effect's file: a convolver's impulse response).
    comps: the project's compounds, which say which of the clip's parameters are pictures."""
    m = c.get("media")
    if m and m.get("path"):
        m["path"] = fn(m["path"], "media")
    held = c.get("solid")
    for k in ("model", "surface"):                       # an imported model's file, a picture on a solid
        if isinstance(held, dict) and held.get(k):
            held[k] = fn(held[k], "solid")
    mk = c.get("mask")
    for k in ("image", "video"):                         # an image / video mask's file
        if isinstance(mk, dict) and mk.get(k):
            mk[k] = fn(mk[k], "mask")
    for e in c.get("effects") or []:                     # filter files (the built-in ones are not paths)
        if e.get("filter") and not e["filter"].startswith("builtin:") and e["filter"] not in (GRAPH_FILTER, PATH_FILTER):
            e["filter"] = fn(e["filter"], "filter")
        _map_sources(e.get("sources"), lambda s: fn(s, "source"))       # its colours' pictures and videos
    own = c.get("params") or {}                          # a component clip's own pictures
    for p in (comps.get(c.get("compound_id")) or {}).get("params") or []:
        v = own.get(p["id"])
        if p["kind"] != "image" or not v:
            continue
        if isinstance(v, dict):
            for k in v.get("keys") or []:
                if k[1]:
                    k[1] = fn(k[1], "param")
        else:
            own[p["id"]] = fn(v, "param")
    map_chain_paths(c.get("sound_effects"), lambda s: fn(s, "sound"))


def _map_paths(data, fn):
    """Apply fn to every media path of a stored project: library items and clips (timelines
    and compounds)."""
    for it in data.get("library", {}).get("items", []):
        if it.get("path"):
            it["path"] = fn(it["path"])
    for m in (data.get("vfx_nodes") or {}).values():          # a shared VFX Node's pictures and videos (its effects keep none of their own)
        _map_sources(m.get("sources"), fn)
    comps = data.get("compounds", {})
    holders = [tl["tracks"] for tl in data.get("timelines", [])]
    holders += [c["tracks"] for c in comps.values()]
    holders.append(data.get("tracks", []) if "timelines" not in data else [])
    for tracks in holders:
        for t in all_tracks(tracks):
            for c in t["clips"]:
                map_clip_paths(c, comps, lambda s, _role: fn(s))
    for comp in [*comps.values(), *data.get("timelines", [])]:      # (the sound effects that are no clip's)
        map_mix_paths(comp, fn)


def end_us(tracks):
    return max((c["start_us"] + c["duration_us"] for t in tracks for c in t["clips"]), default=0)


def refresh_duration(p):
    p["duration_us"] = end_us(p["tracks"])
    for comp in (p.get("compounds") or {}).values():     # (a fit one's length follows what is in it)
        if comp.get("fit"):
            comp["duration_us"] = end_us(comp["tracks"])


def is_group(c):
    """A group (群組) clip: since version 6 a compound clip shown on the same canvas as its level - its content is a compound
    (compound_id, canvas "parent") that c["tracks"] and c["matte"] point at in memory (link_clip)."""
    return c.get("type") == "group"


GROUP_MATTE_DEFAULT = {"on": False, "show": False, "invert": False, "body": True}


BOOLEAN_NOT = ("solid", "gradient", "empty", "grid", "particles")     # the built-in assets that have no outline (assets.outline_d)


def boolean_operand(c):
    """Whether clip c can be combined by 路徑運算: a shape, a text, or a group that is a boolean itself."""
    fam = (c.get("asset") or {}).get("family")
    return bool(fam and fam not in BOOLEAN_NOT) or c.get("type") == "text" or \
        (is_group(c) and bool((c.get("matte") or {}).get("boolean")))


def linked_keys(c):
    """The keys of clip c that only point at its compound in memory (left out when it is stored or copied)."""
    if "compound_id" not in c:
        return ()
    return ("compound", "tracks", "matte") if is_group(c) else ("compound", "variant_comps")


def unlinked(c):
    """Clip c without what only points at its compound (to store or copy it; link_clip puts it back)."""
    keys = linked_keys(c)
    return {k: v for k, v in c.items() if k not in keys} if keys else c


def link_clip(comps, c):
    """Point compound clip c at its entry of comps: c["compound"]; a group's c["tracks"] (its compound's tracks: every edit of
    them edits the compound) and c["matte"] (the compound's, made when it has none)."""
    comp = comps[c["compound_id"]]
    c["compound"] = comp
    sid = (comp.get("variant") or {}).get("set")
    if sid and not is_group(c):                         # (a variant of a set - KiaseDesign's 變體: its siblings, to be picked)
        c["variant_comps"] = {k: v for k, v in comps.items() if (v.get("variant") or {}).get("set") == sid}
    else:
        c.pop("variant_comps", None)
    if is_group(c):
        if c.get("source_start_us", 0) + c.get("duration_us", 0) > (comp.get("duration_us") or 0) + 1 and \
                c.get("source_start_us", 0) > 0:          # (past its content: a leftover of before version 6 - from its start)
            c["source_start_us"] = 0
        c["tracks"] = comp["tracks"]
        c["matte"] = comp.setdefault("matte", dict(GROUP_MATTE_DEFAULT))


def group_anchor(g):
    """中心點跟隨最下層物件 of group g (kept by its compound). Not of one laid out (自動排版, layoutrun.py): that says where each is."""
    comp = g.get("compound") or g
    return bool(comp.get("anchor")) and (comp.get("auto_layout") or {}).get("basis") != "own"


def adopt_groups(p, tracks):
    """Groups of tracks that still hold their clips themselves (saved before version 6, or pasted from one) get a compound of
    their own for them - canvas "parent", the group's matte and anchor - innermost first. Returns how many."""
    comps = p.setdefault("compounds", {})
    n = 0
    for t in tracks:
        for c in t["clips"]:
            if is_group(c) and "compound_id" not in c and "tracks" in c:
                n += adopt_groups(p, c["tracks"])
                kid = new_compound_id(p)
                inner = c.pop("tracks")
                comps[kid] = {"name": c.get("name") or "群組", "tracks": inner, "canvas": "parent",
                              "duration_us": max(int(c.get("duration_us") or 0), end_us(inner)),
                              "matte": c.pop("matte", None) or dict(GROUP_MATTE_DEFAULT), "anchor": bool(c.pop("anchor", False))}
                c["compound_id"] = kid
                c["source_start_us"] = 0                 # (a group's content started where it did: its old source_start_us,
                n += 1                                   # left over from trims, never counted)
    return n


def matte_tracks(tracks):
    """A group's picture tracks that have clips, the bottom one first: with its matte on, the
    first is the mask object's (a track left empty under it, as grouping the mask object's
    clips leaves one, does not count)."""
    return [t for t in tracks if t["kind"] != "audio" and t["clips"]]


def anchor_of(g, t_us):
    """中心點跟隨最下層物件: (bottom track, x, y) of group g at group time t_us - its bottom
    object's centre (the bottom track's clip then, else the nearest one), which the clips on
    the tracks above it count their x / y from - or None (off, or nothing above it)."""
    if not group_anchor(g):
        return None
    tracks = matte_tracks(g["tracks"])
    if len(tracks) < 2:
        return None
    c = min(tracks[0]["clips"], key=lambda k: max(k["start_us"] - t_us, t_us - (k["start_us"] + k["duration_us"]), 0))
    tf = c.get("transform") or {}
    t = stepped(c, min(max(t_us - c["start_us"], 0), c["duration_us"]))
    return tracks[0], curves.value(tf.get("x", 0.0), t), curves.value(tf.get("y", 0.0), t)


def anchored(g, track, t_us):
    """(x, y) a clip on group g's track `track` is moved by at group time t_us (anchor_of:
    on a track above the bottom object's), else (0, 0)."""
    a = anchor_of(g, t_us)
    if a is None or not any(t is a[0] for t in g["tracks"]) or not any(t is track for t in g["tracks"]):
        return 0.0, 0.0
    ids = [id(t) for t in g["tracks"]]
    return (a[1], a[2]) if ids.index(id(track)) > ids.index(id(a[0])) else (0.0, 0.0)


PIVOT_KEYS = ("pivot_x", "pivot_y", "anchor_x", "anchor_y")


def pivot_size(c, t, W, H):
    """(ux, uy): what one width / height of text clip c's box (textlayout.box_size, at scale 1, clip time t) is in
    half-canvas units on a W x H canvas."""
    from . import textlayout, textvars
    spec = textvars.clip_spec(c, t, textlayout.ANIM_FIELDS + tuple(textlayout.DECOR))
    bw, bh = textlayout.box_size(spec, H)
    return max(bw, 1e-6) / (W / 2), max(bh, 1e-6) / (H / 2)


def placed_tf(c, t, W, H):
    """Clip c's transform as pivot_shift reads it, at clip time t: 中心點 and 錨點 in half-canvas units. A text clip with
    pivot_rel keeps them in widths / heights of its box (±0.5: its edges, however big the words make it), worked out
    here into plain numbers for time t; any other transform is returned as it is."""
    tf = c.get("transform") or {}
    if not tf.get("pivot_rel") or c.get("type") != "text":
        return tf
    values = [curves.value(tf.get(k, 0.0), t) for k in PIVOT_KEYS]
    if not any(values):
        return tf
    ux, uy = pivot_size(c, t, W, H)
    out = dict(tf, pivot_rel=False)
    out.update((k, v * (ux if k.endswith("x") else uy)) for k, v in zip(PIVOT_KEYS, values))
    return out


def _tighten_pivot(c):
    """Before version 9 a text without a 文字框 had the margin of its drawn picture in its box: its 中心點 / 錨點, kept in
    widths / heights of the box (pivot_rel), are worked into those of the tighter box, so it looks the same (keys: by the
    sizes at their own times; one with an expression is left)."""
    tf = c.get("transform") or {}
    if c.get("type") != "text" or not tf.get("pivot_rel"):
        return
    from . import textlayout, textvars

    def ratio(t, axis):
        spec = textvars.clip_spec(c, t, textlayout.ANIM_FIELDS + tuple(textlayout.DECOR))
        box, drawn = textlayout.box_size(spec), textlayout.picture_size(spec)
        return drawn[axis] / max(box[axis], 1e-6)

    for k in PIVOT_KEYS:
        v = tf.get(k)
        if not v or f"transform.{k}" in (c.get("expr") or {}) or not _plain_numbers(v):
            continue
        axis = 0 if k.endswith("x") else 1
        if curves.is_animated(v):
            keys = []
            for key in v["keys"]:
                u = ratio(key[0], axis)
                keys.append([key[0], key[1] * u] + [h * u if i in (1, 3) else h for i, h in enumerate(key[2:])])
            tf[k] = dict(v, keys=keys)
        else:
            tf[k] = v * ratio(0, axis)


def _plain_numbers(p):
    """Whether parameter p is a number, or keys of numbers."""
    values = [k[1] for k in p["keys"]] if curves.is_animated(p) else [p]
    return all(isinstance(v, (int, float)) for v in values)


def own_pivot(c, key, value, t, W, H):
    """A value set from the interface for 中心點 / 錨點 (key) of clip c -> the number to store. For a text clip the
    interface gives it in widths / heights of the box: a clip still in half-canvas units (from before pivot_rel) is
    changed over first, in place, looking the same (at each key, its own size then; else at clip time t). One with an
    expression (clip["expr"]) among the four stays as it is, and the value is turned into half-canvas units. Anything else: value."""
    tf = c.get("transform")
    if c.get("type") != "text" or key not in PIVOT_KEYS or tf is None or tf.get("pivot_rel"):
        return value
    if any(f"transform.{k}" in (c.get("expr") or {}) or not _plain_numbers(tf.get(k, 0.0)) for k in PIVOT_KEYS):
        unit = pivot_size(c, t, W, H)[0 if key.endswith("x") else 1]
        return value * unit if isinstance(value, (int, float)) else value
    for k in PIVOT_KEYS:
        if k not in tf:
            continue
        axis = 0 if k.endswith("x") else 1
        if curves.is_animated(tf[k]):
            keys = []
            for key_ in tf[k]["keys"]:
                u = pivot_size(c, key_[0], W, H)[axis]
                keys.append([key_[0], key_[1] / u] + [h / u if i in (1, 3) else h for i, h in enumerate(key_[2:])])
            tf[k] = dict(tf[k], keys=keys)
        else:
            tf[k] = tf[k] / pivot_size(c, t, W, H)[axis]
    tf["pivot_rel"] = True
    return value


def pivot_shift(tf, t, W, H, scale=None, scale_y=None, rotation=None):
    """錨點 and 中心點: (dx, dy) canvas px (y down) that placing the anchor (not the centre) at
    x / y, and turning and scaling about the pivot instead of
    the centre moves a W x H canvas clip's centre by, at clip time t (scale, scale_y, rotation:
    other values than tf's, for a drag); (0, 0) without either. The renderers draw a clip at
    centre_px, which adds this to where x / y put it."""
    px, py = curves.value(tf.get("pivot_x", 0.0), t), curves.value(tf.get("pivot_y", 0.0), t)
    ax, ay = curves.value(tf.get("anchor_x", 0.0), t), curves.value(tf.get("anchor_y", 0.0), t)
    gx, gy = -ax * W / 2, ay * H / 2                    # (錨點: x / y place the anchor, so the clip is moved off it)
    if not px and not py:
        return gx, gy
    sx = curves.value(tf.get("scale", 1.0), t) if scale is None else scale
    sy = (curves.value(tf.get("scale_y", tf.get("scale", 1.0)), t) if scale is None else scale) \
        if scale_y is None else scale_y
    deg = curves.value(tf.get("rotation", 0.0), t) if rotation is None else rotation
    lx, ly = px * W / 2, -py * H / 2                    # the pivot in the clip's frame (y down)
    qx = lx * sx * (-1 if curves.on(tf.get("flip_h"), t) else 1)
    qy = ly * sy * (-1 if curves.on(tf.get("flip_v"), t) else 1)
    b = math.radians(deg)                               # (clockwise on a y-down canvas)
    return gx + lx - (qx * math.cos(b) - qy * math.sin(b)), gy + ly - (qx * math.sin(b) + qy * math.cos(b))


def centre_px(tf, t, W, H):
    """Where a clip's centre is drawn on a W x H canvas at clip time t (canvas px, y down):
    x / y, moved by turning and scaling about its pivot (pivot_shift)."""
    dx, dy = pivot_shift(tf, t, W, H)
    return (W / 2 + curves.value(tf.get("x", 0.0), t) * W / 2 + dx,
            H / 2 - curves.value(tf.get("y", 0.0), t) * H / 2 + dy)


def walk_clips(tracks):
    """Yield every clip, descending into compound clips and groups."""
    for t in tracks:
        for c in t["clips"]:
            yield c
            if c.get("compound"):
                yield from walk_clips(c["compound"]["tracks"])
            elif is_group(c):
                yield from walk_clips(c["tracks"])


def all_tracks(tracks, inline=True):
    """The tracks and, inside groups, theirs (each group's after the track holding it) - a level as it is edited. inline
    False: a group's content is not gone into (it is a compound of its own, walked as one: every compound once)."""
    for t in tracks:
        yield t
        for c in t["clips"]:
            if inline and is_group(c) and "tracks" in c:
                yield from all_tracks(c["tracks"])


def clip_name(c):
    """What a clip (a layer) is called in the lists."""
    name = c.get("name") or ""
    if c["type"] == "text" and not c.get("named"):
        name = (c["text"].get("content") or "").replace("\n", " ")[:30]
    if c.get("asset"):
        from kiasecut import assets                              # (here, not at the top: project.py is read before the rest)
        name = name or assets.name_of(c["asset"])
    return name or c["type"]


def mix_of(view):
    """What holds the buses and master of the level a view (or the project) shows (soundfx.py):
    the view itself when it carries them (an open compound's), else the root compound."""
    if "buses" in view or "master" in view:
        return view
    return (view.get("compounds") or {}).get(view.get("active_timeline")) or {}


def level_tracks(view):
    """The tracks (their ids) whose 參考 (reference) setting does not leave them out: in the
    editor's preview (view["editing"]) the open level's and its groups'; none in an export,
    and never the tracks inside the compounds and timelines used on the level."""
    return {id(t) for t in all_tracks(view["tracks"])} if view.get("editing") else frozenset()


def present(track, level=()):
    """Whether a track is part of the picture and the sound at all: a 參考 track only on the
    level being edited (level: level_tracks())."""
    return not track.get("reference") or id(track) in level


def muted(holder):
    """Whether a track or bus is muted all along (one muted by keyframes is heard in between: soundgraph asks at each time)."""
    m = holder.get("muted")
    return all(k[1] for k in m["keys"]) if curves.is_animated(m) else bool(m)


def any_solo(tracks, level=()):
    """Whether a track of tracks is solo (and part of the sound: present)."""
    return any(t.get("solo") and present(t, level) for t in tracks)


def sounds(track, tracks, level=(), solo=None):
    """Gain of a track's sound (0 when muted, when another track of its level is solo, or a
    參考 track out of level). solo: any_solo(tracks, level), when the caller asks about every track of tracks (looked
    for again for each track, a level of 500 tracks was 250 000 looks each time its sound was listed). A 推桿 with
    keyframes: the most it gets to."""
    if muted(track) or not present(track, level):
        return 0.0
    if (any_solo(tracks, level) if solo is None else solo) and not track.get("solo"):
        return 0.0
    most = float(curves.max_abs(track.get("gain", 1.0)))
    return most or (1.0 if (track.get("expr") or {}).get("gain") else 0.0)       # (one all the way down may be brought up by an LFO)


def expr_time(c, prop, t_us, dur_us):
    """(time, duration) in us that the expression or LFO on prop of clip c reads at clip time t_us of a clip dur_us long: its
    own, or - for a layer of a static compound, which was put at 0 and made one frame long (edit.still_frame) - what the
    clip it was made from had there: expr_clock {prop: [us further on, the length it had or 0]}."""
    off, long = (c.get("expr_clock") or {}).get(prop) or (0, 0)
    return max(0, t_us + off), long or max(1, dur_us + off)


def speed(c):
    """How fast a clip's source plays (1: as recorded)."""
    try:
        v = float(c.get("speed", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return v if v > 0 else 1.0


CORNERS = ("radius_tl", "radius_tr", "radius_br", "radius_bl")    # 圓角 (in transform), clockwise from top left


def corner_radii(c, t, disp, H):
    """(top left, top right, bottom right, bottom left) 圓角 of picture clip c at clip time t, in
    the units of disp (its frame's (w, h) in canvas px; H the canvas height: the radii are px of a
    1080-high canvas at scale 1, so they grow with the clip), scaled down together where two of a
    side would overlap (as CSS does); None: square corners."""
    if c["type"] not in ("image", "video", "compound") or c.get("asset"):
        return None
    tf = c.get("transform") or {}
    r = [max(0.0, curves.value(tf.get(k, 0.0), t)) * H / 1080 for k in CORNERS]
    if not any(v > 0 for v in r):
        return None
    w, h = disp
    sides = ((w, r[0] + r[1]), (w, r[3] + r[2]), (h, r[0] + r[3]), (h, r[1] + r[2]))
    f = min([1.0] + [side / s for side, s in sides if s > 0])
    return tuple(v * f for v in r)


def has_corners(c):
    tf = c.get("transform") or {}
    return c["type"] in ("image", "video", "compound") and not c.get("asset") \
        and any(curves.is_animated(tf.get(k)) or (tf.get(k) or 0) > 0 for k in CORNERS)


def frozen(c):
    """The source time a frozen clip holds at (凍結幀), or None."""
    f = c.get("freeze")
    return float(f.get("src_us", c.get("source_start_us", 0))) if f and f.get("on") else None


def source_time(c, t):
    """The source time a clip shows at clip time t: with its speed (or its 曲線變速), held when frozen."""
    f = frozen(c)
    if f is not None:
        return f
    sc = c.get("speed_curve")
    if sc:
        dur = max(c["duration_us"], 1)
        win = curve_window(c)
        return c.get("source_start_us", 0) + curve_progress(sc["points"], t / dur, win) * dur * curve_mean(sc["points"], win)
    return c.get("source_start_us", 0) + t * speed(c)


def shows_the_same(then, now, fps):
    """Whether clip `now` shows, at every time of its own, the picture `then` (the clip as it was) showed there: what was worked out for
    `then` frame by frame is still about it. So it is when it was moved, or cut at its end; not when it was cut at its beginning, plays at
    another speed, is longer, or shows another file."""
    def what(c):
        m = c.get("media") or {}
        return c.get("type"), m.get("path"), bool(m.get("as_stored")), c.get("asset")
    frame, length = 1_000_000 / fps, now["duration_us"]
    if what(then) != what(now) or length > then["duration_us"] + frame / 2:
        return False
    return all(abs(source_time(then, length * i / 64) - source_time(now, length * i / 64)) <= frame / 2 for i in range(65))


# 曲線變速: speed_curve {points: [[u, speed]], reverse}: u the place in the clip (0 - 1, the first point at
# 0 and the last at 1), speed 0.1 - 10 there; between two points the speed eases from one to the
# other (smoothly, in log scale, as 剪映's curves look). With reverse (可倒放) a speed may also be
# 0 (the picture holds) or down to -10 (it plays backwards); between points of opposite signs (or
# 0) the speed eases straight from one to the other. The source position is the curve's
# integral; the clip plays the part of its source between the lowest and the highest position it
# reaches - its length times the curve's "extent" (the mean speed when it never goes backwards) -
# and "speed" holds that extent (what the rest of the program takes as its speed: trimming, the
# sound's range). Cut or trimmed, a clip plays its part of the curve (curve_window), so that what is seen stays where it was.
CURVE_SAMPLES = 512
CURVE_MIN, CURVE_MAX = 0.1, 10.0


def curve_speed_at(points, u):
    """The speed of a 曲線變速 at u (0 - 1)."""
    u = min(1.0, max(0.0, u))
    for (u0, s0), (u1, s1) in zip(points, points[1:]):
        if u <= u1:
            k = 0.0 if u1 <= u0 else (u - u0) / (u1 - u0)
            k = k * k * (3 - 2 * k)
            if s0 > 0 and s1 > 0 or s0 < 0 and s1 < 0:
                m = math.exp(math.log(abs(s0)) + (math.log(abs(s1)) - math.log(abs(s0))) * k)
                return m if s0 > 0 else -m
            return s0 + (s1 - s0) * k
    return points[-1][1]


def curve_reverses(c):
    """Whether clip c has a 曲線變速 that may play backwards (可倒放 on)."""
    sc = c.get("speed_curve")
    return bool(sc and sc.get("reverse"))


_cum = {}


def curve_window(c):
    """(from, to): the part of its 曲線變速 clip c plays, in the curve's u - (0, 1), all of it, unless the clip was cut or
    trimmed. Under 0 and past 1 (a clip made longer than its curve) the speed is the curve's first and last."""
    a, b = (c.get("speed_curve") or {}).get("window") or (0.0, 1.0)
    return float(a), float(b)


def curve_speed(c, t):
    """The speed clip c's 曲線變速 has at clip time t."""
    a, b = curve_window(c)
    return curve_speed_at(c["speed_curve"]["points"], a + (b - a) * t / max(c["duration_us"], 1))


def curve_shown(c):
    """The points of clip c's 曲線變速 as its editors show them: of the part it plays, u counted along the clip (0 - 1)."""
    pts = c["speed_curve"]["points"]
    a, b = curve_window(c)
    if (a, b) == (0.0, 1.0):
        return pts
    inner = [[round((u - a) / (b - a), 4), s] for u, s in pts if a + (b - a) * 0.002 < u < b - (b - a) * 0.002]
    return [[0.0, round(curve_speed_at(pts, a), 4)], *inner, [1.0, round(curve_speed_at(pts, b), 4)]]


def curve_cut(c, t0, t1):
    """What clip c with a 曲線變速 is when it covers its own time from t0 to t1 (past its ends too) with everything it shows
    left where it is: (the lowest source time it shows, the curve's extent there, its window)."""
    pts, dur = c["speed_curve"]["points"], max(c["duration_us"], 1)
    a, b = curve_window(c)
    per = (b - a) / dur                                   # the curve's u in a us of the clip
    win = (a + per * t0, a + per * t1)
    _us, share, extent = curve_table(pts, (a, b))
    at = c.get("source_start_us", 0) + float(share[0]) * dur * extent             # the source where the clip starts now ...
    if t0:
        _us, share, extent = curve_table(pts, tuple(sorted((a, win[0]))))
        at += float(share[-1] - share[0]) * extent * t0                           # ... and where it will
    _us, share, extent = curve_table(pts, win)
    return at - float(share[0]) * (t1 - t0) * extent, extent, win


def curve_room(c, spare, start):
    """How far (us of the timeline) clip c with a 曲線變速 that never runs backwards can go out at its start (else its end)
    on `spare` us more of its source: over the rest of its curve, then at the speed the curve has at that end."""
    import numpy as np
    pts, dur = c["speed_curve"]["points"], max(c["duration_us"], 1)
    a, b = curve_window(c)
    per = (b - a) / dur
    spare = max(0.0, spare)
    far = max(0.0, a if start else 1.0 - b)               # what is left of the curve on that side, in its u
    if far > 0:
        us, share, extent = curve_table(pts, (0.0, a) if start else (b, 1.0))
        takes = extent * far / per                        # the source under it
        if spare < takes:
            u = float(np.interp(1.0 - spare / takes, share, us)) if start else float(np.interp(spare / takes, share, us))
            return (1.0 - u if start else u) * far / per
        spare -= takes
    return far / per + spare / max(pts[0][1] if start else pts[-1][1], 1e-6)


def recut_curve(c, t0, t1):
    """Make clip c with a 曲線變速 cover its own time from t0 to t1 (curve_cut): its length, the part of its source and of its
    curve. Its place on the track and its keyframes are the caller's."""
    low, extent, (a, b) = curve_cut(c, t0, t1)
    c["duration_us"] = int(t1 - t0)
    c["source_start_us"] = max(0, round(low))
    c["speed"] = max(round(extent, 6), 1e-6)
    curve = {k: v for k, v in c["speed_curve"].items() if k != "window"}
    if abs(a) > 1e-9 or abs(b - 1.0) > 1e-9:              # (back to its whole length: as it was before it was cut)
        curve["window"] = [round(a, 12), round(b, 12)]
    c["speed_curve"] = curve


def curve_table(points, window=(0.0, 1.0)):
    """(u samples, where in the part of the source played each is: 0 - 1, the curve's extent: the
    share of its length the source moves between its lowest and highest place - its mean speed
    when it never goes backwards) of a 曲線變速."""
    key = (tuple(map(tuple, points)), window)              # (window: the part of the curve, curve_window; u counts along it)
    hit = _cum.get(key)
    if hit is None:
        import numpy as np
        a, b = window
        n = CURVE_SAMPLES * min(16, max(1, math.ceil(b - a)))         # (a clip far longer than its curve: the curve itself as finely)
        u = np.linspace(0.0, 1.0, n + 1)
        s = np.array([curve_speed_at(points, a + (b - a) * x) for x in u])
        cum = np.concatenate([[0.0], np.cumsum((s[1:] + s[:-1]) / 2) / n])
        lo = float(cum.min())
        extent = max(float(cum.max()) - lo, 1e-6)
        hit = (u, (cum - lo) / extent, extent)
        if len(_cum) > 64:
            _cum.clear()
        _cum[key] = hit
    return hit


def curve_progress(points, u, window=(0.0, 1.0)):
    """Where a 曲線變速 clip is at u (0 - 1) of its length in the part of its source it plays (0 - 1)."""
    import numpy as np
    us, share, _extent = curve_table(points, window)
    return float(np.interp(u, us, share))


def curve_mean(points, window=(0.0, 1.0)):
    """The curve's extent (curve_table): its mean speed when it never goes backwards."""
    return curve_table(points, window)[2]


def curve_source_offsets(c, ts):
    """For a 曲線變速 clip: how far into the part of its source it plays (us) at clip times ts
    (a numpy array) - its sound's samples, all at once."""
    import numpy as np
    pts = c["speed_curve"]["points"]
    us, share, mean = curve_table(pts, curve_window(c))
    dur = max(c["duration_us"], 1)
    return np.interp(np.asarray(ts, float) / dur, us, share) * dur * mean


def source_window(c):
    """(lowest, highest) source time clip c shows over its whole length."""
    if curve_reverses(c) and frozen(c) is None:
        a = c.get("source_start_us", 0)
        return a, a + c["duration_us"] * speed(c)
    a, b = source_time(c, 0), source_time(c, c.get("duration_us", 0))
    return min(a, b), max(a, b)


_back = {}


def reverse_ranges(c):
    """[(lowest, highest) source time] of each stretch where clip c's 曲線變速 runs backwards (可倒放), in order along
    the clip: the frames those stretches show (tween.py keeps them as forward play reads them)."""
    sc = c.get("speed_curve")
    if not sc or not sc.get("reverse") or frozen(c) is not None:
        return []
    pts = sc["points"]
    dur = max(c["duration_us"], 1)
    src = c.get("source_start_us", 0)
    win = curve_window(c)
    key = (tuple(map(tuple, pts)), win, dur, src)
    hit = _back.get(key)
    if hit is None:
        us, share, extent = curve_table(pts, win)
        pos = [src + x * dur * extent for x in share]
        hit, run = [], None
        for i in range(len(us) - 1):
            if curve_speed_at(pts, win[0] + (win[1] - win[0]) * (us[i] + us[i + 1]) / 2) < 0:
                lo, hi = min(pos[i], pos[i + 1]), max(pos[i], pos[i + 1])
                run = (lo, hi) if run is None else (min(run[0], lo), max(run[1], hi))
            elif run is not None:
                hit.append(run)
                run = None
        if run is not None:
            hit.append(run)
        if len(_back) > 64:
            _back.clear()
        _back[key] = hit
    return hit


def plays_backwards(c, t):
    """Whether clip c's source runs backwards at clip time t (a 曲線變速 below 0 there)."""
    sc = c.get("speed_curve")
    if not sc or not sc.get("reverse") or frozen(c) is not None:
        return False
    return curve_speed(c, t) < 0


# 補格 (frame_interp): what a clip shows between two frames of its video when it plays slower than the
# file's frame rate - "nearest" (absent: the frame at that time, as ever), "blend" (the two frames
# cross-faded) or "flow" (光流: both frames moved along the motion between them, tween.py).
FRAME_INTERPS = ("nearest", "blend", "flow")


def frame_interp(c):
    v = c.get("frame_interp")
    return v if v in FRAME_INTERPS else "nearest"


TIME_FILTER = "builtin:frame_rate"      # 降低幀數: a clip's time steps at its fps (no picture change)
GRAPH_FILTER = "nodes:graph"       # a node effect (fx.GRAPH): not a file, whatever its name looks like
FREEZE_FILTER = "builtin:freeze"        # 凍結: a clip's time held where its effects begin (its start)
TIME_FILTERS = (TIME_FILTER, FREEZE_FILTER)
MOTION_BLUR_FILTER = "builtin:transform_motion_blur"   # 動態模糊: the clip drawn over the shutter (shutter_times)
PATH_FILTER = "nodes:pathfx"            # 路徑效果 (fx.PATHFX): works on a shape's outline before it is drawn, not on the picture
AI_DENOISE_FILTER = "builtin:ai_denoise"      # AI 降噪: worked out on the CPU (aidenoise.py) by the renderers, not by its shader
TEMPORAL_DENOISE_FILTER = "builtin:temporal_denoise"   # 時間降噪: the clip drawn at the frames round this one, merged (denoise_times)
GHOST_FILTERS = ("builtin:echo", "builtin:trail")   # 殘影, 軌跡: the clip drawn again at times before this one (ghosts.py)
PLACE_FILTERS = TIME_FILTERS + (MOTION_BLUR_FILTER, PATH_FILTER, TEMPORAL_DENOISE_FILTER) + GHOST_FILTERS   # effects the program does itself, not on the picture


def effect_on(e, t=None):
    """Whether effect e is on at clip time t: its keyframed switch e["on"] when it has one, else unless it is "disabled".
    Without a time a keyframed one counts as on: it may be."""
    return curves.on(e["on"], t) if "on" in e else not e.get("disabled")


MATTE_SWITCHES = ("on", "show", "invert", "body")


def group_matte(g, t=None):
    """A group's 遮罩 settings at clip time t: its compound's (shared by every clip showing it), and over them the switches this clip
    has keyframes for (g["matte_keys"], in the clip's own time). Without a time those count as on: they may be."""
    m, keys = g.get("matte") or {}, g.get("matte_keys")
    return dict(m, **{k: curves.on(v, t) for k, v in keys.items()}) if keys else m


def switched(c):
    """Whether clip c has keyframes on a switch that is asked about without a time (at_switches)."""
    if c.get("matte_keys") or isinstance(c.get("fx_through"), dict) or isinstance((c.get("mask") or {}).get("enabled"), dict):
        return True
    b = c.get("backdrop")
    if b and (isinstance(b.get("on"), dict) or isinstance(b.get("hide"), dict)):
        return True
    return any("on" in e for e in c.get("effects") or ())


def at_switches(c, t):
    """Clip c with its keyframed switches (switched) as they are at clip time t: its effects' and its mask's 啟用, 套用至背景, 隱藏本體,
    效果穿透, a group's 遮罩. The clip itself when it has none. What draws a clip draws this one (propexpr.at), so that nothing further
    on needs to know the time. 降低幀數 and 凍結 are switched by the clip's own time, the others in the steps those make."""
    if not switched(c):
        return c
    out = dict(c)
    settle = lambda e, at: e if "on" not in e or effect_on(e, at) else dict({k: v for k, v in e.items() if k != "on"}, disabled=True)
    if out.get("effects"):
        out["effects"] = [settle(e, t) if e.get("filter") in TIME_FILTERS else e for e in out["effects"]]
        t = stepped(out, t)
        out["effects"] = [settle(e, t) for e in out["effects"]]
    m = out.get("mask")
    if m and isinstance(m.get("enabled"), dict) and not curves.on(m["enabled"], t):
        out["mask"] = dict(m, enabled=False)
    if isinstance(out.get("fx_through"), dict):
        out["fx_through"] = curves.on(out["fx_through"], t)
    if out.get("backdrop"):
        out["backdrop"] = {k: curves.on(v, t) for k, v in out["backdrop"].items()}
    if out.pop("matte_keys", None):
        out["matte"] = group_matte(c, t)
    return out


def stepped(c, t):
    """Clip time t held to the frame grid of the clip's 降低幀數 effect (the first one that is
    on), or at 0 by 凍結, else t: the content, keyframes and effects all move in its steps.
    On a filter clip it is the time the tracks under it are drawn at (render.draw_filter_clip)."""
    for e in c.get("effects") or ():
        if e.get("filter") == FREEZE_FILTER and effect_on(e, t):
            return 0
        if e.get("filter") == TIME_FILTER and effect_on(e, t):
            rate = curves.value((e.get("params") or {}).get("fps", 12.0), t)
            if rate > 0:
                step = 1_000_000 / rate
                return int(t // step * step)
    return t


def backdrop_of(c):
    """(on, hide body) of a clip's 套用至背景: off without effects that draw; a clip that is
    not a built-in asset always hides its body."""
    b = c.get("backdrop") or {}
    if not b.get("on") or not visual_effects(c):
        return False, False
    return True, bool(b.get("hide")) or not c.get("asset")


def backdrop_inside(comp):
    """Whether compound content comp has clips that work on what is under them: 套用至背景
    ones and filter clips, on its shown picture tracks, in its 穿透 groups (their clips draw
    straight on it) and in compound clips that pass theirs through (passes_through)."""
    for tr in (comp or {}).get("tracks") or ():
        if tr["kind"] == "audio" or not visible(tr):
            continue
        for c in tr["clips"]:
            if (visual_effects(c) if c["type"] == "filter" else backdrop_of(c)[0]) or passes_through(c):
                return True
            blend = c.get("blend")
            if is_group(c) and (blend == "pass_through" or curves.is_animated(blend)) and backdrop_inside(c):
                return True
    return False


def passes_through(c):
    """效果穿透: whether compound clip c lets the clips inside that work on what is under them
    (backdrop_inside) see what is under c as well - switched on, and it has some."""
    return c.get("type") == "compound" and bool(c.get("fx_through")) and backdrop_inside(c.get("compound"))


SHADOW = "builtin:_shadow"


def shadow_effect(c):
    """The effect that draws a clip's 陰影 (the shadow_* of its transform: on, colour, opacity, x, y, blur), or None: it is not
    switched on (and has no keyframes to), or the clip is a filter, which has no picture of its own."""
    tf = c.get("transform")
    if not tf or c.get("type") == "filter":
        return None
    on = tf.get("shadow_on")
    if not on and not curves.is_animated(on):
        return None
    return {"id": "~shadow", "filter": SHADOW, "params": {
        "on": on, "color": tf.get("shadow_color", [0.0, 0.0, 0.0, 1.0]), "opacity": tf.get("shadow_opacity", 0.5),
        "x": tf.get("shadow_x", 6.0), "y": tf.get("shadow_y", 6.0), "blur": tf.get("shadow_blur", 8.0), "spread": tf.get("shadow_spread", 0.0)}}


def shadow_kind(c):
    """Which 陰影 text clip c has: "text" - the words' own (its text's shadow_*: over the background, turned and scaled with the clip), "clip" -
    the whole clip's, its background included (its transform's: shadow_effect) - or "both". With neither switched on: the one that was
    set last, else the words'."""
    tx, tf = c.get("text") or {}, c.get("transform") or {}
    words, whole = (bool(h.get("shadow_on")) or curves.is_animated(h.get("shadow_on")) for h in (tx, tf))
    if words and whole:
        return "both"
    if words or whole:
        return "text" if words else "clip"
    set_ = [any(k.startswith("shadow_") for k in h) for h in (tx, tf)]
    return "clip" if set_ == [False, True] else "text"


def has_particles(c):
    """True when clip c draws a particle system: a particle object, or a clip with the 粒子系統 effect on."""
    if (c.get("asset") or {}).get("family") == "particles":
        return True
    return any(e.get("filter", "").endswith("particle_system") and effect_on(e) for e in c.get("effects") or ())


def visual_effects(c, shadow=False):
    """The effects that change a clip's picture: on, and not a time effect (stepped()) or 動態模糊. shadow: the clip's 陰影 too,
    last (as it is drawn: the clip's own drawing, not what a filter clip or 套用至背景 works on)."""
    out = [e for e in c.get("effects") or () if effect_on(e) and e.get("filter") not in PLACE_FILTERS]
    if (c.get("asset") or {}).get("family") == "particles":       # a particle object: the particle system, from its own settings, first
        from . import assets
        out.insert(0, assets.particle_effect(c["asset"]))
    sh = shadow_effect(c) if shadow else None
    return out + [sh] if sh else out


def active_mask(c):
    """The clip's mask if it is switched on (one whose switch has keyframes counts: at_switches says when), else None."""
    m = c.get("mask")
    return m if m and m.get("enabled", True) else None


def picture_size(c, W, H, k=1.0, t=0):
    """On-canvas size at scale 1 of an image or video clip on a W x H level: fitted into it,
    as Jianying does. A built-in asset (clip["asset"]) has its own size in canvas pixels, at
    clip time t (it can have keyframes); k converts those to the units W and H are in."""
    m = c["media"]
    if c.get("asset"):
        from . import assets
        w, h = assets.size_at(c["asset"], t)
        return w * k, h * k
    if c.get("viz"):                                    # an Audio Visualizer has a size of its own, as a shape
        return float(c["viz"].get("w", m["width"])) * k, float(c["viz"].get("h", m["height"])) * k
    fit = min(W / m["width"], H / m["height"])
    return m["width"] * fit, m["height"] * fit


def visible(track, level=()):
    """Whether a track's pictures draw: not hidden, nor a 參考 track out of level (present())."""
    return not track.get("hidden") and present(track, level)


def locked(track):
    """A locked track (鎖定): its clips cannot be selected, on the timeline or the preview, and
    nothing is moved or dropped onto it; it still plays and shows."""
    return bool(track.get("locked"))


# -- shared compounds -------------------------------------------------------------------------------
def _tracks_out(tracks, proj=None):
    """Tracks with compound clips reduced to their compound_id, and the effects that use a VFX Node to its id (shallow copies);
    the members of a group node that points at a VFX Node tree are left out too (the tree has them)."""
    out = []
    for t in tracks:
        clips = []
        for c in t["clips"]:
            if "compound_id" in c:
                c = unlinked(c)
            elif is_group(c):                              # (a group not yet made a compound's: as it is)
                c = dict(c, tracks=_tracks_out(c["tracks"], proj))
            if proj is not None and any(e.get("graph") and not e.get("vfx") for e in c.get("effects") or ()):
                from . import vfxtree
                c = dict(c, effects=[vfxtree.stripped(proj, e) for e in c["effects"]])
            if any(e.get("vfx") for e in c.get("effects") or ()):
                c = dict(c, effects=[{k: v for k, v in e.items() if k not in ("graph", "sources")} if e.get("vfx") else e
                                     for e in c["effects"]])
            clips.append(c)
        out.append(dict(t, clips=clips))
    return out


def _sync(p):
    """A list assigned to p["tracks"] becomes the root compound's tracks."""
    root = (p.get("compounds") or {}).get(p.get("active_timeline"))
    if root is not None and "tracks" in p and root["tracks"] is not p["tracks"]:
        root["tracks"] = p["tracks"]


def detached(p):
    """The project as stored: links to shared compounds and the open timeline left out."""
    _sync(p)
    out = {k: v for k, v in p.items() if k != "tracks"}
    out["compounds"] = {k: dict(v, tracks=_tracks_out(v["tracks"], p)) for k, v in p.get("compounds", {}).items()}
    return out


def dumps(p, **kw):
    return json.dumps(detached(p), ensure_ascii=False, **kw)


def legacy_text_padding(tx):
    """A text saved with one background padding (bg_pad) gets it on each of the four sides (bg_pad_l / r / t / b)."""
    if tx and "bg_pad" in tx and not any(f"bg_pad_{k}" in tx for k in "lrtb"):
        for k in "lrtb":
            tx[f"bg_pad_{k}"] = copy.deepcopy(tx["bg_pad"])


def _share_vfx(p, e):
    """Effect e uses a VFX Node: its graph and sources are the node's own (one object, so editing it in one clip edits every
    use), and the parameters the node has gained since get their defaults. A node the project lacks (an effect pasted
    from another project) is made from the effect."""
    nodes = p.setdefault("vfx_nodes", {})
    m = nodes.get(e["vfx"])
    if m is None:
        if not e.get("graph"):
            e.pop("vfx")
            return
        m = nodes[e["vfx"]] = {"id": e["vfx"], "name": "VFX Node", "graph": e["graph"], "sources": e.get("sources") or {}}
    e["graph"], e["sources"] = m["graph"], m.setdefault("sources", {})
    from . import nodegraph
    for k, v in nodegraph.default_params(e["graph"]).items():
        if k not in e["params"]:
            e["params"][k] = copy.deepcopy(v)


EXPOSE_PREFIX = "expose."                           # (nodegraph.expose_key)


def sync_vfx(p, touched=()):
    """After an edit: the effects of VFX Nodes it went through (touched) hand their graph and sources to the node, and what the
    nodes inside were set to (a Math's operation, its numbers: not the values of the effect's own parameters, which each use
    keeps) to the node's start values and to every other use - the graph is one, so are its settings; then every use points at
    the node's graph again (an edit may have replaced the graph object)."""
    nodes = p.get("vfx_nodes")
    if not nodes:
        return
    changed = {}
    _sync_vfx(p, nodes, touched, changed)
    from . import vfxtree
    vfxtree.sync(p, touched)


def _sync_vfx(p, nodes, touched, changed):
    for e in touched:
        m = nodes.get(e.get("vfx"))
        if m is not None and e.get("graph") is not None:
            m["graph"], m["sources"] = e["graph"], e.get("sources") if e.get("sources") is not None else m.get("sources", {})
            start = m.setdefault("params", {})
            for k, v in (e.get("params") or {}).items():
                if not k.startswith(EXPOSE_PREFIX) and start.get(k) != v:
                    start[k] = copy.deepcopy(v)
                    changed.setdefault(e["vfx"], {})[k] = v
    for c in all_clips(p):
        for e in c.get("effects") or ():
            if e.get("vfx"):
                for k, v in changed.get(e["vfx"], {}).items():
                    if e["params"].get(k) != v:
                        e["params"][k] = copy.deepcopy(v)
                _share_vfx(p, e)


def inline_vfx(comps, p):
    """Stored compounds (the form dumps gives) with the VFX Nodes their effects use written into them, the effects on their
    own: a compound kept for another project cannot count on this project's nodes."""
    nodes = p.get("vfx_nodes") or {}

    from . import vfxtree

    def visit(tracks):
        for t in tracks:
            for c in t["clips"]:
                for e in c.get("effects") or ():
                    m = nodes.get(e.get("vfx"))
                    if m is not None:
                        e["graph"], e["sources"] = copy.deepcopy(m["graph"]), copy.deepcopy(m.get("sources") or {})
                    e.pop("vfx", None)
                    vfxtree.restore(p, e)                 # (a group node comes with its members: the file holds the VFX Node it points at)
                if is_group(c) and "tracks" in c and "compound_id" not in c:
                    visit(c["tracks"])
    for comp in comps.values():
        visit(comp["tracks"])
    return comps


def vfx_uses(p):
    """{VFX Node id: [(clip, effect)]} of every use, in every timeline and compound."""
    out = {vid: [] for vid in p.get("vfx_nodes") or {}}
    for c in all_clips(p):
        for e in c.get("effects") or ():
            if e.get("vfx") in out:
                out[e["vfx"]].append((c, e))
    return out


def new_vfx_id(p):
    ids = set(p.get("vfx_nodes") or ())
    n = len(ids) + 1
    while f"vn{n}" in ids:
        n += 1
    return f"vn{n}"


def link(p):
    """Point every compound clip at its shared entry and p.tracks at the open timeline (after
    loading or restoring a snapshot)."""
    comps = p.setdefault("compounds", {})
    p.setdefault("vfx_nodes", {})
    _sync(p)
    if not any(c.get("fit") for c in comps.values()):    # (there is always one to edit)
        comps[_free_id(comps, "tl")] = {"name": "時間線 1", "tracks": p.get("tracks", []), "fit": True}
    if not (comps.get(p.get("active_timeline")) or {}).get("fit"):
        p["active_timeline"] = next(k for k, c in comps.items() if c.get("fit"))
    p["tracks"] = comps[p["active_timeline"]]["tracks"]
    p.setdefault("duration_us", end_us(p["tracks"]))
    for comp in comps.values():                          # a fit one has the project's canvas, its length its content's
        if comp.get("fit"):
            comp["width"], comp["height"] = p.get("width", 1920), p.get("height", 1080)
            comp["duration_us"] = end_us(comp["tracks"])

    def visit(tracks):
        for t in tracks:
            for c in t["clips"]:
                legacy_text_padding(c.get("text"))
                if c.get("viz"):
                    from . import viz
                    viz.migrate(c)
                for e in c.get("effects") or []:
                    if e.get("vfx"):
                        _share_vfx(p, e)
                    if e.get("graph"):
                        from . import nodegraph
                        nodegraph.migrate(e["graph"], e.get("params"))
                if "compound_id" in c:
                    link_clip(comps, c)
                elif is_group(c) and "tracks" in c:
                    visit(c["tracks"])
    for comp in list(comps.values()):
        adopt_groups(p, comp["tracks"])                  # (a group pasted or restored without its compound)
    for comp in comps.values():
        visit(comp["tracks"])
    from . import vfxtree
    vfxtree.settle(p)                                    # (old groups become VFX Nodes; every group node meets its tree)
    return p


def _free_id(taken, prefix):
    n = 1
    while f"{prefix}{n}" in taken:
        n += 1
    return f"{prefix}{n}"


def timeline(p, tl_id=None):
    """A compound by id (the root one: None)."""
    return p["compounds"][tl_id or p["active_timeline"]]


def timelines(p):
    """[(id, compound)] of the fit compounds (what timelines were): the ones that can be edited as the root, in id order."""
    return [(k, c) for k, c in (p.get("compounds") or {}).items() if c.get("fit")]


def all_clips(p):
    """Every clip of every compound (the root one too, groups' content too), each compound once."""
    for comp in p.get("compounds", {}).values():
        for t in all_tracks(comp["tracks"], inline=False):
            yield from t["clips"]


def shown_by(p, kid):
    """How many clips show compound kid, wherever they are - also in compounds no timeline uses (compound_uses starts
    from the timelines: a component only built so far is not reached)."""
    return sum(ref_of(c) == kid for c in all_clips(p))


def new_compound_id(p):
    ids = set(p.get("compounds", {}))
    n = len(ids) + 1
    while f"k{n}" in ids:
        n += 1
    return f"k{n}"


def _without_ids(obj):
    if isinstance(obj, dict):
        return {k: _without_ids(v) for k, v in obj.items() if k not in ("id", "name")}
    if isinstance(obj, list):
        return [_without_ids(v) for v in obj]
    return obj


def normalize(p):
    """Bring a loaded or imported project to the current model: compound content written
    inside clips (version 1, Jianying imports) becomes shared entries of p.compounds, one
    per distinct content (copies that differ only in ids are merged), and is linked."""
    comps = p.setdefault("compounds", {})
    if "timelines" not in p and not any(c.get("fit") for c in comps.values()):     # versions 1 and 2: one timeline
        p["timelines"] = [{"id": "tl1", "name": "時間線 1", "tracks": p.get("tracks", [])}]
        p["active_timeline"] = "tl1"
    for tl in p.pop("timelines", None) or []:              # versions 3 - 5: timelines become fit compounds (ids kept)
        comps[tl["id"]] = dict({k: v for k, v in tl.items() if k != "id"}, fit=True)
    for comp in comps.values():
        for t in all_tracks(comp["tracks"]):
            for c in t["clips"]:
                if "timeline_id" in c:                   # a clip that showed a timeline shows that compound
                    c["compound_id"] = c.pop("timeline_id")
                if c.get("type") in ("image", "video") and c.get("media") and not isinstance(c.get("transform"), dict):
                    c["transform"] = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}   # (placed on 2026-12-18 without one: it could not be picked)
    for comp in list(comps.values()):                     # version 6: a group's clips are a compound's (canvas "parent")
        adopt_groups(p, comp["tracks"])
    if p.get("active_timeline") in comps:
        p["tracks"] = comps[p["active_timeline"]]["tracks"]
    _sync(p)
    refresh_duration(p)                                  # (a file whose stored length was out of date: the timeline was that short until an edit)
    for tracks in [c["tracks"] for c in comps.values()]:
        for t in all_tracks(tracks):                     # 文字 tracks (before 2026-11-24) are picture tracks
            if t.get("kind") == "text":
                t["kind"] = "video"

    def key_of(comp):
        return json.dumps(_without_ids(_tracks_out(comp["tracks"])), sort_keys=True)             + json.dumps([comp.get("width"), comp.get("height")])

    seen = {}

    def inline(tracks):
        """Whether a clip in tracks (groups' own too) still holds its compound's content."""
        for t in tracks:
            for c in t["clips"]:
                if is_group(c) and "tracks" in c and "compound_id" not in c:
                    if inline(c["tracks"]):
                        return True
                elif c.get("type") == "compound" and "compound_id" not in c and "timeline_id" not in c:
                    return True
        return False

    def visit(tracks):
        for t in tracks:
            for c in t["clips"]:
                if is_group(c) and "tracks" in c and "compound_id" not in c:
                    visit(c["tracks"])
                    continue
                if c.get("type") != "compound" or "compound_id" in c or "timeline_id" in c:
                    continue
                comp = c.pop("compound")
                visit(comp["tracks"])                        # nested ones first
                key = key_of(comp)
                if key not in seen:
                    kid = new_compound_id(p)
                    comp.setdefault("name", c.get("name") or "複合片段")
                    comp.setdefault("duration_us", end_us(comp["tracks"]))
                    comps[kid] = comp
                    seen[key] = kid
                c["compound_id"] = seen[key]
    if any(inline(comp["tracks"]) for comp in comps.values()):   # (none, as in every file since version 2: no entry's key is
        for cid, comp in list(comps.items()):              # worked out - 7 s of an 8 s load with 14 000 clips; entries saved before
            visit(comp["tracks"])
            seen.setdefault(key_of(comp), cid)
    for comp in comps.values():                            # static compounds once froze at still_us:
        still = comp.pop("still_us", 0)                    # that moment becomes their first frame
        if comp.get("static") and still:
            from .edit import freeze_at
            freeze_at(comp["tracks"], still)
    from . import assets
    for c in all_clips(p):                                 # built-in assets of older versions
        if c.get("asset") and "outline" in c["asset"]:
            c["asset"] = assets.normalize(c["asset"])
        if "motion_blur" in c:                             # 動態模糊 was a clip setting: now an effect
            from .edit import new_effect_id
            mb = c.pop("motion_blur") or {}
            c.setdefault("effects", []).insert(0, {
                "id": new_effect_id(), "filter": MOTION_BLUR_FILTER, "enabled": True,
                "params": {"shutter": float(mb.get("shutter", 180.0)), "samples": int(mb.get("samples", 8))}})
        if "eq" in c:                                      # (the 內建 EQ of a clip: the first effect of its chain)
            from . import soundfx
            soundfx.take_in_eq(c)
    if p.get("version", VERSION) < 5:                      # Glare's 光源位置 counted y down: now up, as Blender's
        for c in all_clips(p):
            for e in c.get("effects") or []:
                _flip_sun(e)
    if p.get("version", VERSION) < 8:                      # (before link, which gives a shared VFX Node's uses the defaults)
        shared = p.get("vfx_nodes") or {}
        for c in all_clips(p):
            for e in c.get("effects") or []:
                keep_old_glare(e, (shared.get(e.get("vfx")) or {}).get("graph"))
        for m in shared.values():                          # (what new uses of the node start with)
            keep_old_glare({"graph": m.get("graph"), "params": m.setdefault("params", {})})
    if p.get("version", VERSION) < 9:
        for c in all_clips(p):
            _tighten_pivot(c)
    if p.get("version", VERSION) < 18:                     # (滾動 went round the whole frame: now the object, unless it says so)
        shared = p.get("vfx_nodes") or {}
        for c in all_clips(p):
            for e in c.get("effects") or []:
                keep_old_scroll(e, (shared.get(e.get("vfx")) or {}).get("graph"))
        for m in shared.values():
            keep_old_scroll({"graph": m.get("graph"), "params": m.setdefault("params", {})})
    lfo_moved, groups_untold = (p.get("version", VERSION) < v for v in (11, 24))
    stamp_version(p, who=False)                            # (a newer program's file keeps its numbers: its data is kept)
    if not newer(p):                                       # (written_by is said again at each save; a newer program's is kept
        p.pop("written_by", None)                          # to name it when the project opens)
    p = link(p)
    if groups_untold:
        from . import vfxtree
        vfxtree.mark_path_trees(p)
    if lfo_moved:                                          # static clips' LFOs swung whatever 讀取時間 said: those that have any read the time
        from . import components
        for c in all_clips(p):
            if is_static(c) and "static_live" not in c and components.swings(c["compound"]):
                c["static_live"] = True
    return p


def keep_old_glare(e, graph=None):
    """An effect saved before the Blender Glare had 光散到透明區域 looks as it did: the setting, which a new Glare has on, is written off."""
    _keep_old(e, graph, "builtin:blender_glare", "spill", False)


def keep_old_scroll(e, graph=None):
    """An effect saved before 滾動 had 捲動範圍 looks as it did: over the whole frame."""
    _keep_old(e, graph, "builtin:scroll", "area", "整個畫面")


def _keep_old(e, graph, ref, name, value):
    """Give parameter `name` of filter ref its value of before it was there, where effect e has none: the effect itself, or such
    nodes of its graph (`graph` when e keeps it elsewhere)."""
    if e.get("filter") == ref:
        e.setdefault("params", {}).setdefault(name, value)
    graph = e.get("graph") or graph
    if graph:
        from . import nodegraph
        for nid, node in nodegraph.flatten(graph)["nodes"].items():
            if node.get("type") == nodegraph.FILTER and node.get("ref") == ref:
                e.setdefault("params", {}).setdefault(nodegraph.param_key(nid, name), value)


def _flip_y(v):
    """A parameter value of the height of a point (a number, or keys) seen from the other end: 1 - v."""
    if isinstance(v, dict) and v.get("keys"):
        keys = [[k[0], 1.0 - k[1]] + ([k[2], -k[3], k[4], -k[5]] if len(k) >= 6 else list(k[2:])) for k in v["keys"]]
        return dict(v, keys=keys)
    return 1.0 - v if isinstance(v, (int, float)) and not isinstance(v, bool) else v


def _flip_sun(e):
    """Turn the 光源位置 of the Blender Glare effects in effect e (the effect itself, or the nodes of its graph) upside down."""
    params = e.get("params") or {}
    keys = []
    if e.get("filter") == "builtin:blender_glare":
        keys.append("sun_position")
    if e.get("graph"):
        from . import nodegraph
        graph = nodegraph.flatten(e["graph"])
        bound = nodegraph.binds(e["graph"], params)
        for nid, node in graph["nodes"].items():
            if node.get("type") == nodegraph.FILTER and node.get("ref") == "builtin:blender_glare":
                b = bound.get((nid, nodegraph.PARAM + "sun_position"))
                keys.append(nodegraph.expose_key(b) if b else nodegraph.param_key(nid, "sun_position"))
    for k in keys:
        v = params.get(k)
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            params[k] = [v[0], _flip_y(v[1])] + list(v[2:])


THUMBNAIL = "_thumbnail"         # a static compound of this name is the project's thumbnail


def thumbnail_compound(p):
    """The compound named _thumbnail when it is static (only a static one counts), else None."""
    return next((c for c in p.get("compounds", {}).values()
                 if c.get("name") == THUMBNAIL and c.get("static")), None)


def is_static(c):
    """Whether clip c shows a static compound (靜態片段): its first frame, used like a picture."""
    return c.get("type") == "compound" and bool((c.get("compound") or {}).get("static"))


def static_live(c):
    """Whether clip c, which shows a static compound, draws it afresh at its own time (static_live) instead of as a still: the
    effects inside that read the time (noise, flicker...) move, and what the layers have for the time (LFOs) with them."""
    return is_static(c) and bool(c.get("static_live"))


def shutter_times(c, t_us, fps):
    """動態模糊 (the clip's first 動態模糊 effect that is on: params shutter in degrees, samples):
    the times (us, on the clip's timeline) clip c is drawn at and averaged - the samples spread
    over the shutter (180°: half a frame) round t_us, as After Effects does, kept inside the clip -
    or None when it has none or works on what is under it (套用至背景, 效果穿透). The whole clip is
    drawn each time, so everything that moves in it smears: its place, its keyframes and
    expressions, a text's or a shape's animation, the clips in a compound, a video's frames."""
    mb = next((e.get("params") or {} for e in c.get("effects") or ()
               if e.get("filter") == MOTION_BLUR_FILTER and effect_on(e)), None)
    if mb is None or c.get("type") in ("filter", "audio") or backdrop_of(c)[0] or passes_through(c):
        return None
    t = t_us - c["start_us"]
    n = max(2, min(64, int(round(curves.value(mb.get("samples", 16), t)))))
    span = max(0.0, min(720.0, float(curves.value(mb.get("shutter", 180.0), t)))) / 360 * 1_000_000 / max(fps, 1e-6)
    if span <= 0:
        return None
    lo, hi = c["start_us"], c["start_us"] + max(0, c["duration_us"] - 1)
    return [min(hi, max(lo, t_us + ((i + 0.5) / n - 0.5) * span)) for i in range(n)]


def denoise_times(c, t_us, fps):
    """時間降噪 (the clip's first one that is on): (times, strength) - t_us first, then the frames round it (frames before and
    after, kept inside the clip) that it is merged with, a pixel at a time, as far as each is like it (render.temporal_merge) -
    or None when it has none, has 動態模糊 (that is drawn instead), or works on what is under it."""
    td = next((e.get("params") or {} for e in c.get("effects") or ()
               if e.get("filter") == TEMPORAL_DENOISE_FILTER and effect_on(e)), None)
    if td is None or c.get("type") in ("filter", "audio") or backdrop_of(c)[0] or passes_through(c):
        return None
    t = t_us - c["start_us"]
    n = max(1, min(3, int(round(curves.value(td.get("frames", 2), t)))))
    strength = max(0.001, float(curves.value(td.get("strength", 0.08), t)))
    step = 1_000_000 / max(fps, 1e-6)
    lo, hi = c["start_us"], c["start_us"] + max(0, c["duration_us"] - 1)
    others = [u for k in range(1, n + 1) for u in (t_us - k * step, t_us + k * step) if lo <= u <= hi]
    return ([t_us] + others, strength) if others else None


def compound_holders(c):
    """The dicts of clip c that name a compound by its "compound_id": the clip itself (a
    compound clip), its compound mask, its effects' compound sources."""
    out = [c] if c.get("compound_id") else []
    if (c.get("mask") or {}).get("compound_id"):
        out.append(c["mask"])
    for e in c.get("effects") or []:
        out += [s for s in (e.get("sources") or {}).values() if isinstance(s, dict) and s.get("compound_id")]
    return out


def ref_of(c):
    """The compound id a clip shows, or None."""
    return c.get("compound_id")


def content(p, ref):
    """The compound with id ref."""
    return p["compounds"][ref]


def compound_uses(p):
    """{compound id: [(fit compound id, parent path (clip ids), clip)]} for every clip showing one, from every fit compound
    (what timelines were) down, nested ones reached through every clip that shows their parent."""
    uses = {k: [] for k in p.get("compounds", {})}

    def visit(tl, tracks, path):
        for t in all_tracks(tracks, inline=False):
            for c in t["clips"]:
                if ref_of(c):
                    uses.setdefault(ref_of(c), []).append((tl, list(path), c))
                    if len(path) < 16:                    # (a loop cannot be made, but stay safe)
                        visit(tl, c["compound"]["tracks"], path + [c["id"]])
    for tid, tl in timelines(p):
        visit(tid, tl["tracks"], [])
    return uses


def static_groups(p):
    """The ids of the groups' compounds (Ctrl+G, canvas "parent") made inside static compounds (靜態片段), at any depth
    of groups there: part of that still picture, not compounds of their own (the compound list leaves them out)."""
    comps, out = p.get("compounds", {}), set()

    def visit(tracks, depth=0):
        for t in all_tracks(tracks, inline=False):
            for c in t["clips"]:
                kid = c.get("compound_id")
                if is_group(c) and kid in comps and kid not in out and depth < 16:
                    out.add(kid)
                    visit(comps[kid]["tracks"], depth + 1)
    for comp in comps.values():
        if comp.get("static"):
            visit(comp["tracks"])
    return out


def group_compounds(p):
    """The ids of the groups' compounds (Ctrl+G, canvas "parent": no canvas of their own, they draw on the one of the level they
    are on): not in the compound lists (the 複合片段 tab, a blank tab's picker, a compound mask's) - shown by a compound clip,
    used as a mask or saved to the Library, one would have no canvas to draw on. The static groups (static_groups) are among them.
    The transitions (轉場, kind "transition": transitions.py) are left out of those lists with them: they go on junctions, from
    the Library's 轉場 tab."""
    return {k for k, comp in (p.get("compounds") or {}).items() if comp.get("canvas") == "parent" or comp.get("kind") == "transition"}


def holders_of(p, inner_id):
    """The ids of every compound and timeline that contains() inner_id (itself too), found in one pass over the project
    (contains() of each compound walks what it shows again for every one asked about)."""
    shown_in = {}                                          # id -> the ids of what shows it
    for kid, comp in p.get("compounds", {}).items():
        for t in all_tracks(comp["tracks"], inline=False):
            for c in t["clips"]:
                if ref_of(c):
                    shown_in.setdefault(ref_of(c), set()).add(kid)
    out, stack = set(), [inner_id]
    while stack:
        k = stack.pop()
        if k not in out:
            out.add(k)
            stack.extend(shown_in.get(k, ()))
    return out


def contains(p, outer_id, inner_id):
    """Whether compound / timeline outer_id shows inner_id (at any depth), or is it."""
    if outer_id == inner_id:
        return True
    stack, seen = [outer_id], set()
    while stack:
        k = stack.pop()
        if k in seen:
            continue
        seen.add(k)
        for t in all_tracks(content(p, k)["tracks"], inline=False):
            for c in t["clips"]:
                if ref_of(c):
                    if ref_of(c) == inner_id:
                        return True
                    stack.append(ref_of(c))
    return False
