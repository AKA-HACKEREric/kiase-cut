"""Make a KiaseCut project to try KiaseLive with: python tools/live_testscene.py OUT.kiasecut.json

Component 「直播測試」, 1920x1080, 6 s, on nothing (transparent): a half see-through panel, a line of text, a glowing disc that goes
to and fro, and at the bottom a white block that moves 5 px every 1/60 s. In a recording the place of that block tells which frame
of the content each picture shows: a repeated or missing frame can be read off it."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from kiasecut import assets, edit, project  # noqa: E402

S = 1_000_000
W, H, SECONDS = 1920, 1080, 6
STEP, BLOCK, LEFT, ROW = 5, 40, 60, 1000            # px a frame at 60 fps, the block's side, its centre at frame 0, its centre's y
PANEL = (300, 200, 800, 400)                         # x, y, w, h
PANEL_RGB, PANEL_ALPHA = (32, 96, 224), 0.5


def x_of(px):
    return (px - W / 2) / (W / 2)                    # (a transform's x, y: from the middle, in half frames, y up)


def y_of(px):
    return (H / 2 - px) / (H / 2)


def shape(p, folder, n, key, colour, w, h, x, y, **transform):
    a = assets.make(assets.get(key), colour, "#000000", W, H)
    a.update(w=w, h=h, color=colour)
    c = {"id": f"s{n}",
         "type": "image", "media": {"path": "", "width": w, "height": h}, "name": key,
         "start_us": 0, "duration_us": SECONDS * S, "source_start_us": 0,
         "transform": {"x": x, "y": y, "scale": 1.0, "rotation": 0.0, "opacity": 1.0, **transform}}
    p["tracks"].append({"id": f"t{n}", "kind": "video", "name": f"v{n}", "clips": [c]})
    path = os.path.join(folder, f"shape{n}.svg")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(assets.svg(a))
    edit.replace_media(p, c["id"], assets.item(a, path), a)
    return c


def build(folder):
    p = project.new(W, H, 60.0)
    p["tracks"] = []
    px, py, pw, ph = PANEL
    shape(p, folder, 1, "shape.rect", "#%02x%02x%02x" % PANEL_RGB, pw, ph, x_of(px + pw / 2), y_of(py + ph / 2), opacity=PANEL_ALPHA)
    swing = {"keys": [[int(i * S / 4), x_of(1500 + 250 * math.sin(i / 24 * 2 * math.pi)), 0, 0, 0, 0] for i in range(SECONDS * 4 + 1)]}
    disc = shape(p, folder, 2, "shape.circle", "#ffcc33", 200, 200, swing, y_of(350))
    edit.add_effect(p, disc["id"], "builtin:glow")
    end = SECONDS * 60
    move = {"keys": [[0, x_of(LEFT), 0, 0, 0, 0], [SECONDS * S, x_of(LEFT + STEP * end), 0, 0, 0, 0]]}
    shape(p, folder, 3, "shape.rect", "#ffffff", BLOCK, BLOCK, move, y_of(ROW))
    t = edit.add_text(p, 0, "KiaseLive 直播測試", SECONDS * S)
    t["transform"]["y"] = y_of(700)
    project.refresh_duration(p)
    project.link(p)
    ids = [c["id"] for tr in p["tracks"] for c in tr["clips"]]
    clip = edit.make_compound(p, p, ids, 0, component=True)
    edit.rename_compound(p, clip["compound_id"], "直播測試")
    return p


if __name__ == "__main__":
    app = QGuiApplication([])
    out = os.path.abspath(sys.argv[1])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    project.save(build(os.path.dirname(out)), out)
    print(out)
