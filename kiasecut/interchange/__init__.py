"""交換專案: a timeline to and from other editors' files.

    export(project, path, key) -> [what was left out]
    import_file(path, key)     -> (new project, [what could not be read, missing media])

Every format goes through the plain timeline of timeline.py: flatten.py makes one of the project's open timeline, build.py
a new project of one. FORMATS lists them in the menu's order: key, name, file filter, extension, the programs that use it.
"""
from ..i18n import tr
from . import build, edl, fcpxml, flatten, mlt, otio, xmeml

FORMATS = (
    ("otio", "OpenTimelineIO", "OpenTimelineIO (*.otio)", ".otio", otio),
    ("fcpxml", "FCPXML", "Final Cut Pro XML (*.fcpxml)", ".fcpxml", fcpxml),
    ("xmeml", "Premiere XML", "Premiere / Final Cut Pro 7 XML (*.xml)", ".xml", xmeml),
    ("edl", "EDL", "EDL CMX 3600 (*.edl)", ".edl", edl),
    ("mlt", "MLT", "MLT / Kdenlive / Shotcut (*.mlt *.kdenlive)", ".mlt", mlt),
)
BY_KEY = {f[0]: f for f in FORMATS}


def export(proj, path, key, level_id=None):
    """Write the project's open timeline (or compound level_id) to path in format key; returns what it has that the
    format cannot keep (translated), each once."""
    tl, left = flatten.from_project(proj, level_id)
    more = BY_KEY[key][4].write(tl, path) or []
    return [tr(w) for w in sorted(set(left) | set(more))]


def import_file(path, key, probe=True, fps=None):
    """(project, warnings) of a file of format key: a new project, not yet saved anywhere. fps: an EDL's frame rate (EDLs
    do not say theirs; None: the one KiaseCut wrote in it, else a guess)."""
    tl, warnings = edl.read(path, fps) if key == "edl" else BY_KEY[key][4].read(path)
    proj, more = build.to_project(tl, probe)
    return proj, [tr(w) for w in warnings] + more
