"""Export through the live renderer (the same picture as the preview), for projects with filters.

The MLT export (build.py) cannot run GLSL filters, blend modes, keyframed mask shapes /
inverts or static clips, so a project that uses any of them is rendered here:
every frame is drawn by render.Renderer (filters run on the GPU), piped to ffmpeg together
with the mixed sound (audiomix.Mixer, as in the preview). Runs on a worker thread; a thread
of its own hands the drawn frames to ffmpeg, so the next frame is drawn meanwhile.

Every export format but MP4 / H.264 comes here too (formats.py): HEVC, ProRes, transparent
MOVs, WebM, GIF, picture sequences, sound alone; and the stems: each track's sound in a
file of its own, or as one more sound stream of the video.
"""
import concurrent.futures
import contextlib
import errno
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import wave

from PySide6.QtGui import QImage

from . import assets, audiomix, components, crashreport, curves, dsp, formats, glrender, gpu, impulse, layoutrun, mltlib, project, render, scrub, soundfx, soundmeter, startsahead, stillspans, sysmem, textnodes, textvars, thumbnail, transitions, unread, upright, videoreader, workspace
from .build import find_ffmpeg
from .i18n import tr

US = 1_000_000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _blend_or_mask_keys(c):
    """Whether a clip has a blend mode, a mask whose shape, invert or switch has keyframes, or a flip that has (a
    keyframed font MLT can do: build.py renders such a text frame by frame)."""
    if curves.is_animated(c.get("blend")) or c.get("blend", "normal") != "normal":
        return True
    m = c.get("mask") or {}
    if any(curves.is_animated((c.get("transform") or {}).get(k)) for k in ("flip_h", "flip_v")):
        return True
    return any(curves.is_animated(m.get(k)) for k in ("kind", "invert", "enabled")) or m.get("kind") in ("compound", "image", "video", "track", "path")


ANSWER_S = 10.0                  # a file that ffprobe says nothing of for so long is not waited for (searched)


def searched(files, tick=None):
    """Whether a video whose container has no list of its key frames (framecount.unlisted: MPEG-TS, MPEG-PS) is seen in an export that needs
    files, its unread.uses(): MLT goes to a later key frame than it is asked for in such a file, or shows it a frame late. Also where a file
    does not answer: the pictures made here are right whatever it is, once it does (unread.unreadable asks again). (One that is broken answers, and is none.)
    What the preview has not shown is asked of ffprobe: not on the window's thread. tick(done, how many): asked all the while; what it raises
    ends the asking."""
    paths = list(dict.fromkeys(u.path for u in files if u.picture and u.kind == "video"))
    pool = concurrent.futures.ThreadPoolExecutor(8, "what kind of file")
    try:
        jobs = [(p, pool.submit(videoreader.reask, p)) for p in paths]
        for i, (path, job) in enumerate(jobs):               # (those before it are done, so it has begun)
            end = time.monotonic() + ANSWER_S
            while tick is not None and tick(i, len(jobs)) or not concurrent.futures.wait([job], 0.2).done and time.monotonic() < end:
                pass
            if not job.done() or videoreader.unanswered(path):
                print(f"kiasecut: ffprobe does not answer, so this export is not made by MLT: {path}", file=sys.stderr)
                return True
            if (job.result() or {}).get("unlisted"):
                return True
        return False
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def needs_renderer(proj, frames=None):
    """Whether the project needs this export rather than MLT's: for what is in it (beyond_mlt), or a .ts or .mpg video seen in it (searched, which
    can take its time). frames: (fps, first, last) of what is exported, else all of it."""
    if beyond_mlt(proj):
        return True
    fps, first, last = frames or (float(proj["fps"]), 0, max(0, round(project.end_us(proj["tracks"]) * proj["fps"] / US) - 1))
    return searched(unread.uses(proj, fps, first, last, heard=False))


