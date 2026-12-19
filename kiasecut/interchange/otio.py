"""OpenTimelineIO (.otio): the JSON as OpenTimelineIO itself writes it, read and written here without the library.

Video tracks bottom first, then the audio tracks; a video's sound is a clip of its own on an audio track
(timeline.split_audio). Speed is a LinearTimeWarp (time_scalar below 0: played backwards, its source_range starting at the
first frame shown), a held frame a FreezeFrame; a 交叉淡化 an SMPTE_Dissolve. OTIO has no place for position, scale,
volume or fades: they are kept in each clip's metadata["kiasecut"], which other programs leave alone and KiaseCut reads
back; a text is a clip with a GeneratorReference (generator_kind "Text").
"""
import json
import os

from ..i18n import N_
from . import paths, timeline as T

NS = "kiasecut"


def _rt(us, rate):
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(rate), "value": float(T.frames(us, rate))}


def _tr(start_us, dur_us, rate):
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _rt(start_us, rate), "duration": _rt(dur_us, rate)}


def _us(rt):
    if not isinstance(rt, dict):
        return 0
    rate = float(rt.get("rate") or 1.0)
    return int(round(float(rt.get("value") or 0.0) * T.US / rate))


def _range(tr):
    if not isinstance(tr, dict):
        return None
    return _us(tr.get("start_time")), _us(tr.get("duration"))


def _item(schema, name="", **more):
    d = {"OTIO_SCHEMA": schema, "metadata": {}, "name": name}
    d.update(more)
    return d


# -- writing ------------------------------------------------------------------------------------------------
def _clip(c, rate):
    meta = {k: c[k] for k in ("transform", "volume", "fade_in_us", "fade_out_us", "style") if k in c}
    if c["kind"] == "title":
        ref = _item("GeneratorReference.1", "Text", generator_kind="Text", parameters={"text": c.get("text") or ""},
                    available_range=None)
        meta["text"] = c.get("text") or ""
        src = _tr(0, c["duration_us"], rate)
    else:
        m = c.get("media") or {}
        avail = _tr(0, m["duration_us"], rate) if m.get("duration_us") else None
        ref = _item("ExternalReference.1", paths.stem(c["path"]), target_url=paths.to_url(c["path"]), available_range=avail)
        if m.get("width"):
            ref["metadata"][NS] = {"width": m["width"], "height": m.get("height")}
        start = c.get("source_start_us", 0)
        if c.get("reverse"):
            start += int(round(c["duration_us"] * c.get("speed", 1.0)))
        src = _tr(start, c["duration_us"], rate)
    effects = []
    if c.get("freeze"):
        effects.append(_item("FreezeFrame.1", effect_name="FreezeFrame", time_scalar=0.0))
    elif c.get("reverse") or abs(c.get("speed", 1.0) - 1.0) > 1e-9:
        s = c.get("speed", 1.0)
        effects.append(_item("LinearTimeWarp.1", effect_name="LinearTimeWarp", time_scalar=-s if c.get("reverse") else s))
    meta["kind"] = c["kind"]
    return _item("Clip.2", c.get("name") or "", source_range=src, effects=effects, markers=[], enabled=True,
                 media_references={"DEFAULT_MEDIA": ref}, active_media_reference_key="DEFAULT_MEDIA",
                 metadata={NS: meta})


def _transition(c, rate):
    d, align = c["transition"]["duration_us"], c["transition"].get("align", "center")
    before = d // 2 if align == "center" else (d if align == "end" else 0)
    return _item("Transition.1", "Cross Dissolve", transition_type="SMPTE_Dissolve",
                 in_offset=_rt(before, rate), out_offset=_rt(d - before, rate))


def _track(t, rate):
    children, at = [], 0
    for c in sorted(t["clips"], key=lambda c: c["start_us"]):
        if c["start_us"] > at:
            children.append(_item("Gap.1", source_range=_tr(0, c["start_us"] - at, rate), effects=[], markers=[],
                                  enabled=True))
        elif c["start_us"] < at:                              # (overlaps: cannot be in one OTIO track)
            continue
        if c.get("transition") and children and children[-1]["OTIO_SCHEMA"] == "Clip.2":
            children.append(_transition(c, rate))
        children.append(_clip(c, rate))
        at = T.end(c)
    return _item("Track.1", t.get("name") or "", kind="Video" if t["kind"] == "video" else "Audio", children=children,
                 source_range=None, effects=[], markers=[], enabled=t.get("enabled", True))


def write(tl, path):
    """Write tl as an .otio file; returns what could not be written."""
    rate = T.rate(tl["fps"])
    tl = T.split_audio(tl)
    vids = [t for t in tl["tracks"] if t["kind"] == "video"]
    auds = [t for t in tl["tracks"] if t["kind"] == "audio"]
    markers = [_item("Marker.2", m["name"], marked_range=_tr(m["t_us"], 0, rate), color=T.colour_name(m["color"]),
                     comment="") for m in tl["markers"]]
    stack = _item("Stack.1", "tracks", children=[_track(t, rate) for t in vids + auds], source_range=None, effects=[],
                  markers=markers, enabled=True)
    doc = _item("Timeline.1", tl.get("name") or "", global_start_time=None, tracks=stack,
                metadata={NS: {"width": tl["width"], "height": tl["height"], "fps": tl["fps"]}})
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=4)
    return []


