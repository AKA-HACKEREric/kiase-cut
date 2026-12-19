"""Premiere Pro / Final Cut Pro 7 XML (xmeml, version 5): Premiere's interchange file, which Resolve reads and writes too.

Times are whole frames at the sequence's timebase (29.97 is timebase 30 with ntsc). A clipitem's in / out are frames of
its source after its speed (Time Remap): the source shown starts at in × speed. Video tracks bottom first; a video's
sound is a clipitem of its own on an audio track (timeline.split_audio). Basic Motion (scale in % of the source's own
size, centre as a share of the frame from its middle, y down, clockwise degrees), Opacity (0 - 100) and Audio Levels
(gain) with their keyframes (when: frames from the clip's in point) are written and read; a 交叉淡化 is a Cross Dissolve,
an audio fade a Cross Fade (+3dB) against silence; a text is a Text generator.
"""
import os
import xml.etree.ElementTree as ET

from ..i18n import N_
from . import paths, timeline as T


def _sub(parent, tag, text=None, **attrs):
    el = ET.SubElement(parent, tag, **attrs)
    if text is not None:
        el.text = str(text)
    return el


def _rate(parent, fps):
    tb, ntsc = T.ntsc(fps)
    r = _sub(parent, "rate")
    _sub(r, "timebase", tb)
    _sub(r, "ntsc", "TRUE" if ntsc else "FALSE")
    return r


def _fit(c, W, H):
    m = c.get("media") or {}
    if not m.get("width") or not m.get("height"):
        return 1.0
    return min(W / m["width"], H / m["height"])


