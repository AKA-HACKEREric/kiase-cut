"""Project thumbnails, shown by the project manager.

A project has none at first. Two ways to give it one:
  * 檔案 > 把目前畫面設為專案縮圖: the frame the preview shows is saved (save_image);
  * a static compound named _thumbnail (project.thumbnail_compound): its picture - like any
    static compound, its first frame - is drawn into the thumbnail every time the project is
    saved (draw), and it wins over a saved frame. A compound of that name that is
    not static does not count.
The picture is <project name>.thumbnail.png beside the project file (workspace.thumbnail_file).

Both are drawn by the renderer the preview uses (draw; the program has the preview's render thread
do it, player.Worker.queue_side), from a view as the preview is given one. A picture something is
missing from - an effect that failed, a video frame that could not be read - is not saved: the
thumbnail there was stays.

拿掉縮圖 in the project manager deletes the picture; when the project has a _thumbnail compound
it also leaves <project name>.thumbnail.off beside it (workspace.thumbnail_off_file), so saving
does not draw the compound back - 套用縮圖 on the compound (in the editor) takes that away again.
"""
import contextlib
import json
import os
import pickle

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from . import glrender, gpu, pathfollow, project, render, soundmeter, workspace
from .i18n import tr

WIDTH = 480                      # px across: plenty for a card in the manager
DRAW_W = 960                     # drawn this wide (or the canvas's own width, if less) and scaled down: about what the preview draws


class Incomplete(Exception):
    """Something of the picture could not be drawn."""


def save_image(img, path):
    """Save a picture (QImage) as the project file path's thumbnail, WIDTH px across."""
    if img is None or img.isNull():
        raise ValueError(tr("沒有畫面可以存成縮圖"))
    if img.width() > WIDTH:
        img = img.scaledToWidth(WIDTH, Qt.SmoothTransformation)
    out = workspace.thumbnail_file(path)
    part = out + ".tmp"                               # (the manager never reads half a picture)
    try:
        if not img.save(part, "PNG"):
            raise OSError(tr("無法寫入 {out}").format(out=out))
        os.replace(part, out)
    except OSError:
        with contextlib.suppress(OSError):            # (our own half of one: the reason above is what is told)
            os.remove(part)
        raise
    return out


def compound_view(proj, comp):
    """The view of a compound opened on its own, as the preview is given it: a copy of its own."""
    fps = proj.get("fps", 30.0)
    view = {"width": comp["width"], "height": comp["height"], "fps": fps, "play_fps": fps,
            "master_gain": proj.get("master_gain", 1.0),
            "duration_us": max(project.end_us(comp["tracks"]), comp.get("duration_us") or 0, 1),
            "tracks": comp["tracks"], "compounds": proj.get("compounds", {}), "buses": comp.get("buses") or [],
            "master": comp.get("master") or {}, "markers": [], "guides": None, "rack": proj.get("rack") or [],
            "camera": comp.get("camera"), "editing": True}
    view = pickle.loads(pickle.dumps(view, pickle.HIGHEST_PROTOCOL))
    view["meter_generation"] = soundmeter.generation()
    pathfollow.resolve(view)
    return view


def draw_size(view):
    """(w, h) a view's thumbnail is drawn at."""
    w = min(DRAW_W, view["width"])
    return max(2, round(w)), max(2, round(w * view["height"] / view["width"]))


def draw(renderer, view, frame=0, video_frame=None, cache_dir=None):
    """Frame `frame` of a view drawn by renderer (the preview's, or one like it), at draw_size.
    video_frame(path, source_us, w, h): where its video pictures come from, and cache_dir where
    sound is looked up, for this picture only: the renderer is left as it was. Incomplete when
    something could not be drawn."""
    missing = []

    def video(path, us, w, h):
        img = video_frame(path, us, w, h) if video_frame else None
        if img is None:
            missing.append(tr("讀不到影片畫面：{v}").format(v=os.path.basename(path)))
        return img

    kept = renderer.video_frame, renderer.cache_dir, list(renderer.errors)
    renderer.video_frame = video
    renderer.cache_dir = cache_dir or kept[1]
    renderer.errors.clear()
    try:
        img = renderer.render(view, frame, *draw_size(view))
        missing += renderer.errors
    except Exception as exc:
        raise Incomplete(f"{type(exc).__name__}: {exc}") from exc
    finally:
        renderer.video_frame, renderer.cache_dir = kept[0], kept[1]
        renderer.errors[:] = kept[2]
    if missing:
        raise Incomplete(tr("；").join(dict.fromkeys(missing)))
    return img


def wanted(proj, path):
    """What a save is to do about the thumbnail: "compound" (draw the _thumbnail static compound
    into it), "off" (taken away), "not static" (a _thumbnail that does not count), or None
    (nothing to do: a saved frame, if any, stays)."""
    if project.thumbnail_compound(proj) is None:
        named = any(c.get("name") == project.THUMBNAIL for c in proj.get("compounds", {}).values())
        return "not static" if named else None
    return "off" if is_off(path) else "compound"


def update(proj, path, video_frame=None):
    """wanted(), and when that is "compound" the compound drawn here and now into the thumbnail by
    a renderer of its own."""
    what = wanted(proj, path)
    if what == "compound":
        renderer = glrender.make(video_frame) if gpu.enabled else render.Renderer(video_frame)
        try:
            save_image(draw(renderer, compound_view(proj, project.thumbnail_compound(proj)), 0, video_frame), path)
        finally:
            renderer.close()
    return what


def load(path):
    """The thumbnail of a project file as a QImage, or None."""
    f = workspace.thumbnail_file(path)
    if not os.path.exists(f):
        return None
    img = QImage(f)
    return None if img.isNull() else img


def remove(path):
    """Delete the thumbnail; a project with a _thumbnail compound is also marked so that saving
    does not draw it back (until 套用縮圖)."""
    f = workspace.thumbnail_file(path)
    if os.path.exists(f):
        os.remove(f)
    if has_compound(path):
        with open(workspace.thumbnail_off_file(path), "w", encoding="utf-8") as fh:
            fh.write("_thumbnail is not drawn into the thumbnail (套用縮圖 in KiaseCut brings it back)\n")


def is_off(path):
    return bool(path) and os.path.exists(workspace.thumbnail_off_file(path))


def turn_on(path):
    """套用縮圖: the _thumbnail compound is the thumbnail again (draw it with update)."""
    f = workspace.thumbnail_off_file(path)
    if os.path.exists(f):
        os.remove(f)


def has_compound(path):
    """Whether the project file has a _thumbnail static compound (read without loading it all)."""
    try:
        with open(path, encoding="utf-8") as fh:
            comps = json.load(fh).get("compounds") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return project.thumbnail_compound({"compounds": comps}) is not None