def beyond_mlt(proj):
    """Whether something in the project cannot be made by MLT, whatever its files are: a clip has an effect, is a
    filter clip or a static clip, has a blend mode, a keyframed mask shape / invert or a
    compound mask, a speed or a frozen frame, is a group, is a text with a mask (build.py fits a
    text's picture in its own way), or is a built-in asset with keyframes or an outline
    reaching out of its frame or 0 wide or high (MLT divides by its size), or a component's clip with values of its own (MLT would show
    the component's), or has rounded corners (圓角), or is 只當遮罩 (MLT would draw it). Also when
    files are missing (proj["missing"]): only this one draws the picture that stands for them."""
    if proj.get("missing") or stillspans.shows_clock(proj):      # (the clock runs on from when the export began: _pictures)
        return True
    if soundfx.used(proj):                      # processed sound: only audiomix makes it
        return True
    if transitions.used(proj):                  # 轉場: MLT would show plain cuts
        return True
    return any(c["type"] == "filter" or c.get("effects") or c.get("matte_only") or project.is_static(c) or _blend_or_mask_keys(c)
               or ((c.get("params") or c.get("places") or components.has_exprs(c.get("compound")))
                   and components.of_clip(c) is not None)
               or layoutrun.component_runs(c)               # (自動排版 that moves by itself)
               or project.speed(c) != 1.0 or c.get("speed_curve") or c.get("frame_interp") or project.frozen(c) is not None or project.is_group(c)
               or project.has_corners(c) or c.get("expr") or c.get("links") or c.get("viz") or c.get("obs")
               or (c["type"] == "image" and upright.as_stored(c.get("media") or {}))       # (MLT turns a photo itself)
               or (upright.has_media(c) and not upright.mlt_can(c["media"]["path"], c["media"].get("turn"), c["type"] == "video"))     # (... or cannot)
               or (c["type"] == "text" and (project.active_mask(c) or textnodes.is_on(c["text"])))     # (文字節點: every frame the preview's own)
               or (c.get("asset") and 0 in assets.size_at(c["asset"], 0))
               or assets.animated(c.get("asset")) or (c.get("asset") and (assets.overflow(assets.at(c["asset"], 0)) or assets.fade_distance(assets.at(c["asset"], 0))))
               for c in project.all_clips(proj))


def uses_mlt(spec):
    """Whether an export with these advanced settings (export()'s spec) can go through MLT:
    MP4 / H.264 with the mixed sound, no transparency, no extra sound streams - and there is
    MLT (mltlib.ENABLED). Stem files are written next to it by stems()."""
    return (mltlib.ENABLED and spec.get("format", formats.DEFAULT) == "mp4_h264" and spec.get("audio", True)
            and not spec.get("alpha") and not spec.get("multitrack"))


def has(proj, spec):
    """(whether an export of proj with these settings (export()'s spec) draws anything, whether it reads any sound - to be heard or to be
    followed)."""
    fmt = formats.get(spec.get("format", formats.DEFAULT))
    sound = fmt.audio and (spec.get("audio", True) or not fmt.has_video or spec.get("multitrack"))
    return bool(fmt.has_video), bool(sound or spec.get("stems") or soundmeter.wanted(proj))