class Writer:
    def __init__(self, tl):
        self.tl = tl
        self.fps = tl["fps"]
        self.files = {}
        self.n = 0
        self.warnings = set()

    def f(self, us):
        return T.frames(us, self.fps)

    def _id(self, kind):
        self.n += 1
        return f"{kind}-{self.n}"

    def file(self, parent, c):
        key = c["path"]
        if key in self.files:
            _sub(parent, "file", id=self.files[key])
            return
        fid = self.files[key] = f"file-{len(self.files) + 1}"
        el = _sub(parent, "file", id=fid)
        _sub(el, "name", os.path.basename(key))
        _sub(el, "pathurl", paths.to_url(key).replace("file://", "file://localhost", 1))
        _rate(el, self.fps)
        m = c.get("media") or {}
        if m.get("duration_us"):
            _sub(el, "duration", self.f(m["duration_us"]))
        media = _sub(el, "media")
        if c["kind"] != "audio":
            sc = _sub(_sub(media, "video"), "samplecharacteristics")
            _sub(sc, "width", m.get("width") or self.tl["width"])
            _sub(sc, "height", m.get("height") or self.tl["height"])
        if c["kind"] != "image":
            a = _sub(media, "audio")
            _sub(a, "channelcount", 2)

    def param(self, effect, pid, name, v, lo, hi, fmt=lambda x: x, start=0):
        p = _sub(effect, "parameter", authoringApp="PremierePro")
        _sub(p, "parameterid", pid)
        _sub(p, "name", name)
        _sub(p, "valuemin", lo)
        _sub(p, "valuemax", hi)
        self._value(p, fmt(T.value(v, 0)))
        if T.animated(v):
            for t, x in v:
                k = _sub(p, "keyframe")
                _sub(k, "when", start + self.f(t))
                self._value(k, fmt(x))
        return p

    def _value(self, parent, v):
        if isinstance(v, tuple):
            val = _sub(parent, "value")
            _sub(val, "horiz", f"{v[0]:.6g}")
            _sub(val, "vert", f"{v[1]:.6g}")
        elif isinstance(v, float):
            _sub(parent, "value", f"{v:.6g}")
        else:
            _sub(parent, "value", v)

    def effect(self, item, name, eid, kind="motion", media="video", cat=None):
        flt = _sub(item, "filter")
        e = _sub(flt, "effect")
        _sub(e, "name", name)
        _sub(e, "effectid", eid)
        _sub(e, "effectcategory", cat or kind)
        _sub(e, "effecttype", kind)
        _sub(e, "mediatype", media)
        return e

    def motion(self, item, c, start):
        tf = c.get("transform") or {}
        W, H = self.tl["width"], self.tl["height"]
        fit = _fit(c, W, H) if c["kind"] != "title" else 1.0
        sx, sy = tf.get("scale", 1.0), tf.get("scale_y", None)
        if sy is not None and T.plain(sy) != T.plain(sx):
            self.warnings.add(N_("不等比例縮放（用寬的比例）"))
        x, y, rot = tf.get("x", 0.0), tf.get("y", 0.0), tf.get("rotation", 0.0)
        if any(T.animated(v) or v != d for v, d in ((x, 0.0), (y, 0.0), (sx, 1.0), (rot, 0.0))) or abs(fit - 1) > 1e-9:
            e = self.effect(item, "Basic Motion", "basic")
            self.param(e, "scale", "Scale", sx, 0, 1000, lambda s: float(s * fit * 100), start)
            self.param(e, "rotation", "Rotation", rot, -8640, 8640, float, start)
            centre = T.combine(x if T.animated(x) else [[0, x]], y if T.animated(y) else [[0, y]], lambda a, b: (a, b)) \
                if T.animated(x) or T.animated(y) else (x, y)
            self.param(e, "center", "Center", centre, -100000, 100000, lambda p: (p[0] / 2, -p[1] / 2), start)
        op = tf.get("opacity", 1.0)
        if T.animated(op) or op != 1.0:
            e = self.effect(item, "Opacity", "opacity")
            self.param(e, "opacity", "opacity", op, 0, 100, lambda v: float(v * 100), start)

    def retime(self, item, c):
        if c.get("freeze"):
            self.warnings.add(N_("凍結幀"))
            return
        sp = c.get("speed", 1.0)
        if abs(sp - 1.0) < 1e-9 and not c.get("reverse"):
            return
        e = self.effect(item, "Time Remap", "timeremap")
        for pid, name, v in (("variablespeed", "variablespeed", 0), ("speed", "speed", float(sp * 100)),
                             ("reverse", "reverse", "TRUE" if c.get("reverse") else "FALSE"),
                             ("frameblending", "frameblending", "FALSE")):
            p = _sub(e, "parameter", authoringApp="PremierePro")
            _sub(p, "parameterid", pid)
            _sub(p, "name", name)
            self._value(p, v)

    def clip(self, track, c):
        if c["kind"] == "title":
            item = _sub(track, "generatoritem", id=self._id("generatoritem"))
            _sub(item, "name", c.get("name") or (c.get("text") or "")[:20] or "Text")
            _sub(item, "enabled", "TRUE")
            _sub(item, "duration", self.f(c["duration_us"]))
            _rate(item, self.fps)
            _sub(item, "start", self.f(c["start_us"]))
            _sub(item, "end", self.f(T.end(c)))
            _sub(item, "in", 0)
            _sub(item, "out", self.f(c["duration_us"]))
            e = self.effect(item, "Text", "Text", kind="generator", cat="Text")
            item.remove(item[-1])
            item.append(e)                            # (a generator's effect is its child, not in a filter)
            p = _sub(e, "parameter", authoringApp="PremierePro")
            _sub(p, "parameterid", "str")
            _sub(p, "name", "Text")
            _sub(p, "value", c.get("text") or "")
            self.motion(item, c, 0)
            return item
        item = _sub(track, "clipitem", id=self._id("clipitem"))
        _sub(item, "name", c.get("name") or paths.stem(c["path"]))
        _sub(item, "enabled", "TRUE")
        sp = 1.0 if c.get("freeze") else c.get("speed", 1.0)
        m = c.get("media") or {}
        if m.get("duration_us"):
            _sub(item, "duration", self.f(m["duration_us"] / sp))
        _rate(item, self.fps)
        _sub(item, "start", self.f(c["start_us"]))
        _sub(item, "end", self.f(T.end(c)))
        src_in = self.f(c.get("source_start_us", 0) / sp) if c["kind"] != "image" else 0
        _sub(item, "in", src_in)
        _sub(item, "out", src_in + self.f(c["duration_us"]))
        self.file(item, c)
        if c["kind"] == "audio":
            st = _sub(item, "sourcetrack")
            _sub(st, "mediatype", "audio")
            _sub(st, "trackindex", 1)
        if c["kind"] != "image":
            self.retime(item, c)
        if c["kind"] != "audio":
            self.motion(item, c, src_in)
        else:
            vol = c.get("volume", 1.0)
            if T.animated(vol) or vol != 1.0:
                e = self.effect(item, "Audio Levels", "audiolevels", kind="audiolevels", media="audio", cat="audiolevels")
                self.param(e, "level", "Level", vol, 0, 3.98109, float, src_in)
        return item

    def transition(self, track, at, before, d, kind, align=None):
        tr_ = _sub(track, "transitionitem")
        _sub(tr_, "start", self.f(at - before))
        _sub(tr_, "end", self.f(at - before + d))
        _sub(tr_, "alignment", align or ("center" if 0 < before < d else ("end" if before >= d else "start")))
        _rate(tr_, self.fps)
        e = _sub(tr_, "effect")
        if kind == "video":
            for tag, v in (("name", "Cross Dissolve"), ("effectid", "Cross Dissolve"), ("effectcategory", "Dissolve"),
                           ("effecttype", "transition"), ("mediatype", "video")):
                _sub(e, tag, v)
        else:
            for tag, v in (("name", "Cross Fade (+3dB)"), ("effectid", "KGAudioTransCrossFade3dB"), ("effecttype", "transition"),
                           ("mediatype", "audio")):
                _sub(e, tag, v)

    def track(self, parent, t):
        tr_ = _sub(parent, "track")
        prev = None
        for c in sorted(t["clips"], key=lambda c: c["start_us"]):
            if prev is not None and c["start_us"] < T.end(prev):
                continue
            x = c.get("transition")
            if x and prev is not None and T.end(prev) == c["start_us"]:
                d, align = x["duration_us"], x.get("align", "center")
                before = d // 2 if align == "center" else (d if align == "end" else 0)
                self.transition(tr_, c["start_us"], before, d, t["kind"])
            if t["kind"] == "audio" and c.get("fade_in_us"):
                self.transition(tr_, c["start_us"], 0, c["fade_in_us"], "audio", "start-black")
            self.clip(tr_, c)
            if t["kind"] == "audio" and c.get("fade_out_us"):
                self.transition(tr_, T.end(c), c["fade_out_us"], c["fade_out_us"], "audio", "end-black")
            prev = c
        _sub(tr_, "enabled", "TRUE" if t.get("enabled", True) else "FALSE")
        return tr_

    def run(self):
        tl = T.split_audio(self.tl)
        root = ET.Element("xmeml", version="5")
        seq = _sub(root, "sequence", id="sequence-1")
        _sub(seq, "name", tl.get("name") or "KiaseCut")
        _sub(seq, "duration", self.f(T.duration(tl)))
        _rate(seq, self.fps)
        media = _sub(seq, "media")
        video = _sub(media, "video")
        sc = _sub(_sub(video, "format"), "samplecharacteristics")
        _rate(sc, self.fps)
        _sub(sc, "width", tl["width"])
        _sub(sc, "height", tl["height"])
        _sub(sc, "pixelaspectratio", "square")
        for t in tl["tracks"]:
            if t["kind"] == "video":
                self.track(video, t)
        audio = _sub(media, "audio")
        for t in tl["tracks"]:
            if t["kind"] == "audio":
                self.track(audio, t)
        for m in tl["markers"]:
            mk = _sub(seq, "marker")
            _sub(mk, "name", m["name"])
            _sub(mk, "comment", "")
            _sub(mk, "in", self.f(m["t_us"]))
            _sub(mk, "out", -1)
        return root


