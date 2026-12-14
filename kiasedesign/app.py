"""Starting the application: what KiaseCut's run() (kiasecut/ui/main_window.py) does before it makes its window, cut down
to what the kit needs (WALLS.md #9: there is no library function for it; the list lives in main_window.run)."""
import os
import sys

from PySide6.QtWidgets import QApplication

from kiasecut import i18n

# The canvas is an ordinary widget here, not KiaseCut's GPU one (設定 > 預覽用 GPU 繪圖): the cards lie over it, and Qt paints
# all that is over and under a QOpenGLWidget again for each picture it shows - every card, the layer panel's rows and their
# buttons - at each step of a pan, a zoom, a drag (40 - 50 ms a step against 12); KiaseDesign draws its canvas on the CPU
# all the same. (Read when kiasecut.ui.preview is first imported, after this. KIASECUT_PREVIEW_GL=1: the GPU one again.)
os.environ.setdefault("KIASECUT_PREVIEW_GL", "0")


def make_app(argv=None):
    """The QApplication with KiaseCut's look (style, palette, style sheet) and the app-wide helpers the widgets assume."""
    if QApplication.instance() is None:
        from PySide6.QtCore import QSettings

        from . import options, prefs
        lang = os.environ.get("KIASECUT_LANG") or options.start_language() or \
            str(QSettings(*prefs.SETTINGS).value("language", i18n.SOURCE) or i18n.SOURCE)    # (介面: its own, else KiaseCut's)
        i18n.set_language(lang if lang in i18n.LANGUAGES else i18n.SOURCE)
        scale = options.get("ui_scale")
        if scale != 100:
            os.environ.setdefault("QT_SCALE_FACTOR", f"{max(50, min(300, scale)) / 100:g}")    # 介面縮放, at start
    app = QApplication.instance() or QApplication(list(argv or sys.argv))
    from kiasecut.ui import escapekey, fontkeep, glcurrent, look, middledrag, symbolfont
    glcurrent.install(app)                              # (Qt's current GL context stays known after the program's own GL work)
    look.apply(app, sheet=True)
    symbolfont.install()
    middledrag.install()
    fontkeep.install()
    escapekey.install()
    app.setApplicationName("KiaseDesign")
    app.setDesktopFileName("kiasedesign")               # (Wayland desktops take the taskbar icon from kiasedesign.desktop: start_kiasecut.sh)
    from PySide6.QtGui import QIcon

    from kiasecut import logo
    if logo.path("kiase-design"):
        app.setWindowIcon(QIcon(logo.path("kiase-design")))
    return app
