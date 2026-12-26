"""A plain timeline (timeline.py), read from another editor's file, as a new KiaseCut project."""
import os

from .. import edit, project, transitions
from ..i18n import N_, tr
from . import timeline as T

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif", ".svg", ".exr", ".dpx", ".tga", ".psd",
             ".heic", ".dng"}


_probed = {}


def _probe(path):
    """library.probe's kind / size / duration of a file there, or {} (each file asked once per import: Builder.run
    empties this)."""
    if not path or not os.path.exists(path):
        return {}
    if path not in _probed:
        try:
            from .. import library
            _probed[path] = library.probe(path)
        except Exception:                # (no ffprobe, a file it cannot read: what the format said is used)
            _probed[path] = {}
    return _probed[path]


class Builder:
    def __init__(self, tl, probe=True):
        self.tl = tl
        self.probe = probe
        self.warnings = set()
        self.missing = set()

    def media(self, c):
        """The clip's media dict, from the format's numbers and, when the file is there, the file itself."""
        m = dict(c.get("media") or {})
        path = c.get("path") or ""
        info = _probe(path) if self.probe else {}
        if path and not os.path.exists(path):
            self.missing.add(path)
        for k in ("width", "height", "duration_us"):
            if info.get(k):
                m[k] = info[k]
        out = {"path": path}
        if c["kind"] in ("video", "image"):
            out["width"] = int(m.get("width") or self.tl["width"])
            out["height"] = int(m.get("height") or self.tl["height"])
            if info.get("turn") is not None:
                out["turn"] = info["turn"]
        if c["kind"] in ("video", "audio"):
            out["duration_us"] = int(m.get("duration_us") or (c.get("source_start_us", 0) + c["duration_us"] * c.get("speed", 1.0)))
        return out, info.get("kind")

    def clip(self, c, proj, track):
        kind = c["kind"]
        if kind == "title":
            k = edit.add_text(proj, c["start_us"], c.get("text") or "", c["duration_us"], track["id"], c.get("style"))
            if k not in track["clips"]:                 # (no room there: add_text found another place)
                for t in proj["tracks"]:
                    if k in t["clips"]:
                        t["clips"].remove(k)
                track["clips"].append(k)
            k["duration_us"] = int(c["duration_us"])
            if c.get("name"):
                k["name"] = c["name"]
            self._transform(c, k)
            return k
        media, probed = self.media(c)
        if kind == "video" and probed == "image" or kind in ("video", "image") and os.path.splitext(c.get("path") or "")[1].lower() in IMAGE_EXT:
            kind = "image"
            media.pop("duration_us", None)
        if kind == "video" and probed == "audio":
            kind = "audio"
        k = {"id": edit.new_clip_id(), "type": kind, "name": c.get("name") or os.path.basename(c.get("path") or ""),
             "start_us": int(c["start_us"]), "duration_us": int(c["duration_us"]),
             "source_start_us": max(0, int(c.get("source_start_us", 0))) if kind != "image" else 0, "media": media}
        if kind != "audio":
            self._transform(c, k)
        if kind in ("video", "audio"):
            k["volume"] = T.to_curve(c.get("volume", 1.0))
            for f in ("fade_in_us", "fade_out_us"):
                if c.get(f):
                    k[f] = int(c[f])
            sp = float(c.get("speed", 1.0) or 1.0)
            if c.get("freeze"):
                k["freeze"] = {"on": True, "src_us": int(c.get("source_start_us", 0))}
            elif c.get("reverse"):
                sp = min(max(sp, project.CURVE_MIN), project.CURVE_MAX)
                k["speed"] = sp
                k["speed_curve"] = {"points": [[0.0, -sp], [1.0, -sp]], "reverse": True}
            elif abs(sp - 1.0) > 1e-9:
                k["speed"] = sp
        return k

    def _transform(self, c, k):
        tf = c.get("transform") or {}
        out = k.setdefault("transform", {})
        for name, d in (("x", 0.0), ("y", 0.0), ("scale", 1.0), ("rotation", 0.0), ("opacity", 1.0)):
            out[name] = T.to_curve(tf.get(name, out.get(name, d)))
        if "scale_y" in tf and T.plain(tf["scale_y"]) != T.plain(tf.get("scale", 1.0)):
            out["scale_y"] = T.to_curve(tf["scale_y"])
            out["scale_link"] = False

    def run(self):
        tl = self.tl
        _probed.clear()
        if tl.get("size_unknown"):                  # (the file names no canvas size: the first video's)
            for c in (c for t in tl["tracks"] for c in t["clips"] if c["kind"] == "video"):
                info = _probe(c.get("path")) if self.probe else {}
                w, h = info.get("width") or (c.get("media") or {}).get("width"), info.get("height") or (c.get("media") or {}).get("height")
                if w and h:
                    tl["width"], tl["height"] = int(w), int(h)
                    break
        proj = project.new(int(tl["width"]), int(tl["height"]), float(tl["fps"]))
        root = project.timeline(proj)
        if tl.get("name"):
            root["name"] = tl["name"]
        vids = [t for t in tl["tracks"] if t["kind"] == "video"]
        auds = [t for t in tl["tracks"] if t["kind"] == "audio"]
        n = {"video": 0, "audio": 0}
        for t in vids + auds:
            for i, clips in enumerate(self.lanes(t)):
                n[t["kind"]] += 1
                name = t.get("name") or f"{t['kind']} {n[t['kind']]}"
                track = {"id": f"t{len(proj['tracks'])}", "kind": t["kind"], "name": name if i == 0 else f"{name} {i + 1}",
                         "clips": []}
                if not t.get("enabled", True):
                    track["hidden" if t["kind"] == "video" else "muted"] = True
                proj["tracks"].append(track)
                self.fill(proj, track, clips)
        root.setdefault("markers", [])
        for i, m in enumerate(tl.get("markers") or []):
            if any(o["t_us"] == int(m["t_us"]) for o in root["markers"]):
                continue
            root["markers"].append({"id": f"m{i + 1}", "t_us": int(m["t_us"]), "name": m.get("name") or f"{i + 1}",
                                    "color": m.get("color") or T.MARKER_COLORS["BLUE"]})
        if not root["markers"]:
            del root["markers"]
        proj["duration_us"] = project.end_us(proj["tracks"])
        proj = project.normalize(proj)
        transitions.settle(proj)
        return proj

    def lanes(self, t):
        """The clips of a track in lanes that do not overlap (some formats let clips of one track overlap: the later ones
        go onto tracks of their own above it)."""
        lanes = []
        for c in sorted(t["clips"], key=lambda c: c["start_us"]):
            if c["duration_us"] < edit.MIN_US:
                continue
            for lane in lanes:
                if T.end(lane[-1]) <= c["start_us"]:
                    lane.append(c)
                    break
            else:
                if lanes:
                    self.warnings.add(N_("重疊的片段（放到新的軌道）"))
                lanes.append([c])
        return lanes or [[]]

    def fill(self, proj, track, clips):
        last = None
        for c in clips:
            k = self.clip(c, proj, track)
            if k is None:
                continue
            if k not in track["clips"]:
                track["clips"].append(k)
            tr_ = c.get("transition")
            if tr_ and tr_.get("duration_us") and last is not None and \
                    abs(last["start_us"] + last["duration_us"] - k["start_us"]) <= 1:
                k["transition"] = {"id": transitions.ensure(proj, transitions.BUILTIN + "fade", edit.new_clip_id),
                                   "duration_us": int(tr_["duration_us"]), "align": tr_.get("align") or "center"}
            last = k
        track["clips"].sort(key=lambda k: k["start_us"])


def to_project(tl, probe=True):
    """(project, warnings) of a plain timeline; missing media are listed in the warnings by path."""
    b = Builder(tl, probe)
    proj = b.run()
    warnings = [tr(w) for w in sorted(b.warnings)]
    warnings += [tr("找不到素材：{path}").format(path=p) for p in sorted(b.missing)]
    return proj, warnings
