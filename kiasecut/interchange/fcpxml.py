"""FCPXML (.fcpxml, version 1.10): Final Cut Pro's, which DaVinci Resolve reads and writes too.

Written as: the project's sequence holds one gap as long as the timeline, and every track is a storyline (spine) of its
own connected to it - video tracks in lanes 1, 2, ... (bottom first), audio tracks in lanes -1, -2, ... - so the clips of
a track can have 交叉淡化 between them (transitions live in storylines). A video keeps its own sound, as in Final Cut.
Position, scale, rotation (adjust-transform; position in % of the frame's height, y up, counterclockwise degrees),
opacity (adjust-blend), volume in dB with fades (adjust-volume) and their keyframes are FCPXML's own; speed is a
timeMap; texts are Basic Titles. Markers are on the gap.

Read: the same, and what Final Cut and Resolve write: clips on the primary storyline and connected to it (any lane),
secondary storylines, asset-clips and clips holding video / audio, titles; compound (ref-clip), multicam and
synchronized clips are left out and named.
"""
import math
import os
import re
import xml.etree.ElementTree as ET
from fractions import Fraction

from ..i18n import N_
from . import paths, timeline as T

DISSOLVE_UID = "FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265"
TITLE_UID = ".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti"
SILENT_DB = -96.0


def _t(us, fps):
    """A time as FCPXML writes it: whole frames, "1001/30000s" style."""
    r = T.rate(fps)
    n = T.frames(us, fps)
    v = Fraction(n) / r
    return f"{v.numerator}s" if v.denominator == 1 else f"{v.numerator}/{v.denominator}s"


def _us(text):
    """us of an FCPXML time ("1001/30000s", "5s", "3.2s"); 0 when there is none."""
    if not text:
        return 0
    s = str(text).strip().rstrip("s")
    try:
        v = Fraction(s)
    except (ValueError, ZeroDivisionError):
        return 0
    return int(round(v * T.US))


def _db(gain):
    return f"{SILENT_DB if gain <= 1e-5 else 20 * math.log10(gain):.4g}dB"


def _gain(text):
    m = re.match(r"\s*(-?[\d.]+)", str(text or "0"))
    db = float(m.group(1)) if m else 0.0
    return 0.0 if db <= SILENT_DB + 0.01 else 10 ** (db / 20)


