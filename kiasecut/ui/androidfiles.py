"""File dialogs on Android: the program's own picker (filepicker.py) on real paths, in place of the system's chooser (which gives content:// addresses
no program here can open). install() swaps the four static functions of QFileDialog the program calls for these, so every
caller stays as it is."""
import os
import sys

from PySide6.QtCore import QDir, QStandardPaths, QUrl
from PySide6.QtWidgets import QApplication, QFileDialog

from .. import androidfs


def places():
    """The folders the dialog offers on its left, on every platform: the home folder, Desktop, Documents, Downloads,
    Pictures, Movies, Music, then the drives (Windows), the mounted disks (Linux) or the SD cards (Android)."""
    SP = QStandardPaths
    out = []
    if sys.platform == "android":
        out += androidfs.sidebar()
        if os.path.isdir("/storage"):
            for n in sorted(os.listdir("/storage")):
                if n not in ("emulated", "self"):
                    out.append(os.path.join("/storage", n))
    out.append(os.path.expanduser("~"))
    for loc in (SP.DesktopLocation, SP.DocumentsLocation, SP.DownloadLocation, SP.PicturesLocation,
                SP.MoviesLocation, SP.MusicLocation):
        out += [d for d in SP.standardLocations(loc)[:1]]
    if sys.platform == "win32":
        out += [d.absoluteFilePath() for d in QDir.drives()]
    elif sys.platform != "android":
        out.append("/")
        for base in ("/run/media", "/media", "/mnt"):
            if os.path.isdir(base):
                for n in sorted(os.listdir(base)):
                    sub = os.path.join(base, n)
                    if base == "/run/media" and os.path.isdir(sub):          # /run/media/<user>/<disk>
                        out += [os.path.join(sub, m) for m in sorted(os.listdir(sub))]
                    else:
                        out.append(sub)
    seen, res = set(), []
    for d in out:
        key = os.path.normcase(os.path.normpath(d))
        if os.path.isdir(d) and key not in seen:
            seen.add(key)
            res.append(d)
    return res


def _start(directory):
    """(folder to open in, file name to preselect) for the directory argument of a static function."""
    directory = str(directory or "")
    if directory and not os.path.isdir(directory) and os.path.isdir(os.path.dirname(directory)):
        return os.path.dirname(directory), os.path.basename(directory)
    if directory and os.path.isdir(directory):
        return directory, ""
    return (androidfs.SHARED if os.path.isdir(androidfs.SHARED) else os.path.expanduser("~")), ""


def _dialog(parent, caption, directory, name_filter, mode, save=False):
    folder, name = _start(directory)
    dlg = QFileDialog(parent, caption, folder)
    if sys.platform == "android":
        dlg.setOption(QFileDialog.DontUseNativeDialog, True)
    dlg.setFileMode(mode)
    dlg.setAcceptMode(QFileDialog.AcceptSave if save else QFileDialog.AcceptOpen)
    if name_filter and mode != QFileDialog.Directory:
        dlg.setNameFilter(name_filter)
    if name:
        dlg.selectFile(name)
    dlg.setSidebarUrls([QUrl.fromLocalFile(p) for p in places()])
    top = (parent.window() if parent is not None else None) or next(iter(QApplication.topLevelWidgets()), None)
    if top is not None:
        dlg.resize(int(top.width() * 0.8), int(top.height() * 0.8))
    return dlg


def own():
    """Whether the program's own picker (filepicker.py) is used: on Android (KIASECUT_PICKER=1 tries it elsewhere)."""
    return sys.platform == "android" or os.environ.get("KIASECUT_PICKER") == "1"


def _pick(parent, caption, directory, name_filter, mode):
    """The program's own picker: (paths, the name filter in use) or ([], "")."""
    from . import closedwindows, filepicker
    folder, name = _start(directory)
    dlg = filepicker.FilePicker(parent, caption, folder, name_filter, mode, name)
    screen = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
    if screen is not None:                          # (9/10 of the screen, in its middle: the window may not be shown yet)
        area = screen.availableGeometry()
        w, h = int(area.width() * 0.92), int(area.height() * 0.9)
        dlg.setGeometry(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h)
    return closedwindows.answer(dlg, lambda d: (d.selected_files(), d.selected_filter())) or ([], "")


def open_file(parent=None, caption="", directory="", filter="", selectedFilter="", options=None):
    if own():
        paths, used = _pick(parent, caption, directory, filter, "open")
        return (paths[0], used) if paths else ("", "")
    dlg = _dialog(parent, caption, directory, filter, QFileDialog.ExistingFile)
    return (dlg.selectedFiles()[0], dlg.selectedNameFilter()) if dlg.exec() else ("", "")


def open_files(parent=None, caption="", directory="", filter="", selectedFilter="", options=None):
    if own():
        return _pick(parent, caption, directory, filter, "many")
    dlg = _dialog(parent, caption, directory, filter, QFileDialog.ExistingFiles)
    return (dlg.selectedFiles(), dlg.selectedNameFilter()) if dlg.exec() else ([], "")


def save_file(parent=None, caption="", directory="", filter="", selectedFilter="", options=None):
    if own():
        paths, used = _pick(parent, caption, directory, filter, "save")
        return (paths[0], used) if paths else ("", "")
    dlg = _dialog(parent, caption, directory, filter, QFileDialog.AnyFile, save=True)
    return (dlg.selectedFiles()[0], dlg.selectedNameFilter()) if dlg.exec() else ("", "")


def existing_directory(parent=None, caption="", dir="", options=None):
    if own():
        paths, _used = _pick(parent, caption, dir, "", "folder")
        return paths[0] if paths else ""
    dlg = _dialog(parent, caption, dir, "", QFileDialog.Directory)
    dlg.setOption(QFileDialog.ShowDirsOnly, True)
    return dlg.selectedFiles()[0] if dlg.exec() and dlg.selectedFiles() else ""


def install():
    """Android: the program's own picker (filepicker.py). Elsewhere the same wrappers, but the system's dialog is still used when there is one;
    Qt's own (what Linux falls back to without a desktop portal) now has the common folders on its left too."""
    QFileDialog.getOpenFileName = staticmethod(open_file)
    QFileDialog.getOpenFileNames = staticmethod(open_files)
    QFileDialog.getSaveFileName = staticmethod(save_file)
    QFileDialog.getExistingDirectory = staticmethod(existing_directory)