# -- sound ------------------------------------------------------------------------------------------
def _sound(mix, view, path, fps, first, last, cancelled, only=None, on_progress=None):
    """Write frames first..last of the view's sound (only: one track's alone) to a WAV file."""
    mix.set_view(view, only)
    while mix.thread is not None and mix.thread.is_alive():       # decode every source first
        mix.thread.join(0.2)
        if cancelled():
            raise RuntimeError(tr("已取消"))
    total = last - first + 1
    with wave.open(path, "wb") as wf:
        wf.setnchannels(audiomix.CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(audiomix.RATE)
        for i, f in enumerate(range(first, last + 1)):
            wf.writeframes(mix.mix(f, fps))
            if i % 50 == 0:
                if cancelled():
                    raise RuntimeError(tr("已取消"))
                if on_progress:
                    on_progress((i + 1) / total)


def _unheard(mix, view, fps, first, last, unseen=()):
    """What an export says of the files whose sound mix could not read, of those that frames first..last use: not of one that it goes on without
    (unread.do_without: that was told), nor of one whose picture could not be read either (unseen: what _pictures says)."""
    needed = unread.uses(view, fps, first, last) if mix.unheard or impulse.unread else ()
    used = {u.path for u in needed if u.path in mix.unheard or (u.role == "impulse" and u.path in impulse.unread)}
    return [tr("讀不到聲音：{v}").format(v=os.path.basename(p)) for p in sorted(used) if not any(e.startswith(_no_picture(p)) for e in unseen)]


def _no_picture(path):
    return tr("讀不到畫面：{v}").format(v=os.path.basename(path))


def _drawn_wrong(renderer, unseen, view, fps, first, last):
    """What an export says went wrong with its pictures: the files that could not be read when they were to be drawn (unread.unreadable found
    nothing wrong with them before it began), and from when to when, then the clips the renderer could not draw for another reason. Nothing of a
    file it goes on without. unseen: {file: [first, last frame it was asked for in vain]}."""
    told = view.get("unread") or ()
    if unseen:
        for u in unread.uses(view, fps, first, last):                # (a picture is kept once it is drawn, and not asked for at every frame)
            if u.path in unseen and u.kind != "video":
                unseen[u.path][1] = max(unseen[u.path][1], u.end - 1)
    return [_no_picture(p) + tr("（{a} – {b} 秒）").format(a=f"{a / fps:.2f}", b=f"{(b + 1) / fps:.2f}") for p, (a, b) in sorted(unseen.items())
            if p not in told] + sorted(set(renderer.errors))[:5]


def _safe(name):
    """A name Windows accepts as a file name."""
    return "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name).strip(" .") or "track"


def track_names(tracks):
    """A file name for each stem track: its place among them and its name."""
    return [f"{n + 1:02d} {_safe(track.get('name') or track['kind'])}" for n, track in enumerate(tracks)]


def stems_dir(out):
    """The folder the stem files of the export out go to, next to it."""
    return os.path.splitext(out)[0] + " - 分軌"


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(tr("ffmpeg：{v}").format(v=r.stderr.decode(errors='replace').strip()[-400:]))


def _stem_wavs(mix, view, cache, fps, first, last, cancelled):
    """[(name, WAV path)]: the sound of each track heard in the mix."""
    tracks = audiomix.stem_tracks(view)
    wavs = []
    for name, track in zip(track_names(tracks), tracks):
        wav = os.path.join(cache, f"export-stem-{len(wavs)}.wav")
        wavs.append((name, wav))
        _sound(mix, view, wav, fps, first, last, cancelled, only=track)
    return wavs


def _encode_stems(wavs, out, ext):
    """The stem WAVs [(name, path)] as ext files in out's stems folder; their paths."""
    folder = stems_dir(out)
    os.makedirs(folder, exist_ok=True)
    done = []
    for name, wav in wavs:
        dst = os.path.join(folder, f"{name}.{ext}")
        _run([find_ffmpeg(), "-y", "-v", "error", "-i", wav, *formats.audio_args(formats.stem_codec(ext)), dst])
        done.append(dst)
    return done


def _remove(paths):
    for p in paths:
        try:
            os.remove(p)
        except OSError:
            pass


STAGE_WAIT_S = 2.0         # how long a file somebody still has open (a virus scanner, say) is waited for


def remove_stage(folder):
    """Remove folder, the one an export made to write its file in. What cannot be removed does not fail the export, but is
    told: on stderr and in a crash report (crashreport.py). True: it is gone."""
    end = time.monotonic() + STAGE_WAIT_S
    while True:
        try:
            shutil.rmtree(folder)
            return True
        except OSError as exc:
            if not os.path.exists(folder):
                return True
            if time.monotonic() >= end:
                traceback.print_exception(exc)
                crashreport.write_exception("an export's folder that could not be removed", type(exc), exc, exc.__traceback__,
                                            folder)
                return False
        time.sleep(0.05)


def stems(proj, out, fps, first, last, ext, cache_dir=None, cancelled=lambda: False, errors=None):
    """Each sounding track's sound, frames first..last, as an ext file in out's stems folder
    (after an export that went through MLT); their paths. errors: a list that gets what could not be read."""
    view = dict(proj, fps=float(fps))
    cache = cache_dir or os.path.dirname(out)
    os.makedirs(cache, exist_ok=True)
    soundmeter.require(view, cache, cancelled)
    wavs = []
    try:
        mix = audiomix.Mixer(cache)
        wavs = _stem_wavs(mix, view, cache, fps, first, last, cancelled)
        if errors is not None:
            errors += _unheard(mix, view, fps, first, last)
        return _encode_stems(wavs, out, ext)
    finally:
        _remove([w for _, w in wavs])


# -- the export -------------------------------------------------------------------------------------
def export(proj, out, size, fps, first, last, opts, on_progress=None, cache_dir=None, cancelled=lambda: False,
           spec=None, on_stage=None, on_picture=None):
    """Render frames first..last (inclusive, at `fps`) of the project to the file out.
    size: (width, height). opts: crf, preset (as the export dialog gives them).
    spec: the advanced settings {format: a formats.py key, alpha: a transparent background,
    audio: the mixed sound in the file, stems: None or the extension of a file per track,
    multitrack: each track's sound as one more sound stream}; None: MP4 / H.264 with sound.
    on_stage(text): told what the export is doing now (the progress window shows it).
    cancelled(): asked between frames; True stops the export with RuntimeError("已取消").
    on_picture(i, img): every picture as it is drawn (i from 0), on this thread; img goes on to ffmpeg, so it is
    only to be read."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(tr("找不到 ffmpeg"))
    spec = dict({"format": formats.DEFAULT, "audio": True}, **(spec or {}))
    fmt = formats.get(spec["format"])
    # (play_fps: the project's own frames; unwritten: nothing writes into the clips meanwhile, what is worked out of them is kept)
    view = dict(proj, fps=float(fps), play_fps=proj.get("play_fps") or proj.get("fps"), unwritten=True, width=proj["width"], height=proj["height"])
    if (fmt.audio and (spec["audio"] or not fmt.has_video) or spec.get("stems")) and soundfx.used(view) and dsp.error():
        raise RuntimeError(tr("這個專案用了聲音效果，但聲音效果函式庫無法使用，匯出的聲音會不對。\n{v}").format(v=dsp.error()))
    cache = cache_dir or os.path.dirname(out)
    os.makedirs(cache, exist_ok=True)
    t0 = time.time()
    progress = on_progress or (lambda p: None)
    stage = on_stage or (lambda s: None)
    if soundmeter.wanted(view):
        stage(tr("分析聲音"))
        soundmeter.require(view, cache, cancelled, allow_errors=bool(spec.get("allow_errors")))

    mix = audiomix.Mixer(cache)
    wav, stem_wavs, temps = None, [], []
    try:
        if fmt.audio and (spec["audio"] or not fmt.has_video):
            wav = os.path.join(cache, "export-sound.wav")
            temps.append(wav)
            stage(tr("混音", "stage"))
            _sound(mix, view, wav, fps, first, last, cancelled, on_progress=None if fmt.has_video else progress)
        multitrack = bool(spec.get("multitrack")) and fmt.multitrack
        if spec.get("stems") or multitrack:
            stage(tr("各軌道的聲音"))
            stem_wavs = _stem_wavs(mix, view, cache, fps, first, last, cancelled)
            temps += [w for _, w in stem_wavs]
        if fmt.has_video:
            sounds = ([("混音", wav)] if wav else []) + (stem_wavs if multitrack else [])
            card = formats.on_card(fmt, size)

            def encode(on_card):
                stage(tr("繪製與編碼畫面") if on_card or not card else tr("顯示卡編碼失敗，改用 {encoder} 重新編碼").format(encoder=formats.encoder_name(fmt, size, False)))
                return _pictures(view, out, fmt, bool(spec.get("alpha")) and fmt.can_alpha, size, fps, first, last,
                                 opts, sounds, progress, cancelled, os.path.join(cache, "export-profile.log"), cache,
                                 on_picture, on_card)
            errors, on_card = gpu.card_first(card, encode, lambda exc: isinstance(exc, NotEncoded) and formats.on_cpu(fmt) and not _full(exc, out),
                                             made=lambda: os.path.isfile(out) and os.path.getsize(out) > 0)
            encoder = formats.encoder_name(fmt, size, on_card)
        else:
            stage(tr("編碼聲音"))
            _run([ffmpeg, "-y", "-v", "error", "-i", wav, *formats.audio_args(fmt.audio), out])
            errors, encoder = [], formats.encoder_name(fmt, size)
        if spec.get("stems"):
            stage(tr("分軌音檔"))
        files = _encode_stems(stem_wavs, out, spec["stems"]) if spec.get("stems") else []
    finally:
        _remove(temps)
    errors = _unheard(mix, view, fps, first, last, errors) + errors
    return {"done": sequence_dir(out) if fmt.kind == "sequence" else out, "elapsed": time.time() - t0,
            "errors": errors, "encoder": encoder, "stems": files}


# 截取並匯出當下幀: one frame as a picture file
STILL_FORMATS = (("PNG", ".png", True), ("JPEG", ".jpg", False), ("WebP", ".webp", True),
                 ("TIFF", ".tif", True), ("BMP", ".bmp", False))      # (name, extension, can be transparent)


SVG = ".svg"               # (beside STILL_FORMATS: not a picture but a drawing - svg_still)


def svg_still(view, t_us, out, scale=1.0, outlines=True, background=None, cache_dir=None, strict=False):
    """Save the moment t_us of a project-like view to out as an SVG (svgout.py): its shapes and texts stay vectors, what cannot is a
    picture in it, scale times the size it has on the canvas. outlines: the texts as outlines, else words. Returns (the clips the
    renderer could not draw, [(clip name, why)] of what became a picture). strict: as still()'s."""
    from . import svgout
    size = max(1, round(view["width"] * scale)), max(1, round(view["height"] * scale))
    with _still_renderer(view, size, out, cache_dir) as renderer, upright.must_read() if strict else contextlib.nullcontext():
        text, notes = svgout.svg_text(view, t_us, scale, renderer, outlines, background)
        svgout.write(out, text)
        return _not_drawn(renderer, view), notes


@contextlib.contextmanager
def _still_renderer(view, size, out, cache_dir):
    """A renderer for one picture of view, size (w, h) big, with the video pictures it needs; closed at the end."""
    video = _Video(view["fps"], *size)
    if soundmeter.wanted(view):
        soundmeter.require(view, cache_dir or os.path.dirname(os.path.abspath(out)))
    renderer = glrender.make(video) if gpu.enabled else render.Renderer(video)
    renderer.cache_dir = cache_dir
    try:
        yield renderer
    finally:
        video.close()
        renderer.close()


def _not_drawn(renderer, view):
    return list(renderer.errors) + [_no_picture(p) for p in sorted(renderer.unread.difference(view.get("unread") or ()))]


def still(view, t_us, size, out, alpha=True, background=None, quality=92, cache_dir=None, strict=False):
    """Draw the moment t_us of a project-like view at size (w, h) and save it to out (its
    extension picks the format): on a transparent background with alpha (where the format
    keeps it), else on background (a QColor, black when None). The clips the renderer could
    not draw are returned. strict: a clip that needs a file that cannot be read is empty (upright.must_read), as in a video export."""
    from PySide6.QtGui import QColor, QPainter
    W, H = size
    with _still_renderer(view, size, out, cache_dir) as renderer, upright.must_read() if strict else contextlib.nullcontext():
        img = renderer.render(view, round(t_us * view["fps"] / US), W, H, alpha=True)
    ext = os.path.splitext(out)[1].lower()
    keeps = next((a for _n, e, a in STILL_FORMATS if e == ext or (ext == ".jpeg" and e == ".jpg")), False)
    if not (alpha and keeps):
        flat = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        flat.fill(background if background is not None else QColor("black"))
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        img = flat
    if not img.save(out, None, quality):
        raise RuntimeError(tr("無法寫入 {out}").format(out=out))
    return _not_drawn(renderer, view)


# 批量匯出靜態片段: each one's picture as a file of its own
def static_view(proj, comp, clip=None):
    """(view, t_us) for still(): the picture of static compound comp on its own canvas - as clip, which shows it, has it
    (its component values; with 讀取時間, its first moment) - without the clip's own transform, effects or mask."""
    shown, t = comp, 0
    if clip is not None:
        shown = components.content(clip, 0, clip.get("duration_us"))
        if (clip.get("camera") or {}).get("on"):
            shown = dict(shown, camera=clip["camera"])
        if project.static_live(clip):
            t = project.source_time(clip, 0)
    view = thumbnail.compound_view(proj, shown)           # (a copy of its own: editing may go on while it is drawn)
    view["editing"] = False                               # (an export: a node effect's 預覽 pick does not count)
    view["duration_us"] = max(view["duration_us"], int(t) + US)
    return view, t


def still_names(names):
    """A file name (no extension) for each of names: made safe, and numbered where two would be one file."""
    out, used = [], set()
    for name in names:
        base = workspace.safe_name(name, tr("靜態片段"))[:120].rstrip(". ")
        pick, k = base, 2
        while pick.lower() in used:
            pick, k = f"{base} {k}", k + 1
        used.add(pick.lower())
        out.append(pick)
    return out


def sequence_dir(out):
    """The folder a picture sequence export out is written to."""
    return os.path.splitext(out)[0]


def sequence_names(out, count):
    """The names of the count pictures a picture sequence export out writes there (as _pictures has ffmpeg number them)."""
    stem = os.path.basename(sequence_dir(out))
    return [f"{stem}_{i:05d}.png" for i in range(count)]


def is_sequence_name(out, name):
    """Whether name is one a picture sequence export out can write there, however long it is."""
    stem = os.path.basename(sequence_dir(out))
    return re.fullmatch(re.escape(os.path.normcase(stem)) + r"_\d{5,}\.png", os.path.normcase(name)) is not None


def _profile(renderer, readers, log, i, spent, waited):
    """One line of the export's profile log (every PROFILE_EVERY frames): how long drawing a
    frame took lately, how long it waited for ffmpeg, the memory in use and what the renderer's
    caches hold - to see what grows when an export slows down."""
    gl = getattr(renderer, "gl", None)
    parts = [f"frame {i}", f"draw {spent / PROFILE_EVERY * 1000:.0f} ms", f"wait {waited / PROFILE_EVERY * 1000:.0f} ms",
             f"memory {sysmem.gb(sysmem.used() or 0)}", f"images {len(renderer.images)}", f"texts {len(renderer.texts)}"
             f" ({renderer.text_bytes >> 20} MB)", f"stills {len(renderer.stills)}", f"streams {len(readers.streams)}"]
    if gl is not None:
        parts += [f"textures {len(gl.textures)} ({gl.tex_bytes >> 20} MB)",
                  f"layers {sum(len(v) for v in gl.free.values())} ({gl.free_bytes >> 20} MB)",
                  f"gl stills {len(renderer.gl_stills)}", f"graph pictures {len(renderer.graph_cache.items)} ({renderer.graph_cache.bytes >> 20} MB)"]
    try:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(", ".join(parts) + "\n")
    except OSError:
        pass


PROFILE_EVERY = 250


APART_S = (1.0, 32.0)       # (_Video) a file with no picture anywhere is tried again this much further on, then twice as far each time, up to this


class _Video:
    """The video pictures of a renderer of its own: video(path, us, w, h), streamed (videoreader.py), else one by one
    from an engine of its own (where there is one: mltlib.ENABLED). fps: the view's; W, H: the size drawn at."""

    def __init__(self, fps, W, H):
        self.fps = fps
        self.cap_w, self.cap_h = max(W, 3840), max(H, 2160)      # (the engine sends pictures at their own size)
        self.readers = videoreader.Readers()
        self.engine = None
        self.some = {}                                           # path -> whether the file has any picture at all, of those that gave none somewhere
        self.over = {}                                           # path -> a source time known to be after its last picture
        self.none = {}                                           # path -> (from, to): source times it is not asked for again

    def __call__(self, path, us, w, h):
        lo, hi = self.none.get(path, (0, 0))
        img = self.readers.get(path, us, w, h) if not lo <= us < hi else None
        if img is not None:
            return img
        # (an export's streams try from the place asked for, from the file's last picture and from its last key frame. When none of them gives a
        # picture MLT's reader is asked - but that gives a grey chequered one for what cannot be read, and says nothing: only past the end of a
        # file that has pictures is it still the one that is shown)
        strict = self.readers.lean or (upright.strict() and not self.streams(path, us, w, h))
        if not mltlib.ENABLED or (strict and not self.past_end(path, us, w, h)):
            raise upright.NotRead(path, tr("讀不到影片畫面：{v}").format(v=os.path.basename(upright.path_of(path))))
        if self.engine is None:
            from .client import EngineClient
            self.engine = EngineClient(self.cap_w, self.cap_h)
        k = min(1.0, (self.cap_w * self.cap_h / max(1, w * h)) ** 0.5)       # never more than the shared buffer holds
        px, rw, rh = self.engine.media_frame(path, us, self.fps, max(1, int(w * k)), max(1, int(h * k)))
        return QImage(px, rw, rh, rw * 4, QImage.Format_RGBA8888).copy()

    def past_end(self, path, us, w, h):
        """Whether the file has pictures, and time us is after the last of them. One that has none (decoded from its beginning until one comes) is
        left alone for a while from us on: every frame of its clip would try it three times over."""
        if path not in self.some:
            self.some[path] = self.streams(path, 0, w, h)
        if not self.some[path]:
            lo, hi = self.none.get(path, (0, 0))
            if not lo <= us < hi:
                self.none[path] = (us, us + min(max(APART_S[0] * US, 2 * (hi - lo)), APART_S[1] * US))
            return False
        inf = videoreader.info(path)
        if us < self.over.get(path, math.inf) and inf is not None and scrub.over(upright.path_of(path), us, inf.get("start", 0)):
            self.over[path] = us
        return us >= self.over.get(path, math.inf)

    def streams(self, path, us, w, h):
        """Whether an export would get a picture there. (A single picture is MLT's where there is MLT, as ever.)"""
        readers = videoreader.Readers()
        readers.lean = True
        try:
            return readers.get(path, us, w, h) is not None
        finally:
            readers.close()

    def close(self):
        self.readers.close()
        if self.engine is not None:
            self.engine.close()


PICTURE_W = 960             # the width of the picture shown of an export that hands none over (SidePicture)


class SidePicture:
    """The picture of the frame an export has reached, for one that hands no pictures over (MLT's): drawn again, small,
    by a renderer of its own on a thread of its own, every `every` seconds (about 7 % more time at 1 s on a plain
    1080p project).

    frame(): the frame (of the export's rate, in the project) it is at now; wanted(): whether a picture is wanted
    (not while the preview is locked - unlocked, the next one comes at once); show(frame, img): called on that
    thread. A picture that cannot be drawn is left out: the export goes on."""
    POLL_S = 0.1

    def __init__(self, proj, size, fps, frame, wanted, show, cache_dir=None, every=1.0):
        W, H = size
        w = min(PICTURE_W, W)
        self.size = (max(2, w), max(2, round(w * H / W)))
        self.view = dict(json.loads(json.dumps(proj)), fps=float(fps))      # (a copy: the export reads its own on its thread)
        self.frame, self.wanted, self.show, self.cache_dir, self.every = frame, wanted, show, cache_dir, every
        self.errors = []
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="export picture", daemon=True)
        self.thread.start()

    def _run(self):
        video = renderer = None
        at, drawn = None, None
        try:
            video = _Video(self.view["fps"], *self.size)
            renderer = glrender.make(video) if gpu.enabled else render.Renderer(video)
            renderer.cache_dir = self.cache_dir
            while not self._stop.is_set():
                f = self.frame()
                if self.wanted() and f != drawn and (at is None or time.monotonic() - at >= self.every):
                    at, drawn = time.monotonic(), f
                    video.readers.next_frame()
                    img = renderer.render(self.view, f, *self.size)
                    renderer.errors.clear()
                    if not self._stop.is_set():
                        self.show(f, img)
                self._stop.wait(self.POLL_S)
        except Exception as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            if video is not None:
                video.close()
            if renderer is not None:
                renderer.close()

    def stop(self):
        """No more pictures; waits for the one being drawn."""
        self._stop.set()
        self.thread.join(20)


