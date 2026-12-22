"""Ctrl+V on the timeline: what the system clipboard holds - clips copied here (told by a mark put there with them, so
the latest copy wins), files copied in a file manager, a picture or words."""
import atexit
import datetime
import os
import re

from PySide6.QtCore import QByteArray, QMimeData, QStandardPaths
from PySide6.QtGui import QGuiApplication, QImage

from .. import library

CLIPS_MIME = "application/x-kiasecut-clips"
POINTS_MIME = "application/x-kiasecut-automation-points"      # points of a 自動化線 were copied last (autolanes.py keeps them)
IMAGE_NAME = "%Y-%m-%d_%H-%M-%S_past-image.png"


LAYERS_MIME = "application/x-kiase-layers"       # what KiaseDesign pastes (kiasedesign/sysclip.py)


class _Clips(QMimeData):
    """The mark, and the copied clips in KiaseDesign's format - made only when a program asks for them."""

    def __init__(self, layers):
        super().__init__()
        self.setData(CLIPS_MIME, b"1")
        self._layers, self._made = layers, None

    def formats(self):
        return [CLIPS_MIME, LAYERS_MIME]

    def hasFormat(self, fmt):
        return fmt in (CLIPS_MIME, LAYERS_MIME)

    def retrieveData(self, fmt, kind):
        if fmt == LAYERS_MIME:
            if self._made is None:
                try:
                    self._made = QByteArray(self._layers() or b"")
                except Exception:                       # (KiaseDesign gets nothing; the clips are pasted here as ever)
                    self._made = QByteArray()
            return self._made
        return super().retrieveData(fmt, kind)


def mark_clips(layers=None):
    """Clips were just copied: the system clipboard says so, in place of what it held. layers: a function giving them as
    KiaseDesign's clipboard format (bytes), offered beside the mark so that KiaseDesign can paste them; called only when
    it does."""
    if layers is None:
        md = QMimeData()
        md.setData(CLIPS_MIME, b"1")
    else:
        md = _Clips(layers)
    _put(md)


def mark_points():
    """Points of a 自動化線 were just copied."""
    md = QMimeData()
    md.setData(POINTS_MIME, b"1")
    _put(md)


def _put(md):
    QGuiApplication.clipboard().setMimeData(md)
    atexit.unregister(_release)
    atexit.register(_release)


def _release():
    """PySide crashes on exit while the clipboard still holds a QMimeData made here: the mark is taken back first."""
    if QGuiApplication.instance() is not None:
        md = QGuiApplication.clipboard().mimeData()
        if md is not None and (md.hasFormat(CLIPS_MIME) or md.hasFormat(POINTS_MIME)):
            QGuiApplication.clipboard().clear()


def read(md):
    """("files", paths) / ("image", QImage) / ("text", words) of clipboard data md, or (None, None): copied clips, or
    nothing to make a clip of."""
    if md is None or md.hasFormat(CLIPS_MIME) or md.hasFormat(POINTS_MIME):
        return None, None
    paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
    paths = [p for p in paths if os.path.exists(p)]
    if paths:
        return "files", paths
    text = md.text() if md.hasText() else ""
    # a picture copied in a browser comes with its address as text; words copied in an office program with a picture of them
    if md.hasImage() and (not text.strip() or re.fullmatch(r"\s*(https?|file|data):\S+\s*", text)):
        image = QImage(md.imageData())
        if not image.isNull():
            return "image", image
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").strip("\n")
    if text.strip():
        return "text", text
    return None, None


SVG_MIME = "image/svg+xml"
SVG_NAME = "%Y-%m-%d_%H-%M-%S_past-vector.svg"
_SVG_HEAD = re.compile(r"\s*(?:<\?xml\b.*?\?>\s*|<!--.*?-->\s*|<!DOCTYPE\b[^>\[]*(?:\[.*?\])?\s*>\s*)*<svg(?=[\s>/])", re.S | re.I)


def svg_in(data):
    """The SVG document in text / bytes data (after a BOM, an <?xml?> line, comments, a DOCTYPE), or None: the words must
    *be* the document (a sentence that mentions <svg> is not one), and Qt must be able to read it."""
    if isinstance(data, (bytes, bytearray)):
        for enc in ("utf-8-sig", "utf-16", "latin-1"):
            try:
                data = bytes(data).decode(enc)
                break
            except UnicodeError:
                continue
    text = (data or "").lstrip("\ufeff").strip()
    m = _SVG_HEAD.match(text)
    if not m or not (text.endswith("</svg>") or text.endswith("/>")):
        return None
    from PySide6.QtCore import QByteArray
    from PySide6.QtSvg import QSvgRenderer
    if not QSvgRenderer(QByteArray(text.encode("utf-8"))).isValid():
        return None
    return text


def svg_of(md):
    """The SVG on clipboard data md (an image/svg+xml payload, else words that are a document), or None."""
    if md is None or md.hasFormat(CLIPS_MIME) or md.hasFormat(POINTS_MIME):
        return None
    if md.hasFormat(SVG_MIME):
        got = svg_in(bytes(md.data(SVG_MIME)))
        if got:
            return got
    return svg_in(md.text()) if md.hasText() else None


def save_svg(text, directory, now=None):
    """SVG text as a new .svg file in directory; its path. OSError when it cannot be written."""
    os.makedirs(directory, exist_ok=True)
    name = library.unique_name(directory, (now or datetime.datetime.now()).strftime(SVG_NAME))
    path = os.path.join(directory, name).replace("\\", "/")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def unsaved_dir():
    """Where a pasted picture of a project without a folder is kept until the first save copies it into Media (not the
    cache: 清除專案緩存 must not lose it)."""
    return os.path.join(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation), "pasted")


def save_image(image, directory, now=None):
    """The clipboard's picture as a new PNG in directory; its path. OSError when it cannot be written."""
    os.makedirs(directory, exist_ok=True)
    name = library.unique_name(directory, (now or datetime.datetime.now()).strftime(IMAGE_NAME))
    path = os.path.join(directory, name).replace("\\", "/")
    if not image.save(path, "PNG"):
        raise OSError(path)
    return path
