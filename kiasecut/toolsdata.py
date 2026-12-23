"""What the extra tools (工具 menu: ui/tools.py) keep, in the KiaseCut root folder (設定 > 根資料夾), beside the user's other sets
(快速鍵, 按鍵行為, 主題, 佈局):

    preset/curve/curves.json     my curves: [{name, value: [x1, y1, x2, y2]}]
    preset/lfo/presets.json      my LFO presets: [{name, lfo: the fields of lfo.SHAPE}]
    preset/palette/<name>.json   colour cards: {name, info, colors: ["#rrggbb", …]}

They were in tools/ (cubic-bezier-tools, lfo, palette) before 2026-12-23: what is there is copied over the first time a folder is
asked for, and left where it was - an older KiaseCut still finds it.

A colour card is exported as the plain list of its colours (a JSON string[]), and a file like
that is imported as a new card named after the file."""
import json
import os
import re
import shutil

from . import lfo, workspace
from .i18n import tr

HEX = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


WAS = {"curve": "cubic-bezier-tools", "lfo": "lfo", "palette": "palette"}        # folder of preset/ -> its place in tools/ before
_used = {}                                        # a folder of preset/ -> the one used for it in this run (folder())


def folder(root, kind):
    """The folder in preset/ of a kind of WAS; what tools/ held of it is copied there when it is not there yet. When that fails (a full
    disk; on Windows a virus scanner that holds the copy just made), the one in tools/ is read and written until the program is started
    again, which tries anew: a folder made in preset/ for a save would pass for one that was brought over, without the old ones."""
    new = os.path.join(root, "preset", kind)
    if new not in _used:
        old = os.path.join(root, "tools", WAS[kind])
        try:
            if not os.path.exists(new) and os.path.isdir(old):
                part = os.path.join(root, "preset", f".{kind}.part")          # (whole or not at all: half a copy would pass for all of it)
                shutil.rmtree(part, ignore_errors=True)
                shutil.copytree(old, part)
                os.replace(part, new)
            _used[new] = new
        except OSError:
            _used[new] = old
    return _used[new]


# -- cubic-bezier ---------------------------------------------------------------------------------
def curves_file(root):
    return os.path.join(folder(root, "curve"), "curves.json")


def bezier_text(v):
    return "cubic-bezier(%s)" % ", ".join(f"{x:.3g}" for x in v)


def load_curves(root):
    """[{name, value}] of the curves kept (bad entries left out)."""
    try:
        with open(curves_file(root), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    for d in data if isinstance(data, list) else []:
        try:
            v = [float(x) for x in d["value"]]
        except (KeyError, TypeError, ValueError):
            continue
        if len(v) == 4 and isinstance(d.get("name"), str):
            out.append({"name": d["name"], "value": v})
    return out


def save_curves(root, curves):
    path = curves_file(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump([{"name": c["name"], "value": [round(float(x), 4) for x in c["value"]]} for c in curves], fh,
                  ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# -- LFO presets ----------------------------------------------------------------------------------
def lfo_file(root):
    return os.path.join(folder(root, "lfo"), "presets.json")


def load_lfos(root):
    """[{name, lfo}] of the LFO presets kept (bad entries left out)."""
    try:
        with open(lfo_file(root), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    for d in data if isinstance(data, list) else []:
        shape = lfo.clean_shape(d.get("lfo")) if isinstance(d, dict) else None
        if shape is not None and isinstance(d.get("name"), str):
            out.append({"name": d["name"], "lfo": shape})
    return out


def save_lfos(root, presets):
    path = lfo_file(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump([{"name": p["name"], "lfo": p["lfo"]} for p in presets], fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# -- colour cards ---------------------------------------------------------------------------------
def palette_dir(root):
    return folder(root, "palette")


def clean_colors(values):
    """The colours of a list that are #rrggbb or #rrggbbaa (lower case), in order."""
    return [v.strip().lower() for v in values if isinstance(v, str) and HEX.match(v.strip())]


def load_cards(root):
    """[{name, info, colors, file}] of the colour cards, by name."""
    folder = palette_dir(root)
    out = []
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
    except OSError:
        return []
    for n in names:
        try:
            with open(os.path.join(folder, n), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(d, dict):
            out.append({"name": str(d.get("name") or n[:-5]), "info": str(d.get("info") or ""),
                        "colors": clean_colors(d.get("colors") or []), "file": os.path.join(folder, n)})
    return out


def save_card(root, card):
    """Write a colour card (a new one gets a file of its own name); returns its file."""
    folder = palette_dir(root)
    os.makedirs(folder, exist_ok=True)
    path = card.get("file")
    if not path:
        base = workspace.safe_name(card["name"], "色卡")
        path, k = os.path.join(folder, base + ".json"), 2
        while os.path.exists(path):
            path, k = os.path.join(folder, f"{base} {k}.json"), k + 1
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"name": card["name"], "info": card.get("info", ""), "colors": clean_colors(card["colors"])}, fh,
                  ensure_ascii=False, indent=1)
    card["file"] = path
    return path


def delete_card(card):
    if card.get("file") and os.path.exists(card["file"]):
        os.remove(card["file"])


def export_colors(card, path):
    """A card's colours as a JSON string[] file."""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(clean_colors(card["colors"]), fh, ensure_ascii=False, indent=1)


def import_colors(path):
    """The colours of a JSON string[] file (a card's {colors} is taken too)."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        data = data.get("colors") or []
    if not isinstance(data, list):
        raise ValueError(tr("色卡檔要是顏色字串的陣列，例如 [\"#ff0000\", \"#00ff00\"]"))
    colors = clean_colors(data)
    if not colors:
        raise ValueError(tr("檔案裡沒有 #rrggbb 這樣的顏色"))
    return colors
