"""MLT XML (.mlt): Shotcut's project file, which melt plays; Kdenlive's .kdenlive files are MLT too and are read.

Written the way Shotcut writes it: a black background playlist, one playlist per track (video tracks bottom first, then
the audio tracks, hidden from the picture), each clip its own producer (a timewarp one when it is sped up or played
backwards, a freeze filter for a held frame), qtblend / mix transitions layering the tracks. Position, scale,
rotation and opacity are an affine filter ("Size, Position & Rotate": its rect in pixels with opacity, fix_rotate_x
clockwise degrees), volume a volume filter (dB keyframes), fades Shotcut's fadeInVolume / fadeOutVolume filters, a
text a transparent colour producer with a dynamictext filter, a 交叉淡化 Shotcut's: a little tractor in the playlist
between the two clips holding both, with luma and mix transitions. Markers are Shotcut's shotcut:markers.

Read: that, Shotcut's own files and Kdenlive's (tracks made of two playlists, chains, qtblend / affine transforms,
volume filters, fades, guides). Other filters are named.
"""
import json
import math
import os
import re
import xml.etree.ElementTree as ET

from ..i18n import N_
from . import paths, timeline as T

SILENT_DB = -60.0


def _db(g):
    return SILENT_DB if g <= 0.001 else 20 * math.log10(g)


def _gain(db):
    return 0.0 if db <= SILENT_DB + 0.01 else 10 ** (db / 20)


def _prop(parent, name, value):
    p = ET.SubElement(parent, "property", name=name)
    p.text = str(value)
    return p


def _props(el):
    return {p.get("name"): (p.text or "") for p in el.findall("property")}