class NotEncoded(RuntimeError):
    """ffmpeg did not make the file of the pictures it was given."""


FULL_BYTES = 1 << 20       # a disk with less than this left is full


def _full(exc, out):
    """Whether ffmpeg failed because there was no room for the file out: another encoder has none either."""
    if os.strerror(errno.ENOSPC) in str(exc) or "No space left on device" in str(exc):
        return True
    try:
        return shutil.disk_usage(os.path.dirname(out) or ".").free < FULL_BYTES
    except OSError:
        return False


def _pictures(view, out, fmt, alpha, size, fps, first, last, opts, sounds, progress, cancelled, log=None, cache=None,
              on_picture=None, card=True):
    """Draw frames first..last and pipe them to ffmpeg with the sound streams sounds
    [(title, WAV path)], encoded as fmt (card False: not by the card); the clips the renderer could not draw."""
    W, H = size
    total = last - first + 1
    video = _Video(fps, W, H)
    readers = video.readers                  # an export reads every video front to back: streamed
    renderer = glrender.make(video) if gpu.enabled else render.Renderer(video)
    renderer.cache_dir = cache                     # (the sound an Audio Visualizer looks at)
    readers.lean, readers.yuv = True, glrender.draws_yuv(renderer)
    renderer.video_shown = readers.showing
    starts = startsahead.StartsAhead()

    inputs, maps = [], [] if fmt.kind == "gif" else ["-map", "0:v"]       # (GIF's filter graph names its output)
    audio = ["-an"]
    if sounds:
        # (no -shortest: the sound is made for these very frames, and at a rate that is not a whole number of samples a frame -
        # 23.976, 29.97 - it ends a few millionths of a second before the last picture does, which then was left out)
        audio = formats.audio_args(fmt.audio)
        for i, (title, path) in enumerate(sounds):
            inputs += ["-i", path]
            maps += ["-map", f"{i + 1}:a"]
            audio += [f"-metadata:s:a:{i}", f"title={title}",            # (MKV / WebM show the title,
                      f"-metadata:s:a:{i}", f"handler_name={title}"]     # MOV / MP4 the handler name)
    target = out
    if fmt.kind == "sequence":
        folder = sequence_dir(out)
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(folder, os.path.basename(folder) + "_%05d.png")
    container = ["-movflags", "+faststart"] if fmt.ext in (".mp4", ".mov") else []
    cmd = [find_ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
           "-r", f"{fps:g}", "-i", "-", *inputs, *maps, *formats.video_args(fmt, opts, (W, H), alpha, card), *audio,
           *container, target]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    frames = queue.Queue(maxsize=3)        # drawn, not yet written (None: no more)
    broke = []                              # why writing stopped (ffmpeg ended)

    def write():
        while (img := frames.get()) is not None:
            if broke:
                continue                    # (taken off the queue, so drawing never waits on it)
            try:
                img = img.convertToFormat(QImage.Format_RGBA8888)       # (straight alpha for ffmpeg)
                proc.stdin.write(img.constBits()[: W * H * 4])
            except Exception as exc:
                broke.append(exc)

    writer = threading.Thread(target=write, name="export frames", daemon=True)
    writer.start()
    spent = waited = 0.0
    clock = time.time()
    unseen = {}                             # (_drawn_wrong)
    try:
        for i, f in enumerate(range(first, last + 1)):
            if cancelled():
                raise RuntimeError(tr("已取消"))
            if broke:
                break                       # (ffmpeg's own message is below)
            t0 = time.time()
            readers.next_frame()
            starts.look(readers, view, f, W / view["width"], renderer.tween, last)
            with textvars.clock_at(clock + i / fps), upright.must_read():          # (系統時間 goes on evenly, however fast it is drawn)
                img = renderer.render(view, f, W, H, alpha=alpha)
            for p in renderer.unread:
                unseen.setdefault(p, [f, f])[1] = f
            renderer.unread.clear()
            if on_picture:
                on_picture(i, img)
            t1 = time.time()
            frames.put(img)
            spent += t1 - t0
            waited += time.time() - t1
            if log and (i + 1) % PROFILE_EVERY == 0:
                _profile(renderer, readers, log, i + 1, spent, waited)
                spent = waited = 0.0
            if i % 2 == 0:
                progress((i + 1) / total)
        frames.put(None)
        writer.join()
        if not broke:
            try:
                proc.stdin.close()
            except OSError as exc:          # (it ended with the last pictures still on their way)
                broke.append(exc)
        err = proc.stderr.read().decode(errors="replace")
        code = proc.wait()
        if code != 0 or broke:
            raise NotEncoded(tr("ffmpeg：{v}").format(v=err.strip()[-400:] or (broke[0] if broke else f"exit code {code}")))
    except Exception:
        proc.kill()
        if writer.is_alive():
            broke.append(None)              # (it lets go of what is left)
            frames.put(None)
            writer.join()
        proc.wait()                         # (kill only asks: until it has ended, Windows lets nobody remove the file it writes)
        raise
    finally:
        proc.stderr.close()
        video.close()
        renderer.close()
    return _drawn_wrong(renderer, unseen, view, fps, first, last)