def write(tl, path):
    w = Writer(tl)
    root = w.run()
    ET.indent(root)
    with open(path, "wb") as fh:
        fh.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n')
        fh.write(ET.tostring(root, encoding="utf-8"))
    return sorted(w.warnings)


# -- reading ------------------------------------------------------------------------------------------------
def _text(el, path, default=None):
    x = el.find(path) if el is not None else None
    return x.text.strip() if x is not None and x.text else default


def _num(el, path, default=0.0):
    try:
        return float(_text(el, path, default))
    except (TypeError, ValueError):
        return default


def _fps_of(el):
    r = el.find("rate") if el is not None else None
    if r is None:
        return None
    tb = _num(r, "timebase", 30.0)
    return tb * 1000 / 1001 if (_text(r, "ntsc", "FALSE") or "").upper() == "TRUE" else tb


class Reader:
    def __init__(self, root, base):
        self.base = base
        self.warnings = set()
        self.files = {}
        for f in root.iter("file"):
            if f.get("id") and f.find("pathurl") is not None:
                self.files[f.get("id")] = f

    def us(self, n):
        return T.us_of(n, self.fps)

    def params(self, item, eid):
        """{parameterid: (value element, [keyframe elements])} of the effect eid (effectid or name) on item."""
        for e in item.iter("effect"):
            if (_text(e, "effectid") or "").lower() == eid or (_text(e, "name") or "").lower() == eid:
                return {(_text(p, "parameterid") or "").lower(): p for p in e.findall("parameter")}
        return None

    def value(self, p, parse, start):
        """A number (parse of its value) or keys of a parameter element; key times from the clip's in point."""
        keys = p.findall("keyframe")
        if keys:
            return [[self.us(_num(k, "when") - start), parse(k.find("value"))] for k in keys]
        return parse(p.find("value"))

    def look(self, item, c, start):
        W, H = self.tl["width"], self.tl["height"]
        fit = _fit(c, W, H) if c["kind"] != "title" else 1.0
        num = lambda v: float(v.text) if v is not None and v.text else 0.0  # noqa: E731
        tf = {}
        ps = self.params(item, "basic")
        if ps:
            if "scale" in ps:
                tf["scale"] = T.scaled(self.value(ps["scale"], num, start), 1 / (100 * fit))
            if "rotation" in ps:
                tf["rotation"] = self.value(ps["rotation"], num, start)
            if "center" in ps:
                pair = lambda v: (_num(v, "horiz"), _num(v, "vert"))  # noqa: E731
                ctr = self.value(ps["center"], pair, start)
                if T.animated(ctr):
                    tf["x"] = [[t, p[0] * 2] for t, p in ctr]
                    tf["y"] = [[t, -p[1] * 2] for t, p in ctr]
                else:
                    tf["x"], tf["y"] = ctr[0] * 2, -ctr[1] * 2
        ps = self.params(item, "opacity")
        if ps and "opacity" in ps:
            tf["opacity"] = T.scaled(self.value(ps["opacity"], num, start), 0.01)
        if tf:
            c["transform"] = tf
        for e in item.iter("effect"):
            if (_text(e, "effectid") or "").lower() not in ("basic", "opacity", "timeremap", "audiolevels", "text", ""):
                self.warnings.add(N_("其他效果"))

    def clipitem(self, item, kind):
        start, end = _num(item, "start", -1), _num(item, "end", -1)
        cin, cout = _num(item, "in", 0), _num(item, "out", 0)
        if item.tag == "generatoritem":
            ps = self.params(item, "text")
            words = None
            if ps:
                words = _text(ps.get("str"), "value") if ps.get("str") is not None else None
            if words is None:
                self.warnings.add(N_("產生器片段（純色、色條…）"))
                return None
            c = T.new_clip("title", 0, 0, name=_text(item, "name", ""), text=words)
            c["_frames"] = (start, end, cin, cout)
            self.look(item, c, cin)
            return c
        f = item.find("file")
        f = self.files.get(f.get("id")) if f is not None else None
        if f is None:
            self.warnings.add(N_("沒有檔案的片段"))
            return None
        path = paths.from_url(_text(f, "pathurl", ""), self.base)
        mv = f.find("media/video/samplecharacteristics")
        media = {}
        if mv is not None:
            media = {"width": int(_num(mv, "width", 0)) or None, "height": int(_num(mv, "height", 0)) or None}
        fdur = _num(f, "duration", 0)
        ffps = _fps_of(f) or self.fps
        if fdur:
            media["duration_us"] = T.us_of(fdur, ffps)
        is_image = kind == "video" and (f.find("media/audio") is None and not fdur)
        c = T.new_clip("image" if is_image else kind, 0, 0, name=_text(item, "name", "") or paths.stem(path), path=path,
                       media={k: v for k, v in media.items() if v})
        c["_frames"] = (start, end, cin, cout)
        ps = self.params(item, "timeremap")
        sp = 1.0
        if ps:
            if "speed" in ps:
                sp = abs(_num(ps["speed"], "value", 100.0)) / 100 or 1.0
            if (_text(ps.get("reverse"), "value", "FALSE") or "").upper() == "TRUE":
                c["reverse"] = True
            if (_text(ps.get("variablespeed"), "value", "0") or "0").upper() not in ("0", "FALSE"):
                self.warnings.add(N_("曲線變速（換成平均速度）"))
        c["speed"] = sp
        c["source_start_us"] = int(round(self.us(cin) * sp)) if not is_image else 0
        if kind == "video":
            self.look(item, c, cin)
        else:
            ps = self.params(item, "audiolevels")
            if ps and "level" in ps:
                c["volume"] = self.value(ps["level"], lambda v: float(v.text) if v is not None and v.text else 1.0, cin)
        if (_text(item, "enabled", "TRUE") or "").upper() == "FALSE":
            return None
        return c

    def track(self, el, kind):
        items = []
        for x in el:
            if x.tag in ("clipitem", "generatoritem"):
                c = self.clipitem(x, kind)
                if c is not None:
                    items.append(("clip", c))
            elif x.tag == "transitionitem":
                s, e = _num(x, "start"), _num(x, "end")
                align = _text(x, "alignment", "center")
                cut = {"start": s, "start-black": s, "end": e, "end-black": e}.get(align, (s + e) / 2)
                items.append(("tr", {"start": s, "end": e, "cut": cut, "align": align}))
        # a clip next to a transition may have start / end -1: the transition's cut point
        for i, (k, c) in enumerate(items):
            if k != "clip":
                continue
            s, e, cin, cout = c.pop("_frames")
            if s < 0:
                s = next((x["cut"] for kk, x in reversed(items[:i]) if kk == "tr"), 0)
            if e < 0:
                e = next((x["cut"] for kk, x in items[i + 1:] if kk == "tr"), s + (cout - cin))
            c["start_us"], c["duration_us"] = self.us(s), self.us(e) - self.us(s)
        t = {"kind": kind, "name": "", "enabled": (_text(el, "enabled", "TRUE") or "").upper() != "FALSE", "clips": []}
        clips = [c for k, c in items if k == "clip"]
        t["clips"] = clips
        for k, x in items:
            if k != "tr":
                continue
            cut = self.us(x["cut"])
            d = self.us(x["end"]) - self.us(x["start"])
            after = next((c for c in clips if abs(c["start_us"] - cut) <= 1), None)
            before = next((c for c in clips if abs(T.end(c) - cut) <= 1), None)
            if x["align"] == "start-black" and after is not None:
                self._fade(after, kind, d, True)
            elif x["align"] == "end-black" and before is not None:
                self._fade(before, kind, d, False)
            elif after is not None and before is not None:
                after["transition"] = {"duration_us": d, "align": {"start": "start", "end": "end"}.get(x["align"], "center")}
        return t

    def _fade(self, c, kind, d, fade_in):
        if kind == "audio":
            c["fade_in_us" if fade_in else "fade_out_us"] = d
            return
        tf = c.setdefault("transform", {})
        op = tf.get("opacity", 1.0)
        if T.animated(op):
            self.warnings.add(N_("從黑場淡入淡出"))
            return
        n = c["duration_us"]
        tf["opacity"] = [[0, 0.0], [d, op]] if fade_in else [[max(n - d, 0), op], [n, 0.0]]

    def run(self, root):
        seq = root.find(".//sequence")
        if seq is None:
            raise ValueError("no sequence in this XML")
        self.fps = _fps_of(seq) or 30.0
        sc = seq.find("media/video/format/samplecharacteristics")
        w, h = (int(_num(sc, "width", 1920)), int(_num(sc, "height", 1080))) if sc is not None else (1920, 1080)
        self.tl = T.new(_text(seq, "name", ""), self.fps, w, h)
        if sc is None:
            self.tl["size_unknown"] = True
        for el in seq.findall("media/video/track"):
            self.tl["tracks"].append(self.track(el, "video"))
        seen = set()
        for el in seq.findall("media/audio/track"):
            t = self.track(el, "audio")
            keep = []
            for c in t["clips"]:                      # (Premiere writes a stereo clip as one clipitem per channel)
                k = (c.get("path"), c["start_us"], c["duration_us"], c.get("source_start_us"))
                if k not in seen:
                    seen.add(k)
                    keep.append(c)
            t["clips"] = keep
            if keep:
                self.tl["tracks"].append(t)
        for m in seq.findall("marker"):
            self.tl["markers"].append({"t_us": self.us(_num(m, "in")), "name": _text(m, "name", ""),
                                       "color": T.MARKER_COLORS["BLUE"]})
        T.join_audio(self.tl)
        return self.tl


def read(path):
    root = ET.parse(path).getroot()
    if root.tag != "xmeml":
        raise ValueError("not a Premiere / Final Cut Pro 7 XML file")
    r = Reader(root, os.path.dirname(os.path.abspath(path)))
    tl = r.run(root)
    return tl, sorted(r.warnings)
