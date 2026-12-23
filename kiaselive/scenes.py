"""A KiaseLive project: an ordinary KiaseCut project folder, one for each OBS scene collection, that saves itself (editor.py) and is
read again whenever its file changes (show.py). A source shows one of its scenes, a static compound or component (靜態片段), by its id.

    <OBS's settings>/plugin_config/kiaselive/projects/<name>/<name>.kiasecut.json      the project
                                                            /scenes.json               what the plugin lists: [{"id", "name"}]
"""
import json
import os

from kiasecut import edit, project, workspace
from kiasecut.i18n import tr

INDEX = "scenes.json"


def new_scene(name, width, height):
    """An empty scene: a static compound (靜態片段), edited as layers. It has no length; live, it reads the time (show.view_of)."""
    return {"name": name, "static": True, "width": width, "height": height, "duration_us": edit.STILL_DEFAULT_US,
            "tracks": [{"id": "t0", "kind": "video", "name": "V1", "clips": []}]}


def ready(proj, ident, name):
    """Give proj the scene a source asks for, when it has none with that id; one of before scenes were static compounds becomes one
    (left a timeline when its clips do not all show from start to end: some would be lost). Whether anything was changed."""
    comp = proj["compounds"].get(ident)
    if comp is not None and comp.get("static"):
        return False
    if comp is None:
        proj["compounds"][ident] = new_scene(name or tr("靜態片段"), proj["width"], proj["height"])
        project.link(proj)
        return True
    tracks = [t for t in comp["tracks"] if t["clips"] or t["kind"] != "audio"]
    if not comp.get("fit") or not edit.steady(dict(comp, tracks=tracks)):
        return False
    comp["tracks"][:] = tracks
    if proj["active_timeline"] == ident:                 # (a project has a timeline; nothing is on it here)
        others = [k for k, _ in project.timelines(proj) if k != ident]
        if others:
            edit.open_timeline(proj, others[0])
        else:
            edit.add_timeline(proj)
    del comp["fit"]
    edit.to_static(proj, ident)
    return True


def create(path, ident, name, width, height, fps):
    """A new project at path with one scene."""
    workspace.ensure_layout(workspace.root_of(path))
    proj = project.new(width, height, fps)
    proj["info"] = workspace.new_info(workspace.project_name(path))
    ready(proj, ident, name)
    project.save(proj, path)
    write_index(proj, path)


def listed(proj):
    """[(id, name)] of what a source can show: the static compounds and static components, but those of groups."""
    groups = project.group_compounds(proj) | project.static_groups(proj)
    return [(k, c.get("name") or k) for k, c in proj["compounds"].items() if c.get("static") and k not in groups]


def write_index(proj, path):
    """scenes.json beside the project (only when it says something else than before)."""
    out = os.path.join(os.path.dirname(os.path.abspath(path)), INDEX)
    text = json.dumps({"scenes": [{"id": k, "name": n} for k, n in listed(proj)]}, ensure_ascii=False)
    try:
        with open(out, encoding="utf-8") as fh:
            if fh.read() == text:
                return
    except OSError:
        pass
    with open(out + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(out + ".tmp", out)