# -- writing ------------------------------------------------------------------------------------------------
class Writer:
    def __init__(self, tl):
        self.tl = tl
        self.fps = tl["fps"]
        self.res = ET.Element("resources")
        self.assets = {}
        self.n = 0
        self.styles = 0
        self.warnings = set()
        self.fmt = self._id()
        r = T.rate(self.fps)
        ET.SubElement(self.res, "format", id=self.fmt, frameDuration=f"{r.denominator}/{r.numerator}s" if r.numerator != 1
                      else "1s", width=str(tl["width"]), height=str(tl["height"]), colorSpace="1-1-1 (Rec. 709)")
        self.dissolve = self.title_fx = None

    def _id(self):
        self.n += 1
        return f"r{self.n}"

    def t(self, us):
        return _t(us, self.fps)

    def asset(self, c):
        key = c["path"]
        if key not in self.assets:
            m = c.get("media") or {}
            rid = self._id()
            dur = m.get("duration_us") or (c.get("source_start_us", 0) + c["duration_us"] * c.get("speed", 1.0))
            a = ET.SubElement(self.res, "asset", id=rid, name=paths.stem(key), start="0s",
                              duration="0s" if c["kind"] == "image" else self.t(dur),
                              hasVideo="1" if c["kind"] != "audio" else "0", hasAudio="0" if c["kind"] == "image" else "1")
            if c["kind"] != "audio":
                a.set("format", self.fmt)
            if c["kind"] != "image":
                a.set("audioSources", "1")
                a.set("audioChannels", "2")
            ET.SubElement(a, "media-rep", kind="original-media", src=paths.to_url(key))
            self.assets[key] = rid
        return self.assets[key]

    def effect(self, attr, name, uid):
        if getattr(self, attr) is None:
            rid = self._id()
            ET.SubElement(self.res, "effect", id=rid, name=name, uid=uid)
            setattr(self, attr, rid)
        return getattr(self, attr)

    def _keys(self, parent, name, v, start, fmt):
        """A param of keyframes under parent (v keys), times in the clip's own time (from its start attribute)."""
        p = ET.SubElement(parent, "param", name=name, key=name, value=fmt(T.value(v, 0)))
        ka = ET.SubElement(p, "keyframeAnimation")
        for t, x in v:
            ET.SubElement(ka, "keyframe", time=self.t(start + t), value=fmt(x))
        return p

    def transform(self, el, c, start):
        tf = c.get("transform") or {}
        W, H = self.tl["width"], self.tl["height"]
        kx, ky = W / (2 * H) * 100, 50.0
        x, y = tf.get("x", 0.0), tf.get("y", 0.0)
        sx, sy = tf.get("scale", 1.0), tf.get("scale_y", tf.get("scale", 1.0))
        rot = tf.get("rotation", 0.0)
        if any(T.animated(v) or v != d for v, d in ((x, 0.0), (y, 0.0), (sx, 1.0), (sy, 1.0), (rot, 0.0))):
            at = ET.SubElement(el, "adjust-transform", position=f"{T.value(x, 0) * kx:.6g} {T.value(y, 0) * ky:.6g}",
                               scale=f"{T.value(sx, 0):.6g} {T.value(sy, 0):.6g}", rotation=f"{-T.value(rot, 0):.6g}",
                               anchor="0 0")
            if T.animated(x) or T.animated(y):
                v = T.combine(x if T.animated(x) else [[0, x]], y if T.animated(y) else [[0, y]], lambda a, b: (a, b))
                self._keys(at, "position", v, start, lambda p: f"{p[0] * kx:.6g} {p[1] * ky:.6g}")
            if T.animated(sx) or T.animated(sy):
                v = T.combine(sx if T.animated(sx) else [[0, sx]], sy if T.animated(sy) else [[0, sy]], lambda a, b: (a, b))
                self._keys(at, "scale", v, start, lambda p: f"{p[0]:.6g} {p[1]:.6g}")
            if T.animated(rot):
                self._keys(at, "rotation", rot, start, lambda r: f"{-r:.6g}")
        op = tf.get("opacity", 1.0)
        if T.animated(op) or op != 1.0:
            b = ET.SubElement(el, "adjust-blend", amount=f"{T.value(op, 0):.6g}")
            if T.animated(op):
                self._keys(b, "amount", op, start, lambda v: f"{v:.6g}")

    def volume(self, el, c, start):
        vol = c.get("volume", 1.0)
        fin, fout = c.get("fade_in_us", 0), c.get("fade_out_us", 0)
        if not T.animated(vol) and vol == 1.0 and not fin and not fout:
            return
        v = ET.SubElement(el, "adjust-volume", amount=_db(T.value(vol, 0)))
        if T.animated(vol) or fin or fout:
            p = ET.SubElement(v, "param", name="amount")
            if fin:
                ET.SubElement(p, "fadeIn", type="easeIn", duration=self.t(fin))
            if fout:
                ET.SubElement(p, "fadeOut", type="easeIn", duration=self.t(fout))
            if T.animated(vol):
                ka = ET.SubElement(p, "keyframeAnimation")
                for t, x in vol:
                    ET.SubElement(ka, "keyframe", time=self.t(start + t), value=_db(x))

    def clip(self, parent, c, lane=None):
        """c as an asset-clip or a title under parent (a spine); returns it."""
        off = self.t(c["start_us"])
        dur = self.t(c["duration_us"])
        if c["kind"] == "title":
            el = ET.SubElement(parent, "title", ref=self.effect("title_fx", "Basic Title", TITLE_UID), offset=off,
                               name=c.get("name") or (c.get("text") or "")[:20] or "Title", start="0s", duration=dur)
            self.transform(el, c, 0)
            self.styles += 1
            sid = f"ts{self.styles}"
            txt = ET.SubElement(el, "text")
            ET.SubElement(txt, "text-style", ref=sid).text = c.get("text") or ""
            st = c.get("style") or {}
            col = list(st.get("color") or [1, 1, 1])[:3] + [1]
            d = ET.SubElement(el, "text-style-def", id=sid)
            ET.SubElement(d, "text-style", font=paths.stem(st.get("font_path") or "") or "Helvetica",
                          fontSize=f"{float(st.get('size', 7.95)) * 8:.4g}", fontColor=" ".join(f"{x:.4g}" for x in col),
                          alignment=st.get("align") or "center")
            return el
        sp = c.get("speed", 1.0)
        src = c.get("source_start_us", 0)
        retimed = c.get("freeze") or c.get("reverse") or abs(sp - 1.0) > 1e-9
        start = src
        if retimed:
            start = 0
        el = ET.SubElement(parent, "asset-clip", ref=self.asset(c), offset=off, name=c.get("name") or paths.stem(c["path"]),
                           start=self.t(start), duration=dur)
        if c["kind"] == "audio":
            el.set("audioRole", "dialogue")
        if c["kind"] == "image":
            el.set("start", "0s")
        elif retimed:
            tm = ET.SubElement(el, "timeMap")
            n = c["duration_us"]
            if c.get("freeze"):
                pts = ((0, src), (n, src))
            elif c.get("reverse"):
                pts = ((0, src + n * sp), (n, src))
            else:
                pts = ((0, src), (n, src + n * sp))
            for a, b in pts:
                ET.SubElement(tm, "timept", time=self.t(a), value=self.t(b), interp="linear")
        if c["kind"] != "audio":
            self.transform(el, c, start if not retimed else 0)
        if c["kind"] != "image":
            self.volume(el, c, start if not retimed else 0)
        return el

    def storyline(self, parent, t, lane, total):
        sp = ET.SubElement(parent, "spine", lane=str(lane), offset="0s", name=t.get("name") or "")
        at = 0
        for c in sorted(t["clips"], key=lambda c: c["start_us"]):
            if c["start_us"] < at:
                continue
            if c["start_us"] > at:
                ET.SubElement(sp, "gap", name="Gap", offset=self.t(at), start="0s", duration=self.t(c["start_us"] - at))
            elif c.get("transition") and len(sp) and sp[-1].tag != "gap":
                d, align = c["transition"]["duration_us"], c["transition"].get("align", "center")
                before = d // 2 if align == "center" else (d if align == "end" else 0)
                tr_ = ET.SubElement(sp, "transition", name="Cross Dissolve", offset=self.t(c["start_us"] - before),
                                    duration=self.t(d))
                ET.SubElement(tr_, "filter-video", ref=self.effect("dissolve", "Cross Dissolve", DISSOLVE_UID),
                              name="Cross Dissolve")
            self.clip(sp, c)
            at = T.end(c)
        if not t.get("enabled", True):
            for el in sp:
                if el.tag in ("asset-clip", "title"):
                    el.set("enabled", "0")
        return sp

    def run(self):
        tl = self.tl
        total = max(T.duration(tl), T.us_of(1, self.fps))
        root = ET.Element("fcpxml", version="1.10")
        root.append(self.res)
        lib = ET.SubElement(root, "library")
        ev = ET.SubElement(lib, "event", name="KiaseCut")
        pj = ET.SubElement(ev, "project", name=tl.get("name") or "KiaseCut")
        seq = ET.SubElement(pj, "sequence", format=self.fmt, duration=self.t(total), tcStart="0s", tcFormat="NDF",
                            audioLayout="stereo", audioRate="48k")
        spine = ET.SubElement(seq, "spine")
        gap = ET.SubElement(spine, "gap", name="Gap", offset="0s", start="0s", duration=self.t(total))
        vids = [t for t in tl["tracks"] if t["kind"] == "video"]
        auds = [t for t in tl["tracks"] if t["kind"] == "audio"]
        for i, t in enumerate(vids):
            if t["clips"]:
                self.storyline(gap, t, i + 1, total)
        for i, t in enumerate(auds):
            if t["clips"]:
                self.storyline(gap, t, -(i + 1), total)
        for m in tl["markers"]:
            ET.SubElement(gap, "marker", start=self.t(m["t_us"]), duration=self.t(T.us_of(1, self.fps)), value=m["name"])
        # resources first, as the DTD wants (ids were handed out while the timeline was written)
        return root


