"""RAW photos (相機 RAW 檔: .dng, .cr2 / .cr3, .nef, .arw, .raf, .orf, .rw2 ...): developed by LibRaw (rawpy) into an 8-bit PNG that
the rest of the program reads as any picture; the clip keeps where the RAW file is and how it was developed, so 沖洗 again
(another white balance, exposure...) makes a new PNG from the RAW, never from the picture made before.

    clip["media"] = {"path": <the developed PNG>, "width", "height",
                     "raw": {"source": <the RAW file>, "settings": {...SETTINGS}}}

The PNGs go in the project's folder (RAW/, beside Media: a project moved to another computer, or opened where rawpy is not - an
Android tablet - still shows them); their names say which RAW file and which settings (a hash), so the same development is made
once. Without rawpy a RAW file is not offered for import (available()).
"""
import hashlib
import json
import os

import numpy as np

from .i18n import tr

RAW_EXT = {".dng", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf", ".orf", ".rw2", ".pef", ".srw", ".x3f",
           ".3fr", ".iiq", ".erf", ".kdc", ".dcr", ".mos", ".mrw", ".rwl"}
FOLDER = "RAW"
PNG_QUALITY = 80                  # (Qt's PNG quality: 80 is zlib level 2 - 0.6 s and 22 MB for 12 megapixels; 30 took 4.6 s for 19 MB)
WB = ("相機", "自動")
HIGHLIGHTS = ("裁切", "混合", "重建")             # LibRaw's highlight modes 0, 2, 5 (重建: rebuilt from the channels not clipped)
DEFAULT = {"wb": "相機", "warmth": 0.0, "tint": 0.0, "exposure": 0.0, "highlights": "混合", "denoise": 0}
LIMITS = {"warmth": (-100.0, 100.0), "tint": (-100.0, 100.0), "exposure": (-4.0, 4.0), "denoise": (0, 3)}


class RawError(ValueError):
    pass


def is_raw(path):
    return os.path.splitext(str(path))[1].lower() in RAW_EXT


def available():
    try:
        import rawpy  # noqa: F401
    except ImportError:
        return False
    return True


def missing_text():
    """Why RAW files cannot be read here (available() is False)."""
    import sys
    if sys.platform == "android":
        return tr("Android 版還讀不了 RAW 檔（在電腦上沖洗過的專案可以照常開啟）")
    return tr("沒有安裝 rawpy，讀不了 RAW 檔")


def clean(settings):
    """settings with every key there, in its range."""
    s = dict(DEFAULT)
    s.update({k: v for k, v in (settings or {}).items() if k in DEFAULT})
    if s["wb"] not in WB:
        s["wb"] = DEFAULT["wb"]
    if s["highlights"] not in HIGHLIGHTS:
        s["highlights"] = DEFAULT["highlights"]
    for k, (lo, hi) in LIMITS.items():
        s[k] = min(hi, max(lo, float(s[k])))
    s["denoise"] = int(round(s["denoise"]))
    return s


