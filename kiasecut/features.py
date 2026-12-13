"""Parts of the family that a copy of KiaseCut may or may not come with."""
import importlib.util

_design = None


def has_design():
    """Whether KiaseDesign (the kiasedesign package) is here: from source it is; the installers, the AppImage and the APK
    do not carry it, and then everything that leads to it (the .kdesign import, 在 KiaseDesign 中編輯, the clipboard
    format it pastes) stays out of sight."""
    global _design
    if _design is None:
        try:
            _design = importlib.util.find_spec("kiasedesign") is not None
        except (ImportError, ValueError):
            _design = False
    return _design