def _num(s, default=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


# -- writing ------------------------------------------------------------------------------------------------
class Writer:
    def __init__(self, tl):
        self.tl = tl
        self.fps = tl["fps"]
        self.root = ET.Element("mlt", LC_NUMERIC="C", version="7.0.0", title=tl.get("name") or "KiaseCut",
                               producer="main_bin")
        r = T.rate(self.fps)
        W, H = tl["width"], tl["height"]
        g = math.gcd(W, H)
        ET.SubElement(self.root, "profile", description="KiaseCut", width=str(W), height=str(H), progressive="1",
                      sample_aspect_num="1", sample_aspect_den="1", display_aspect_num=str(W // g),
                      display_aspect_den=str(H // g), frame_rate_num=str(r.numerator), frame_rate_den=str(r.denominator),
                      colorspace="709")
        self.body = []
        self.on_entry = {}              # producer id: filters that go on its playlist entry
        self.n = 0
        self.warnings = set()

    def f(self, us):
        return T.frames(us, self.fps)

    def _id(self, kind):
        self.n += 1
        return f"{kind}{self.n}"

    def kf(self, v, fmt, scale=1.0):
        """An MLT animated property: "frame=value;..." of keys (clip frames), a plain value as it is."""
        if not T.animated(v):
            return fmt(v)
        return ";".join(f"{self.f(t * scale)}={fmt(x)}" for t, x in v)

    def producer(self, c):
        """(producer element, in frame, out frame) of clip c (out inclusive)."""
        n = max(1, self.f(c["duration_us"]))
        el = ET.Element("producer", id=self._id("producer"))
        sp = c.get("speed", 1.0)
        if c["kind"] == "title":
            _prop(el, "length", n)
            _prop(el, "resource", "#00000000")
            _prop(el, "mlt_service", "color")
            _prop(el, "kiasecut:title", "1")
            st = c.get("style") or {}
            if st:
                _prop(el, "kiasecut:style", json.dumps(st, ensure_ascii=False))
            flt = ET.SubElement(el, "filter", id=self._id("filter"))
            _prop(flt, "mlt_service", "dynamictext")
            _prop(flt, "argument", c.get("text") or "")
            _prop(flt, "geometry", f"0 0 {self.tl['width']} {self.tl['height']} 1")
            _prop(flt, "family", "Sans")
            _prop(flt, "size", round(float(st.get("size", 7.95)) * self.tl["height"] / 135))
            _prop(flt, "halign", "center")
            _prop(flt, "valign", "middle")
            _prop(flt, "shotcut:filter", "dynamicText")
            first = 0
        elif c["kind"] == "image":
            _prop(el, "length", n)
            _prop(el, "resource", c["path"])
            _prop(el, "mlt_service", "qimage")
            _prop(el, "ttl", 1)
            first = 0
        elif c.get("reverse") or (abs(sp - 1.0) > 1e-9 and not c.get("freeze")):
            v = -sp if c.get("reverse") else sp
            _prop(el, "resource", f"{v:g}:{c['path']}")
            _prop(el, "mlt_service", "timewarp")
            _prop(el, "warp_speed", f"{v:g}")
            _prop(el, "warp_resource", c["path"])
            m = c.get("media") or {}
            if m.get("duration_us"):
                _prop(el, "length", self.f(m["duration_us"] / sp) + 1)
            src = c.get("source_start_us", 0)
            if c.get("reverse"):                      # (a reversed producer's frame 0 is the source's end)
                first = self.f((m.get("duration_us") or 0) / sp - (src / sp + c["duration_us"])) if m.get("duration_us") else 0
                if not m.get("duration_us"):
                    self.warnings.add(N_("倒放"))
            else:
                first = self.f(src / sp)
        else:
            _prop(el, "resource", c["path"])
            _prop(el, "mlt_service", "avformat-novalidate")
            m = c.get("media") or {}
            if m.get("duration_us"):
                _prop(el, "length", self.f(m["duration_us"]) + 1)
            first = self.f(c.get("source_start_us", 0))
            if c.get("freeze"):                         # (on the playlist entry, not the producer: a freeze on the producer
                fl = ET.Element("filter", id=self._id("filter"))   # reads its own producer again, melt 7.22 deadlocks)
                self.on_entry.setdefault(el.get("id"), []).append(fl)
                _prop(fl, "mlt_service", "freeze")
                _prop(fl, "frame", 0)
                _prop(fl, "shotcut:filter", "freezeFrame")
        if c.get("name"):
            _prop(el, "shotcut:caption", c["name"])
        el.set("in", str(first))
        el.set("out", str(first + n - 1))
        if c["kind"] != "audio":
            self.transform(el, c, first, n)
        if c["kind"] in ("video", "audio"):
            self.sound(el, c, first, n)
        return el, first, first + n - 1

    def transform(self, el, c, first, n):
        tf = c.get("transform") or {}
        W, H = self.tl["width"], self.tl["height"]
        x, y, s = tf.get("x", 0.0), tf.get("y", 0.0), tf.get("scale", 1.0)
        rot, op = tf.get("rotation", 0.0), tf.get("opacity", 1.0)
        if "scale_y" in tf and T.plain(tf["scale_y"]) != T.plain(s):
            self.warnings.add(N_("不等比例縮放（用寬的比例）"))
        if not any(T.animated(v) or v != d for v, d in ((x, 0.0), (y, 0.0), (s, 1.0), (rot, 0.0), (op, 1.0))):
            return
        fl = ET.SubElement(el, "filter", id=self._id("filter"), **{"in": str(first), "out": str(first + n - 1)})
        _prop(fl, "mlt_service", "affine")
        _prop(fl, "shotcut:filter", "affineSizePosition")
        _prop(fl, "background", "color:#00000000")
        _prop(fl, "transition.fill", 1)
        _prop(fl, "transition.distort", 0)
        _prop(fl, "transition.halign", "center")
        _prop(fl, "transition.valign", "middle")
        if T.animated(x) or T.animated(y) or T.animated(s) or T.animated(op):
            ts = sorted({t for v in (x, y, s, op) if T.animated(v) for t, _ in v})
            keys = [[t, (T.value(x, t), T.value(y, t), T.value(s, t), T.value(op, t))] for t in ts]
        else:
            keys = (x, y, s, op)

        def rect(v):
            xx, yy, ss, oo = v
            w, h = W * ss, H * ss
            return f"{W / 2 + xx * W / 2 - w / 2:.6g} {H / 2 - yy * H / 2 - h / 2:.6g} {w:.6g} {h:.6g} {oo:.6g}"
        _prop(fl, "transition.rect", self.kf(keys, rect))
        _prop(fl, "transition.fix_rotate_x", self.kf(rot, lambda r: f"{r:.6g}"))
        _prop(fl, "transition.b_alpha", 1)

    def sound(self, el, c, first, n):
        vol = c.get("volume", 1.0)
        if T.animated(vol) or vol != 1.0:
            fl = ET.SubElement(el, "filter", id=self._id("filter"), **{"in": str(first), "out": str(first + n - 1)})
            _prop(fl, "mlt_service", "volume")
            _prop(fl, "shotcut:filter", "audioGain")
            _prop(fl, "level", self.kf(vol, lambda g: f"{_db(g):.4g}"))
        for k, name in (("fade_in_us", "fadeInVolume"), ("fade_out_us", "fadeOutVolume")):
            d = c.get(k)
            if not d:
                continue
            m = self.f(d)
            lo = first if name == "fadeInVolume" else first + max(n - m, 0)
            fl = ET.SubElement(el, "filter", id=self._id("filter"), **{"in": str(lo), "out": str(lo + m - 1)})
            _prop(fl, "mlt_service", "volume")
            _prop(fl, "shotcut:filter", name)
            _prop(fl, "level", f"0=-60;{m - 1}=0" if name == "fadeInVolume" else f"0=0;{m - 1}=-60")
            _prop(fl, "shotcut:animIn" if name == "fadeInVolume" else "shotcut:animOut", m)
            _prop(fl, "window", 75)
            _prop(fl, "max_gain", "20dB")

    def playlist(self, t, idx):
        pl = ET.Element("playlist", id=f"playlist{idx}")
        _prop(pl, "shotcut:video" if t["kind"] == "video" else "shotcut:audio", 1)
        _prop(pl, "shotcut:name", t.get("name") or ("V" if t["kind"] == "video" else "A") + str(idx))
        clips = sorted(t["clips"], key=lambda c: c["start_us"])
        self._carry = 0
        prods = []
        for c in clips:
            prods.append(self.producer(c))
        at = 0
        i = 0
        while i < len(clips):
            c = clips[i]
            el, a, b = prods[i]
            cut_in = self._carry                       # frames of c already shown in the transition before it
            self._carry = 0
            eff = c["start_us"] + T.us_of(cut_in, self.fps)
            if eff < at - 1:                            # (overlaps: cannot be in one playlist)
                i += 1
                continue
            nxt = clips[i + 1] if i + 1 < len(clips) else None
            if self.f(eff) > self.f(at):
                ET.SubElement(pl, "blank", length=str(self.f(eff) - self.f(at)))
                at = eff
            if el not in self.body:                    # (the clip after a transition was put in with it)
                self.body.append(el)
            end_trim = 0
            mix = None
            if nxt is not None and nxt.get("transition") and T.end(c) == nxt["start_us"]:
                d, align = nxt["transition"]["duration_us"], nxt["transition"].get("align", "center")
                before = d // 2 if align == "center" else (d if align == "end" else 0)
                fb, fd = self.f(before), self.f(d)
                end_trim = fb
                mix = (fb, fd)
            entry = ET.SubElement(pl, "entry", producer=el.get("id"), **{"in": str(a + cut_in), "out": str(b - end_trim)})
            entry.extend(self.on_entry.get(el.get("id"), []))
            at = T.end(c) - T.us_of(end_trim, self.fps)
            if mix is not None:
                fb, fd = mix
                el2, a2, b2 = prods[i + 1]
                self.body.append(el2)
                tr_ = ET.Element("tractor", id=self._id("tractor"))
                _prop(tr_, "shotcut:transition", "lumaMix")
                _prop(tr_, "kiasecut:align", nxt["transition"].get("align", "center"))
                _prop(tr_, "kiasecut:before", fb)
                ta = ET.SubElement(tr_, "track", producer=el.get("id"), **{"in": str(b - fb + 1), "out": str(b - fb + fd)})
                tb = ET.SubElement(tr_, "track", producer=el2.get("id"), **{"in": str(a2 - fb), "out": str(a2 - fb + fd - 1)})
                del ta, tb
                lu = ET.SubElement(tr_, "transition", id=self._id("transition"), out=str(fd - 1))
                _prop(lu, "a_track", 0)
                _prop(lu, "b_track", 1)
                _prop(lu, "mlt_service", "luma")
                _prop(lu, "factory", "loader")
                mx = ET.SubElement(tr_, "transition", id=self._id("transition"), out=str(fd - 1))
                _prop(mx, "a_track", 0)
                _prop(mx, "b_track", 1)
                _prop(mx, "start", -1)
                _prop(mx, "accepts_blanks", 1)
                _prop(mx, "mlt_service", "mix")
                self.body.append(tr_)
                ET.SubElement(pl, "entry", producer=tr_.get("id"), **{"in": "0", "out": str(fd - 1)})
                self._carry = fd - fb                 # (the next clip's first frames were in the transition)
                at = nxt["start_us"] + T.us_of(fd - fb, self.fps)
            i += 1
        if not t.get("enabled", True):
            _prop(pl, "kiasecut:off", 1)
        return pl

    def run(self):
        tl = self.tl
        total = max(1, self.f(T.duration(tl)))
        black = ET.Element("producer", id="black", **{"in": "0", "out": str(total - 1)})
        _prop(black, "length", total)
        _prop(black, "resource", "0")
        _prop(black, "mlt_service", "color")
        _prop(black, "set.test_audio", 0)
        bg = ET.Element("playlist", id="background")
        ET.SubElement(bg, "entry", producer="black", **{"in": "0", "out": str(total - 1)})
        bin_ = ET.Element("playlist", id="main_bin")
        _prop(bin_, "xml_retain", 1)
        vids = [t for t in tl["tracks"] if t["kind"] == "video"]
        auds = [t for t in tl["tracks"] if t["kind"] == "audio"]
        pls = [self.playlist(t, i) for i, t in enumerate(vids + auds)]
        tractor = ET.Element("tractor", id="tractor0", title=tl.get("name") or "KiaseCut", **{"in": "0", "out": str(total - 1)})
        _prop(tractor, "shotcut", 1)
        if tl["markers"]:
            ms = ET.SubElement(tractor, "properties", name="shotcut:markers")
            for i, m in enumerate(tl["markers"]):
                one = ET.SubElement(ms, "properties", name=str(i))
                _prop(one, "text", m["name"])
                _prop(one, "start", self.f(m["t_us"]))
                _prop(one, "end", self.f(m["t_us"]))
                _prop(one, "color", m["color"])
        ET.SubElement(tractor, "track", producer="background")
        for t, pl in zip(vids + auds, pls):
            tr_ = ET.SubElement(tractor, "track", producer=pl.get("id"))
            if t["kind"] == "audio":
                tr_.set("hide", "video")
            elif not t.get("enabled", True):
                tr_.set("hide", "both")
        for i, t in enumerate(vids + auds, start=1):
            mx = ET.SubElement(tractor, "transition", id=self._id("transition"))
            _prop(mx, "a_track", 0)
            _prop(mx, "b_track", i)
            _prop(mx, "mlt_service", "mix")
            _prop(mx, "always_active", 1)
            _prop(mx, "sum", 1)
            if t["kind"] == "video":
                bl = ET.SubElement(tractor, "transition", id=self._id("transition"))
                _prop(bl, "a_track", 0)
                _prop(bl, "b_track", i)
                _prop(bl, "version", "0.1")
                _prop(bl, "mlt_service", "qtblend")
                _prop(bl, "threads", 0)
                _prop(bl, "disable", 0)
        self.root.append(bin_)
        self.root.append(black)
        self.root.append(bg)
        for el in self.body:
            self.root.append(el)
        for pl in pls:
            self.root.append(pl)
        self.root.append(tractor)
        return self.root


def write(tl, path):
    w = Writer(tl)
    root = w.run()
    ET.indent(root)
    with open(path, "wb") as fh:
        fh.write(b'<?xml version="1.0" standalone="no"?>\n')
        fh.write(ET.tostring(root, encoding="utf-8"))
    return sorted(w.warnings)


# -- reading ------------------------------------------------------------------------------------------------
CLOCK = re.compile(r"^(\d+):(\d\d):(\d\d)([.,]\d+)?$")
SMPTE = re.compile(r"^(\d+):(\d\d):(\d\d)[:;](\d\d)$")


class Reader:
    def __init__(self, root, base):
        self.base = base
        self.warnings = set()
        self.els = {el.get("id"): el for el in root if el.get("id")}
        prof = root.find("profile")
        if prof is not None and prof.get("frame_rate_num"):
            self.fps = _num(prof.get("frame_rate_num"), 30) / max(_num(prof.get("frame_rate_den"), 1), 1)
            self.size = (int(prof.get("width") or 1920), int(prof.get("height") or 1080))
        else:
            self.fps, self.size = 30.0, None

    def frames(self, s):
        """Frames of an MLT time: frames, "hh:mm:ss.mmm" or "hh:mm:ss:ff"."""
        s = (s or "0").strip()
        m = SMPTE.match(s)
        if m:
            h, mi, se, f = (int(x) for x in m.groups())
            return int(round((h * 3600 + mi * 60 + se) * self.fps)) + f
        m = CLOCK.match(s)
        if m:
            secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + float((m.group(4) or "0").replace(",", "."))
            return int(round(secs * self.fps))
        return int(round(_num(s)))

    def us(self, n):
        return T.us_of(n, self.fps)

    def anim(self, text, parse):
        """A plain value or keys [[clip us, value]] of an MLT animated property."""
        text = (text or "").strip()
        if "=" not in text:
            return parse(text)
        keys = []
        for part in text.split(";"):
            if "=" not in part:
                continue
            t, v = part.split("=", 1)
            t = t.rstrip("~|-$<>!ia")                  # (keyframe kinds: smooth, held, ... as straight lines)
            keys.append([self.us(self.frames(t)), parse(v)])
        return keys

    def rect(self, s, W, H):
        nums = [float(x) for x in re.findall(r"-?[\d.]+(?:e-?\d+)?", s or "")]
        pct = "%" in (s or "")
        while len(nums) < 5:
            nums.append(1.0 if len(nums) == 4 else 0.0)
        x, y, w, h, o = nums[:5]
        if pct:
            x, y, w, h, o = x * W / 100, y * H / 100, w * W / 100, h * H / 100, o / 100 if o > 1 else o
        return x, y, w, h, o

    def look(self, el, c, start):
        """Transform / volume / fades of a producer's filters (start: the entry's in frame: key times are from there)."""
        W, H = self.tl["width"], self.tl["height"]
        for fl in el.findall("filter"):
            p = _props(fl)
            svc = p.get("mlt_service", "")
            sc = p.get("shotcut:filter", "") or p.get("kdenlive_id", "")
            off = self.us(self.frames(fl.get("in")) - start) if fl.get("in") else -self.us(start)
            shift = lambda v, off=off: [[t + off, x] for t, x in v] if T.animated(v) else v  # noqa: E731
            if svc in ("affine", "qtblend") and c["kind"] != "audio":
                text = p.get("transition.rect") or p.get("rect") or ""
                rot = p.get("transition.fix_rotate_x") or p.get("rotation") or "0"
                m = c.get("media") or {}
                mw, mh = m.get("width") or W, m.get("height") or H
                fit = min(W / mw, H / mh) if c["kind"] != "title" else 1.0
                distort = p.get("transition.distort", p.get("distort", "0")) == "1"

                def conv(s):
                    x, y, w, h, o = self.rect(s, W, H)
                    if svc == "qtblend" and not distort:      # (Kdenlive's rect: the picture's own box)
                        s_ = w / (mw * fit) if mw else 1.0
                    else:                                     # (fitted into the rect)
                        s_ = min(w / W, h / H)
                    cx, cy = x + w / 2, y + h / 2
                    return ((cx - W / 2) / (W / 2), (H / 2 - cy) / (H / 2), s_, o)
                v = self.anim(text, conv)
                tf = c.setdefault("transform", {})
                if T.animated(v):
                    v = shift(v)
                    for i, k in enumerate(("x", "y", "scale", "opacity")):
                        tf[k] = T.plain([[t, x[i]] for t, x in v])
                else:
                    tf.update(x=v[0], y=v[1], scale=v[2], opacity=v[3])
                r = shift(self.anim(rot, lambda s: _num(s)))
                if T.animated(r) or r:
                    tf["rotation"] = r
            elif svc == "volume" and c["kind"] != "image":
                if sc in ("fadeInVolume", "fadein"):
                    c["fade_in_us"] = self.us(self.frames(fl.get("out") or "0") - self.frames(fl.get("in") or "0") + 1)
                elif sc in ("fadeOutVolume", "fadeout"):
                    c["fade_out_us"] = self.us(self.frames(fl.get("out") or "0") - self.frames(fl.get("in") or "0") + 1)
                elif p.get("level") is not None:
                    c["volume"] = shift(self.anim(p["level"], lambda s: _gain(_num(s))))
                elif p.get("gain") is not None:
                    c["volume"] = shift(self.anim(p["gain"], lambda s: _num(s, 1.0)))
            elif svc == "freeze":
                c["freeze"] = True
            elif svc == "dynamictext" or svc.startswith("loudness") or svc in ("audiolevel", "panner", "audiochannels",
                                                                             "audiomap", "fieldorder", "avfilter.yadif"):
                continue
            else:
                self.warnings.add(N_("其他效果"))

    def clip(self, pid, a, b):
        """The plain clip of producer pid shown from its frame a to b (inclusive); None when it is no media."""
        el = self.els.get(pid)
        if el is None:
            return None
        p = _props(el)
        svc = p.get("mlt_service", "")
        res = p.get("resource", "")
        n = b - a + 1
        name = p.get("shotcut:caption") or p.get("kdenlive:clipname") or ""
        if svc == "color":
            if p.get("kiasecut:title") or any(_props(f).get("mlt_service") == "dynamictext" for f in el.findall("filter")):
                text = next((_props(f).get("argument", "") for f in el.findall("filter")
                             if _props(f).get("mlt_service") == "dynamictext"), "")
                c = T.new_clip("title", 0, self.us(n), name=name, text=text)
                if p.get("kiasecut:style"):
                    try:
                        c["style"] = json.loads(p["kiasecut:style"])
                    except ValueError:
                        pass
                self.look(el, c, a)
                return c
            if res not in ("0", "black", "#000000", "#ff000000", "0x000000ff"):
                self.warnings.add(N_("產生器片段（純色、色條…）"))
            return None
        if svc == "kdenlivetitle":
            self.warnings.add(N_("Kdenlive 標題（只帶文字）"))
            xmldata = p.get("xmldata", "")
            words = " ".join(re.findall(r"<content[^>]*>([^<]*)</content>", xmldata))
            c = T.new_clip("title", 0, self.us(n), name=name, text=words)
            self.look(el, c, a)
            return c
        sp, rev = 1.0, False
        if svc == "timewarp":
            v = _num(p.get("warp_speed") or res.split(":", 1)[0], 1.0)
            path = p.get("warp_resource") or (res.split(":", 1)[1] if ":" in res else res)
            sp, rev = abs(v) or 1.0, v < 0
        else:
            path = res
        if not path or svc in ("blank", "tractor", "playlist"):
            return None
        path = paths.from_url(path, self.base)
        kind = "image" if svc in ("qimage", "pixbuf") or p.get("ttl") else "video"
        length = self.frames(p.get("length")) if p.get("length") else 0
        media = {}
        if p.get("meta.media.width"):
            media = {"width": int(_num(p["meta.media.width"])), "height": int(_num(p.get("meta.media.height")))}
        if length and kind != "image":
            media["duration_us"] = int(round(self.us(length - 1) * sp))
        if p.get("kdenlive:clip_type") == "1" or p.get("meta.media.nb_streams") and not p.get("meta.media.width"):
            kind = "audio"
        c = T.new_clip(kind, 0, self.us(n), name=name or paths.stem(path), path=path, media=media)
        if kind != "image":
            c["speed"] = sp
            if rev:
                c["reverse"] = True
                tot = media.get("duration_us")
                c["source_start_us"] = max(0, int(round(tot - (self.us(a) * sp) - self.us(n) * sp))) if tot else 0
            else:
                c["source_start_us"] = int(round(self.us(a) * sp))
        self.look(el, c, a)
        return c

    def track_of(self, pl, kind, name):
        """A playlist as a track."""
        t = {"kind": kind, "name": name, "enabled": not _props(pl).get("kiasecut:off"), "clips": []}
        at = 0
        prev = None
        carry = 0
        for x in pl:
            if x.tag == "blank":
                at += self.frames(x.get("length"))
                prev = None
                continue
            if x.tag != "entry":
                continue
            a, b = self.frames(x.get("in")), self.frames(x.get("out"))
            n = b - a + 1
            el = self.els.get(x.get("producer"))
            if el is not None and el.tag == "tractor":
                # Shotcut's transition: two tracks of the clips before and after it, mixed
                trs = el.findall("track")
                tp = _props(el)
                align = tp.get("kiasecut:align")
                if prev is not None and len(trs) == 2:
                    nxt_id = trs[1].get("producer")
                    before = int(_num(tp["kiasecut:before"])) if tp.get("kiasecut:before") else \
                        {"end": n, "start": 0}.get(align, n // 2)
                    # the outgoing clip plays on to the cut, the incoming one starts at the cut
                    prev["duration_us"] += self.us(before)
                    carry = (nxt_id, n - before, n)
                at += n
                continue
            if el is not None and el.tag == "playlist" or el is None:
                at += n
                continue
            c = self.clip(x.get("producer"), a, b)
            if c is not None and c["kind"] == "video" and any(_props(f).get("mlt_service") == "freeze" for f in x.findall("filter")):
                c["freeze"] = True                      # (a freeze on the entry, as KiaseCut writes it)
            if c is not None and kind == "audio" and c["kind"] == "video":
                c["kind"] = "audio"
                c.pop("transform", None)
            if c is not None and kind == "video" and c["kind"] == "audio":
                c = None
            if c is not None:
                c["start_us"] = self.us(at)
                if carry and carry[0] == x.get("producer"):
                    _, back, d = carry
                    c["start_us"] -= self.us(back)
                    c["duration_us"] += self.us(back)
                    if c["kind"] != "image" and not c.get("freeze"):
                        c["source_start_us"] = max(0, c["source_start_us"] - int(round(self.us(back) * c.get("speed", 1.0))))
                    for k, v in list((c.get("transform") or {}).items()):
                        c["transform"][k] = T.retimed(v, 1, self.us(back))
                    if "volume" in c:
                        c["volume"] = T.retimed(c["volume"], 1, self.us(back))
                    al = "end" if back == 0 else ("start" if back == d else "center")
                    c["transition"] = {"duration_us": self.us(d), "align": al}
                t["clips"].append(c)
            carry = 0
            prev = c
            at += n
        return t

    def tracks_of(self, tractor):
        """Picture and sound tracks of a tractor, bottom first; tractors inside (Kdenlive's tracks, sequences) opened."""
        out = []
        for tr_ in tractor.findall("track"):
            el = self.els.get(tr_.get("producer"))
            if el is None:
                continue
            hide = tr_.get("hide") or ""
            if el.tag == "playlist":
                p = _props(el)
                if el.get("id") in ("background", "main_bin") or not any(e.tag == "entry" for e in el):
                    if not any(e.tag == "entry" for e in el):
                        continue
                if all(self._is_black(e.get("producer")) for e in el if e.tag == "entry"):
                    continue
                audio = hide == "video" or p.get("shotcut:audio") == "1" or p.get("kdenlive:audio_track") == "1"
                name = p.get("shotcut:name") or p.get("kdenlive:track_name") or ""
                t = self.track_of(el, "audio" if audio else "video", name)
                if hide == "both":
                    t["enabled"] = False
                out.append(t)
            elif el.tag == "tractor":
                p = _props(el)
                inner = self.tracks_of(el)
                if p.get("kdenlive:audio_track") == "1" or hide == "video":
                    for t in inner:
                        t["kind"] = "audio"
                        t["name"] = t["name"] or p.get("kdenlive:track_name", "")
                elif p.get("kdenlive:track_name") is not None:
                    for t in inner:
                        t["name"] = t["name"] or p.get("kdenlive:track_name", "")
                out.extend(t for t in inner if t["clips"])
            elif el.tag in ("producer", "chain") and not self._is_black(el.get("id")):
                self.warnings.add(N_("其他效果"))
        return out

    def _is_black(self, pid):
        el = self.els.get(pid)
        if el is None:
            return False
        p = _props(el)
        return p.get("mlt_service") == "color" and p.get("resource", "") in ("0", "black", "#000000", "#ff000000") \
            and not p.get("kiasecut:title")

    def markers(self, root, top):
        out = []
        for ms in top.findall("properties"):
            if ms.get("name") == "shotcut:markers":
                for one in ms.findall("properties"):
                    p = _props(one)
                    out.append({"t_us": self.us(self.frames(p.get("start"))), "name": p.get("text", ""),
                                "color": p.get("color") or T.MARKER_COLORS["BLUE"]})
        for el in root.iter():
            for key in ("kdenlive:docproperties.guides", "kdenlive:sequenceproperties.guides"):
                text = _props(el).get(key) if el.tag in ("playlist", "tractor") else None
                if text:
                    try:
                        for g in json.loads(text):
                            out.append({"t_us": self.us(int(g.get("pos", 0))), "name": g.get("comment", ""),
                                        "color": T.MARKER_COLORS["BLUE"]})
                    except (ValueError, TypeError, AttributeError):
                        pass
        seen, keep = set(), []
        for m in sorted(out, key=lambda m: m["t_us"]):
            if m["t_us"] not in seen:
                seen.add(m["t_us"])
                keep.append(m)
        return keep

    def run(self, root):
        tractors = [el for el in root if el.tag == "tractor"]
        if not tractors:
            raise ValueError("no timeline in this MLT file")
        top = tractors[-1]
        name = root.get("title") or top.get("title") or ""
        W, H = self.size or (1920, 1080)
        self.tl = T.new(name, self.fps, W, H)
        if self.size is None:
            self.tl["size_unknown"] = True
        tracks = self.tracks_of(top)
        vids = [t for t in tracks if t["kind"] == "video"]
        auds = [t for t in tracks if t["kind"] == "audio"]
        self.tl["tracks"] = vids + auds
        self.tl["markers"] = self.markers(root, top)
        kdenlive = any(_props(el).get("kdenlive:audio_track") for el in root if el.tag in ("playlist", "tractor"))
        if kdenlive:                                   # (Kdenlive splits a video's sound onto an audio track)
            T.join_audio(self.tl)
        return self.tl


def read(path):
    root = ET.parse(path).getroot()
    if root.tag != "mlt":
        raise ValueError("not an MLT file")
    r = Reader(root, os.path.dirname(os.path.abspath(path)))
    tl = r.run(root)
    return tl, sorted(r.warnings)