# -- reading ------------------------------------------------------------------------------------------------
class Reader:
    def __init__(self, base):
        self.base = base
        self.warnings = set()
        self.rate = None

    def clip(self, d, start):
        meta = (d.get("metadata") or {}).get(NS) or {}
        rng = _range(d.get("source_range"))
        refs = d.get("media_references") or {}
        ref = refs.get(d.get("active_media_reference_key") or "DEFAULT_MEDIA") or d.get("media_reference") or {}
        schema = ref.get("OTIO_SCHEMA", "")
        if rng is None:
            rng = _range(ref.get("available_range")) or (0, 0)
        src, dur = rng
        params = ref.get("parameters") or {}
        if schema.startswith("GeneratorReference") or meta.get("kind") == "title":
            text = meta.get("text", params.get("text") if isinstance(params.get("text"), str) else None)
            if text is None:
                self.warnings.add(N_("產生器片段（純色、色條…）"))
                return None
            c = T.new_clip("title", start, dur, name=d.get("name") or "", text=text)
            if isinstance(meta.get("style"), dict):
                c["style"] = meta["style"]
        else:
            url = ref.get("target_url") or ""
            if not url:
                self.warnings.add(N_("沒有檔案的片段"))
                return None
            path = paths.from_url(url, self.base)
            kind = meta.get("kind") if meta.get("kind") in ("video", "image", "audio") else None
            c = T.new_clip(kind or "video", start, dur, name=d.get("name") or paths.stem(path), path=path)
            media = {}
            avail = _range(ref.get("available_range"))
            if avail and avail[1]:
                media["duration_us"] = avail[1]
            size = (ref.get("metadata") or {}).get(NS) or {}
            if size.get("width"):
                media.update(width=int(size["width"]), height=int(size.get("height") or 0) or None)
            c["media"] = {k: v for k, v in media.items() if v}
            c["source_start_us"] = src
            for e in d.get("effects") or []:
                sch = e.get("OTIO_SCHEMA", "")
                if sch.startswith("FreezeFrame"):
                    c["freeze"] = True
                elif sch.startswith("LinearTimeWarp"):
                    s = float(e.get("time_scalar", 1.0))
                    if s == 0:
                        c["freeze"] = True
                    elif s < 0:
                        c["reverse"], c["speed"] = True, -s
                        c["source_start_us"] = max(0, src - int(round(dur * -s)))
                    else:
                        c["speed"] = s
                else:
                    self.warnings.add(N_("其他效果"))
        for k in ("transform", "volume", "fade_in_us", "fade_out_us"):
            if k in meta:
                c[k] = meta[k]
        if not d.get("enabled", True):
            return None
        return c

    def track(self, d):
        kind = "audio" if str(d.get("kind", "Video")).lower() == "audio" else "video"
        t = {"kind": kind, "name": d.get("name") or "", "enabled": d.get("enabled", True), "clips": []}
        at, pending = 0, None
        for ch in d.get("children") or []:
            sch = ch.get("OTIO_SCHEMA", "")
            if sch.startswith("Transition"):
                pending = (_us(ch.get("in_offset")), _us(ch.get("out_offset")))
                continue
            rng = _range(ch.get("source_range"))
            if sch.startswith("Gap"):
                at += rng[1] if rng else 0
                pending = None
                continue
            if sch.startswith(("Stack", "Track")):
                self.warnings.add(N_("巢狀的時間線（攤平前的複合片段）"))
                at += sum(_range(x.get("source_range"))[1] for x in ch.get("children") or [] if _range(x.get("source_range"))) \
                    if rng is None else rng[1]
                pending = None
                continue
            c = self.clip(ch, at)
            dur = rng[1] if rng else (c["duration_us"] if c else 0)
            if c is not None:
                if pending and t["clips"] and T.end(t["clips"][-1]) == at:
                    before, after = pending
                    d_ = before + after
                    align = "end" if after == 0 else ("start" if before == 0 else "center")
                    c["transition"] = {"duration_us": d_, "align": align}
                t["clips"].append(c)
            pending = None
            at += dur
        return t


def _rate_of(doc):
    """The timeline's frame rate: its own metadata's, else the first clip's."""
    meta = ((doc.get("metadata") or {}).get(NS) or {})
    if meta.get("fps"):
        return float(meta["fps"])
    stack = [doc.get("tracks") or {}]
    while stack:
        d = stack.pop()
        rng = d.get("source_range")
        if isinstance(rng, dict) and (rng.get("duration") or {}).get("rate"):
            return float(rng["duration"]["rate"])
        stack.extend(reversed(d.get("children") or []))
    gst = doc.get("global_start_time") or {}
    return float(gst.get("rate") or 30.0)


def read(path):
    """(plain timeline, warnings) of an .otio file."""
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if doc.get("OTIO_SCHEMA", "").startswith("SerializableCollection"):
        doc = next((x for x in doc.get("children") or [] if str(x.get("OTIO_SCHEMA", "")).startswith("Timeline")), None)
    if not doc or not str(doc.get("OTIO_SCHEMA", "")).startswith("Timeline"):
        raise ValueError("not an OpenTimelineIO timeline")
    meta = (doc.get("metadata") or {}).get(NS) or {}
    fps = _rate_of(doc)
    r = Reader(os.path.dirname(os.path.abspath(path)))
    tl = T.new(doc.get("name") or "", fps, meta.get("width") or 1920, meta.get("height") or 1080)
    stack = doc.get("tracks") or {}
    for d in stack.get("children") or []:
        if str(d.get("OTIO_SCHEMA", "")).startswith("Track"):
            tl["tracks"].append(r.track(d))
    for m in stack.get("markers") or []:
        rng = _range(m.get("marked_range")) or (0, 0)
        tl["markers"].append({"t_us": rng[0], "name": m.get("name") or "", "color": T.colour_of(m.get("color"))})
    T.join_audio(tl)
    if not meta.get("width"):
        tl["size_unknown"] = True
    return tl, sorted(r.warnings)
