"""OBS 物件: a picture clip that shows a source of OBS as it is at the moment (a camera, a game, a window...):

clip["obs"] = {"uuid", "name"}      which of OBS's sources; its media is an empty file (assets.viz_file), as big as the source is

Only KiaseLive has the pictures (kiaselive/feeds.py): it sets `source` and `sources` here. Anywhere else - KiaseCut, an export - a panel
with the source's name stands in its place. A picture of another shape than the clip's frame is shown whole, in the middle of it."""
import threading

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter

from . import project
from .i18n import tr

# picture(clip["obs"], gl) -> a QImage (the same one until there is another), None: there is none now. For an OpenGL renderer (gl:
# glrender's Gl) it may be one on the graphics card: with a QImage's width(), height() and cacheKey(), and copy_into(gl, texture)
source = None
sources = None                   # () -> [{"uuid", "name", "type", "scene", "width", "height"}]: what OBS has
_panels = {}
_lock = threading.Lock()


def empty():
    """A picture with nothing on it: what `source` gives to leave the place clear."""
    im = QImage(1, 1, QImage.Format_RGBA8888_Premultiplied)
    im.fill(Qt.transparent)
    return im


def panel(name, w, h):
    """What stands for a source that is not there: a dark panel with its name (kept)."""
    k = min(1.0, 960 / max(w, h, 1))
    w, h = max(16, round(w * k)), max(16, round(h * k))
    with _lock:
        im = _panels.get((name, w, h))
        if im is None:
            im = QImage(w, h, QImage.Format_RGBA8888_Premultiplied)
            im.fill(QColor("#23262e"))
            p = QPainter(im)
            p.setRenderHint(QPainter.Antialiasing)
            line = max(1.0, min(w, h) / 90)
            p.setPen(QColor("#5b6270"))
            p.drawRect(QRectF(line, line, w - 2 * line, h - 2 * line))
            font = QFont()
            font.setPixelSize(max(6, round(min(h / 7, w / 12))))
            p.setFont(font)
            p.setPen(QColor("#c4cad6"))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter | Qt.TextWordWrap, "OBS\n" + (name or tr("沒有選來源")))
            p.end()
            if len(_panels) > 32:
                _panels.clear()
            _panels[(name, w, h)] = im
        return im


def picture(c, gl=None):
    """The picture of OBS 物件 clip c now (gl: for this OpenGL renderer: see source)."""
    im = source(c["obs"], gl) if source is not None else None
    if im is not None:
        return im
    m = c.get("media") or {}
    return panel(c["obs"].get("name") or "", m.get("width") or 1920, m.get("height") or 1080)


def fitted(rect, im):
    """Where picture im goes in the clip's frame rect: all of it, in the middle."""
    k = min(rect.width() / im.width(), rect.height() / im.height())
    w, h = im.width() * k, im.height() * k
    if abs(w - rect.width()) < rect.width() * 0.005 and abs(h - rect.height()) < rect.height() * 0.005:
        return rect
    return QRectF(rect.center().x() - w / 2, rect.center().y() - h / 2, w, h)


def asked(tracks, compounds=None):
    """The "obs" of every OBS 物件 on tracks, in the groups and compounds on them too; with compounds ({id: compound}) also in those that
    cut them or that their effects read."""
    out, seen = [], set()

    def look(tracks):
        for t in tracks or ():
            if t.get("hidden"):
                continue
            for c in t["clips"]:
                if c.get("obs"):
                    out.append(c["obs"])
                inside = [c.get("compound") or c]
                if compounds:
                    inside += [compounds.get(h["compound_id"]) for h in project.compound_holders(c)]
                for k in inside:
                    if k and k.get("tracks") and id(k) not in seen:
                        seen.add(id(k))
                        look(k["tracks"])
    look(tracks)
    return out
