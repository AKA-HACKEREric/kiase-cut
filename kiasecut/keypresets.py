"""The built-in shortcut sets of other editors (快速鍵 ▸ 組): for people whose fingers already know Premiere Pro, Kdenlive,
Shotcut, DaVinci Resolve, 剪映 / CapCut or Final Cut Pro. Each is the changes on KiaseCut's default keys (as a user's set
file holds them, keysets.py): the commands the other program has a default key for get that key, and a command whose
default key the other program uses for something else loses it (so that no two commands of one place share a key). What
the other program has no counterpart of keeps KiaseCut's key. Their defaults on Windows / Linux; Final Cut Pro's Cmd is Ctrl.

Not taken over: keys with Shift on a bracket (Resolve's Ctrl+Shift+[ and the like: the keyboard sends Shift+[ as { and the
key would not work on every layout), and tools KiaseCut has not (blade, ripple / roll tools, insert / overwrite)."""

from .i18n import N_

PRESETS = (
    ("premiere", "Premiere Pro", {
        "file.new": ["Ctrl+Alt+N"],
        "file.import_media": ["Ctrl+I"],
        "file.import_draft": [],
        "file.export": ["Ctrl+M"],
        "edit.redo": ["Ctrl+Shift+Z"],
        "edit.split": ["Ctrl+K"],
        "edit.trim_left": ["Ctrl+Alt+Q"],
        "edit.trim_right": ["Ctrl+Alt+W"],
        "edit.delete": ["Del", "Backspace"],
        "edit.ripple_delete": ["Shift+Del", "Shift+Backspace"],
        "edit.deselect": ["Ctrl+Shift+A"],
        "play.clear_marks": ["Ctrl+Shift+X"],
        "play.snap": ["S"],
        "play.mark_range": ["Ctrl+Shift+Space"],
        "play.zoom_in": ["=", "Ctrl+="],
        "play.zoom_out": ["-", "Ctrl+-"],
        "play.zoom_all": ["\\", "Ctrl+0"],
        "play.fullscreen": ["Ctrl+`"],
    }),
    ("kdenlive", "Kdenlive", {
        "file.export": ["Ctrl+Return"],
        "edit.redo": ["Ctrl+Shift+Z"],
        "edit.split": ["Shift+R"],
        "play.record": [],
        "edit.delete": ["Del", "Backspace"],
        "edit.deselect": ["Ctrl+Shift+A"],
        "play.prev_edit": ["Alt+Left"],
        "play.next_edit": ["Alt+Right"],
        "play.prev_key": [],
        "play.next_key": [],
        "play.zoom_in": ["Ctrl++", "Ctrl+="],
    }),
    ("shotcut", "Shotcut", {
        "edit.split": ["S"],
        "edit.delete": ["Del", "Backspace", "Z"],
        "edit.ripple_delete": ["X", "Shift+Del", "Shift+Backspace"],
        "play.snap": ["Ctrl+P"],
        "play.zoom_in": ["=", "Ctrl+="],
        "play.zoom_out": ["-", "Ctrl+-"],
        "play.zoom_fit": ["0"],
    }),
    ("resolve", "DaVinci Resolve", {
        "file.import_media": ["Ctrl+I"],
        "file.import_draft": [],
        "edit.split": ["Ctrl+\\", "Ctrl+B"],
        "edit.deselect": ["Ctrl+Shift+A"],
        "play.fullscreen": ["Ctrl+F"],
    }),
    ("capcut", N_("剪映 / CapCut"), {
        "file.import_media": ["Ctrl+I"],
        "file.import_draft": [],
        "play.fullscreen": ["Ctrl+Shift+F"],
    }),
    ("finalcut", N_("Final Cut Pro（Ctrl 代替 Cmd）"), {
        "file.import_media": ["Ctrl+I"],
        "file.import_draft": [],
        "edit.redo": ["Ctrl+Shift+Z"],
        "edit.trim_left_ripple": ["Alt+["],
        "edit.trim_right_ripple": ["Alt+]"],
        "edit.delete": ["Shift+Del", "Shift+Backspace"],
        "edit.ripple_delete": ["Del", "Backspace"],
        "edit.deselect": ["Ctrl+Shift+A"],
        "play.fullscreen": ["Ctrl+Shift+F"],
    }),
)

BY_KEY = {key: (title, changes) for key, title, changes in PRESETS}