def write(tl, path):
    w = Writer(tl)
    root = w.run()
    ET.indent(root)
    with open(path, "wb") as fh:
        fh.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n\n')
        fh.write(ET.tostring(root, encoding="utf-8"))
    return sorted(w.warnings)


# -- reading ------------------------------------------------------------------------------------------------
CLIPS = ("asset-clip", "clip", "title", "video", "audio", "ref-clip", "sync-clip", "mc-clip", "gap")


class Reader:
    def __init__(self, root, base):
        self.base = base
        self.warnings = set()
        self.res = {el.get("id"): el for el in root.iter() if el.get("id") and el.tag in
                    ("asset", "format", "effect", "media")}
        self.lanes = {}             # lane -> [clip]; audio lanes (below 0, or sound only) as ("a", lane)
        self.markers = []
        self.styles = {el.get("id"): el for el in root.iter("text-style-def")}

    def media_of(self, ref):
        a = self.res.get(ref)
        if a is None or a.tag != "asset":
            return None
        rep = a.find("media-rep")
        src = rep.get("src") if rep is not None else a.get("src")
        path = paths.from_url(src or "", self.base)
        m = {"duration_us": _us(a.get("duration"))}
        fmt = self.res.get(a.get("format"))
        if fmt is not None and fmt.get("width"):
            m.update(width=int(fmt.get("width")), height=int(fmt.get("height")))
        kind = "video" if a.get("hasVideo") == "1" else "audio"
        if kind == "video" and m["duration_us"] == 0:
            kind = "image"
        return {"path": path, "media": {k: v for k, v in m.items() if v}, "kind": kind, "start": _us(a.get("start")),
                "audio": a.get("hasAudio") == "1"}

    def keys(self, el, name, start, parse):
        """(static value, keys or None) of a param of el; key times back in clip time (from the clip's start)."""
        p = next((x for x in el.findall("param") if x.get("name") == name), None)
        if p is None:
            return None, None
        ka = p.find("keyframeAnimation")
        if ka is None:
            return parse(p.get("value")), None
        return parse(p.get("value")), [[_us(k.get("time")) - start, parse(k.get("value"))] for k in ka.findall("keyframe")]

    def look(self, el, c, start):
        W, H = self.tl["width"], self.tl["height"]
        kx, ky = W / (2 * H) * 100, 50.0
        pair = lambda s: tuple(float(x) for x in (s or "0 0").split()[:2])  # noqa: E731
        tf = {}
        at = el.find("adjust-transform")
        if at is not None:
            px, py = pair(at.get("position"))
            sx, sy = pair(at.get("scale") or "1 1")
            tf.update(x=px / kx, y=py / ky, scale=sx, rotation=-float(at.get("rotation") or 0))
            if abs(sy - sx) > 1e-9:
                tf["scale_y"] = sy
            _, keys = self.keys(at, "position", start, pair)
            if keys:
                tf["x"] = [[t, v[0] / kx] for t, v in keys]
                tf["y"] = [[t, v[1] / ky] for t, v in keys]
            _, keys = self.keys(at, "scale", start, pair)
            if keys:
                tf["scale"] = [[t, v[0]] for t, v in keys]
                if any(abs(v[0] - v[1]) > 1e-9 for _, v in keys):
                    tf["scale_y"] = [[t, v[1]] for t, v in keys]
            _, keys = self.keys(at, "rotation", start, lambda s: float(s or 0))
            if keys:
                tf["rotation"] = [[t, -v] for t, v in keys]
        b = el.find("adjust-blend")
        if b is not None:
            tf["opacity"] = float(b.get("amount") or 1)
            _, keys = self.keys(b, "amount", start, lambda s: float(s or 1))
            if keys:
                tf["opacity"] = keys
            if b.get("mode") not in (None, "0", "normal", "Normal"):
                self.warnings.add(N_("混合模式"))
        if tf:
            c["transform"] = tf
        if el.find("filter-video") is not None:
            self.warnings.add(N_("其他效果"))

    def sound(self, el, c, start):
        v = el.find("adjust-volume")
        if v is None:
            return
        c["volume"] = _gain(v.get("amount"))
        p = next((x for x in v.findall("param") if x.get("name") == "amount"), None)
        if p is not None:
            fi, fo = p.find("fadeIn"), p.find("fadeOut")
            if fi is not None:
                c["fade_in_us"] = _us(fi.get("duration"))
            if fo is not None:
                c["fade_out_us"] = _us(fo.get("duration"))
            ka = p.find("keyframeAnimation")
            if ka is not None:
                c["volume"] = [[_us(k.get("time")) - start, _gain(k.get("value"))] for k in ka.findall("keyframe")]

    def retime(self, el, c, start, dur):
        tm = el.find("timeMap")
        if tm is None:
            return
        pts = [(_us(p.get("time")), _us(p.get("value"))) for p in tm.findall("timept")]
        if len(pts) < 2:
            return

        def at(t):
            if t <= pts[0][0]:
                return pts[0][1]
            for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
                if t <= t1:
                    return v0 + (v1 - v0) * (t - t0) / max(t1 - t0, 1)
            (t0, v0), (t1, v1) = pts[-2], pts[-1]
            return v1 + (v1 - v0) * (t - t1) / max(t1 - t0, 1)
        a, b = at(start), at(start + dur)
        if len(pts) > 2:
            self.warnings.add(N_("曲線變速（換成平均速度）"))
        if abs(b - a) < 1:
            c["freeze"] = True
            c["source_start_us"] = int(round(a))
        elif b < a:
            c["reverse"], c["speed"], c["source_start_us"] = True, (a - b) / dur, int(round(b))
        else:
            c["speed"], c["source_start_us"] = (b - a) / dur, int(round(a))

    def put(self, lane, c, audio=False):
        self.lanes.setdefault(("a" if audio else "v", lane), []).append(c)

    def item(self, el, abs_at, lane):
        """Clip element el, starting at timeline time abs_at in lane; then what is connected to it. Returns the clip
        made (or None)."""
        tag = el.tag
        start, dur = _us(el.get("start")), _us(el.get("duration"))
        made = None
        if tag in ("ref-clip", "sync-clip", "mc-clip"):
            self.warnings.add(N_("複合片段、同步片段和多機位片段"))
        elif tag == "title":
            words = ""
            for txt in el.findall("text"):            # (the words are the text-style runs; the rest is layout)
                runs = txt.findall("text-style")
                words += "".join(r.text or "" for r in runs) if runs else (txt.text or "").strip()
            made = T.new_clip("title", abs_at, dur, name=el.get("name") or "", text=words)
            self.look(el, made, start)
            self.put(lane, made)
        elif tag in ("asset-clip", "clip", "video", "audio"):
            ref = el.get("ref")
            inner = None
            if tag == "clip":                         # (a clip holds the video / audio that names the asset)
                inner = el.find("video") if el.find("video") is not None else el.find("audio")
                ref = inner.get("ref") if inner is not None else None
            info = self.media_of(ref) if ref else None
            if info is None:
                if tag == "video":
                    self.warnings.add(N_("產生器片段（純色、色條…）"))
            else:
                kind = info["kind"] if tag != "audio" else "audio"
                if lane < 0 and kind == "video":
                    kind = "audio" if info["audio"] else kind
                made = T.new_clip(kind, abs_at, dur, name=el.get("name") or paths.stem(info["path"]), path=info["path"],
                                  media=info["media"], source_start_us=max(0, start - info["start"]))
                self.retime(el, made, start, dur)
                if made.get("speed", 1.0) != 1.0 or made.get("freeze") or made.get("reverse"):
                    made["source_start_us"] = max(0, made["source_start_us"] - info["start"])
                if kind != "audio":
                    self.look(el, made, start)
                if kind != "image":
                    self.sound(el, made, start)
                if kind == "video" and not info["audio"]:
                    made["volume"] = 0.0
                if el.get("enabled") == "0":
                    made = None
                else:
                    self.put(lane, made, audio=kind == "audio")
        for m in el.findall("marker") + el.findall("chapter-marker"):
            self.markers.append({"t_us": abs_at + _us(m.get("start")) - start, "name": m.get("value") or "",
                                 "color": T.MARKER_COLORS["BLUE"]})
        for ch in el:                                 # connected clips and storylines
            if ch.tag in CLIPS or ch.tag == "spine":
                if ch.get("lane") is None and ch.tag != "spine":
                    continue
                at = abs_at + _us(ch.get("offset")) - start
                ln = lane + int(ch.get("lane") or 0)
                if ch.tag == "spine":
                    self.spine(ch, at, ln)
                else:
                    self.item(ch, at, ln)
        return made

    def spine(self, sp, abs_at, lane):
        at, prev, pending = abs_at, None, None
        for el in sp:
            if el.tag == "transition":
                pending = el
                continue
            if el.tag not in CLIPS:
                continue
            made = self.item(el, at, lane)
            if pending is not None and made is not None and prev is not None and T.end(prev) == at:
                d = _us(pending.get("duration"))
                before = min(max(_us(el.get("offset")) - _us(pending.get("offset")), 0), d)
                made["transition"] = {"duration_us": d, "align": "end" if before >= d else ("start" if before <= 0 else "center")}
            pending = None
            prev = made
            at += _us(el.get("duration"))

    def run(self, root):
        seq = root.find(".//sequence")
        if seq is None:
            raise ValueError("no sequence in this FCPXML")
        fmt = self.res.get(seq.get("format"))
        fd = Fraction(str(fmt.get("frameDuration") or "1/30s").rstrip("s")) if fmt is not None else Fraction(1, 30)
        fps = float(1 / fd) if fd else 30.0
        w = int(fmt.get("width") or 1920) if fmt is not None else 1920
        h = int(fmt.get("height") or 1080) if fmt is not None else 1080
        pj = root.find(".//project")
        self.tl = T.new(pj.get("name") if pj is not None else "", fps, w, h)
        spine = seq.find("spine")
        if spine is not None:
            self.spine(spine, 0, 0)
        vl = sorted(k for k in self.lanes if k[0] == "v")
        al = sorted((k for k in self.lanes if k[0] == "a"), key=lambda k: -k[1])
        for k in vl:
            self.tl["tracks"].append({"kind": "video", "name": "", "enabled": True, "clips": self.lanes[k]})
        for k in al:
            self.tl["tracks"].append({"kind": "audio", "name": "", "enabled": True, "clips": self.lanes[k]})
        self.tl["markers"] = sorted(self.markers, key=lambda m: m["t_us"])
        return self.tl


def read(path):
    root = ET.parse(path).getroot()
    if root.tag == "fcpxml" and root.find(".//sequence") is None:
        raise ValueError("no sequence in this FCPXML")
    r = Reader(root, os.path.dirname(os.path.abspath(path)))
    tl = r.run(root)
    return tl, sorted(r.warnings)
