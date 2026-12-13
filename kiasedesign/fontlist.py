"""The installed fonts for the 文字 card (KiaseCut's fonts.py: scanned, cached): the list saved last time at once, read again
in the background when the font files changed (MainWindow.start_font_scan, without its window). families() / styles()
group them as the card shows them: 字型 then 樣式."""
import os
import threading

from PySide6.QtCore import QObject, QStandardPaths, Signal

from kiasecut import fonts


class FontList(QObject):
    changed = Signal()
    _got = Signal(object)

    def __init__(self):
        super().__init__()
        self.fonts = []                         # [{path, family, style, name}]
        self._started = False
        self._got.connect(self._take)

    def file(self):
        base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation) or os.path.expanduser("~")
        return os.path.join(base, fonts.CACHE_FILE)

    def start(self):
        """Once: the cached list now, a fresh one when the files changed."""
        if self._started:
            return
        self._started = True
        cached = fonts.load_cache(self.file())
        if cached:
            self.fonts = list(cached[0])
        known = cached[1] if cached else None
        threading.Thread(target=lambda: self._got.emit(self._refresh(known)), daemon=True).start()

    def _refresh(self, known):
        try:
            return fonts.refresh(self.file(), known)
        except Exception:
            return None

    def _take(self, got):
        if got:
            self.fonts = list(got[0])
            self.changed.emit()

    def families(self):
        return list(dict.fromkeys(f["family"] for f in self.fonts))

    def styles(self, family):
        """[(style, path)] of a family."""
        return [(f["style"] or "Regular", f["path"]) for f in self.fonts if f["family"] == family]

    def of_path(self, path):
        """(family, style) of a font path, or (None, None)."""
        norm = (path or "").replace("\\", "/")
        f = next((f for f in self.fonts if f["path"] == norm), None)
        return (f["family"], f["style"] or "Regular") if f else (None, None)


_made = []


def get():
    """The one list (made with the first window)."""
    if not _made:
        _made.append(FontList())
    return _made[0]