def key(source, settings):
    """A short name for this development of this RAW file (its path, size, time of change and the settings)."""
    try:
        st = os.stat(source)
        stamp = (st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = (0, 0)
    text = json.dumps([os.path.abspath(source), stamp, clean(settings)], sort_keys=True)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def developed_path(folder, source, settings):
    stem = os.path.splitext(os.path.basename(source))[0]
    return os.path.join(folder, FOLDER, f"{stem}_{key(source, settings)}.png").replace("\\", "/")


def _multipliers(raw, s):
    """The white balance multipliers (R, G, B, G2) of the settings: the camera's or LibRaw's automatic one, warmer / cooler
    (red against blue) and greener / more magenta (green against both) by warmth and tint."""
    if s["wb"] == "相機":
        m = [float(x) for x in raw.camera_whitebalance]
        if not any(m[:3]) or m[0] <= 0:                 # (a file without the camera's: daylight's)
            m = [float(x) for x in raw.daylight_whitebalance]
    else:
        return None
    if m[3] == 0:
        m[3] = m[1]
    warm = 2.0 ** (s["warmth"] / 100.0)                # (±100: twice / half as warm)
    tint = 2.0 ** (-s["tint"] / 200.0)
    return [m[0] * warm, m[1] * tint, m[2] / warm, m[3] * tint]


def develop(source, settings, half=False):
    """The RAW file developed with the settings: an H x W x 3 uint8 array (sRGB, as LibRaw makes it), or RawError. 8 bits: the
    program draws every picture at 8 bits a channel, and a 16-bit PNG took ten times as long to write (3 s for 12 megapixels,
    its noise does not compress) and three times as long to read, for nothing seen."""
    try:
        import rawpy
    except ImportError as exc:
        raise RawError(missing_text()) from exc
    s = clean(settings)
    try:
        with rawpy.imread(source) as raw:
            mult = _multipliers(raw, s)
            kw = dict(output_bps=8, no_auto_bright=True, bright=2.0 ** s["exposure"], half_size=half,
                      highlight_mode={"裁切": 0, "混合": 2, "重建": 5}[s["highlights"]],
                      median_filter_passes=s["denoise"], output_color=rawpy.ColorSpace.sRGB)
            if mult is None:
                kw["use_auto_wb"] = True
            else:
                kw["user_wb"] = mult
            if s["denoise"]:
                kw["fbdd_noise_reduction"] = rawpy.FBDDNoiseReductionMode.Light if s["denoise"] < 3 else rawpy.FBDDNoiseReductionMode.Full
            if s["wb"] == "自動" and (s["warmth"] or s["tint"]):    # (自動 then warmer / greener: LibRaw's own numbers, moved)
                kw.pop("use_auto_wb")
                kw["user_wb"] = _auto_moved(raw, s)
            return raw.postprocess(**kw)
    except (rawpy.LibRawError, OSError) as exc:
        raise RawError(tr("讀不到這個 RAW 檔：{exc}").format(exc=exc)) from exc


def _auto_moved(raw, s):
    """LibRaw's automatic white balance (grey world on a small development), moved by warmth and tint."""
    import rawpy
    small = raw.postprocess(half_size=True, use_auto_wb=False, user_wb=[1.0, 1.0, 1.0, 1.0], output_bps=16, no_auto_bright=True,
                            output_color=rawpy.ColorSpace.raw, gamma=(1, 1))
    mean = small.reshape(-1, 3).astype(np.float64).mean(0) + 1e-6
    m = [mean[1] / mean[0], 1.0, mean[1] / mean[2]]
    warm = 2.0 ** (s["warmth"] / 100.0)
    tint = 2.0 ** (-s["tint"] / 200.0)
    return [m[0] * warm, tint, m[2] / warm, tint]


def to_qimage(arr):
    """An H x W x 3 uint8 (or uint16) array as a QImage."""
    from PySide6.QtGui import QImage
    h, w = arr.shape[:2]
    if arr.dtype == np.uint16:
        rgba = np.empty((h, w, 4), np.uint16)
        rgba[..., :3] = arr
        rgba[..., 3] = 65535
        return QImage(rgba.data, w, h, w * 8, QImage.Format_RGBX64).copy()
    a = np.ascontiguousarray(arr, np.uint8)
    return QImage(a.data, w, h, w * 3, QImage.Format_RGB888).copy()


def write(source, settings, folder):
    """Develop the RAW file into folder/RAW/ (unless it is there already): (path of the PNG, width, height)."""
    dest = developed_path(folder, source, settings)
    if os.path.isfile(dest):
        from PySide6.QtGui import QImageReader
        size = QImageReader(dest).size()
        if size.width() > 0:
            return dest, size.width(), size.height()
    arr = develop(source, settings)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    img = to_qimage(arr)
    tmp = dest + ".tmp.png"
    if not img.save(tmp, "PNG", PNG_QUALITY):
        raise RawError(tr("存不了沖洗好的圖片：{path}").format(path=dest))
    os.replace(tmp, dest)
    return dest, img.width(), img.height()


def media_of(source, settings, folder):
    """What a clip's (or a library item's) media says of a RAW file developed so: {"path", "width", "height", "raw"}."""
    path, w, h = write(source, settings, folder)
    return {"path": path, "width": w, "height": h, "raw": {"source": os.path.abspath(source).replace("\\", "/"), "settings": clean(settings)}}


def set_raw(level, clip_id, media):
    """Edit: the clip shows its RAW file developed anew (media: media_of's). Its size on the canvas stays as it was when the
    picture's size is the same (a development never changes it, except half / full)."""
    from . import edit
    _, c = edit.find(level, clip_id)
    if not (c.get("media") or {}).get("raw"):
        raise edit.EditError(tr("這個片段不是 RAW 檔"))
    c["media"].update(media)
    return c


def to_redevelop(proj):
    """[(developed picture that is not there, its RAW file, settings)] of the project's clips and library items whose picture
    is gone (a project moved without its RAW/ folder, the folder deleted) while the RAW file it came from is still there - what
    opening the project develops again by itself. Each picture once."""
    from . import library, project
    out, seen = [], set()

    def see(path, info):
        if not path or not info or path in seen:
            return
        seen.add(path)
        src = info.get("source")
        if not os.path.exists(path) and src and os.path.isfile(src):
            out.append((path, src, clean(info.get("settings"))))
    for c in project.all_clips(proj):
        m = c.get("media") or {}
        see(m.get("path"), m.get("raw"))
    for it in library.lib(proj).get("items", []):
        see(it.get("path"), it.get("raw"))
    return out


WORKERS = max(1, min(4, (os.cpu_count() or 2) // 2))     # photos developed at once (LibRaw and the PNG writer let go of Python's
#                                                           lock: two at a time on a 2 GHz laptop were twice as fast)


def write_many(jobs, folder, progress=None):
    """media_of for every (RAW file, settings) of jobs, WORKERS at a time: [media or the exception it raised], in order."""
    from concurrent.futures import ThreadPoolExecutor

    def one(job):
        try:
            return media_of(job[0], job[1], folder)
        except (RawError, OSError) as exc:
            return exc
    out = [None] * len(jobs)
    with ThreadPoolExecutor(WORKERS) as ex:
        for i, got in enumerate(ex.map(one, jobs)):
            out[i] = got
            if progress:
                progress((i + 1) / len(jobs))
    return out


def redevelop(jobs, folder, progress=None):
    """Develop again what to_redevelop found, into folder/RAW/: {old picture: new picture} (what could not be made is left
    out)."""
    got = write_many([(src, settings) for _old, src, settings in jobs], folder, progress)
    return {old: m["path"] for (old, _s, _t), m in zip(jobs, got) if isinstance(m, dict)}
