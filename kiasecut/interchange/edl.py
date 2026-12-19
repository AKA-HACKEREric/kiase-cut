"""EDL (CMX 3600): the oldest list of cuts, read by every editor.

One picture track and up to four sound channels (A, A2, A3, A4), each event a cut of one file: its source in / out and
where it goes (timecodes, non-drop, the record side from 01:00:00:00). The file is named in "* FROM CLIP NAME:" and
"* SOURCE FILE:" lines, speed in an M2 line (frames a second of the source; below 0 backwards, 0 a held frame), a
交叉淡化 is a D event (the overlap starts at the cut, as CMX has it), markers are "* LOC:" lines. Everything else
(position, opacity, volume, texts, the other picture tracks) cannot be written and is named.
"""
import os
import re

from ..i18n import N_
from . import paths, timeline as T

HOUR = 3600 * T.US
AUDIO = ("A", "A2", "A3", "A4")
EVENT = re.compile(r"^\s*(\d+)\s+(\S+)\s+(\S+)\s+(C|D|W\d+|K\s*[BO]?|KB|KO)\s+(\d+\s+)?"
                   r"(\d\d:\d\d:\d\d[:;]\d\d)\s+(\d\d:\d\d:\d\d[:;]\d\d)\s+(\d\d:\d\d:\d\d[:;]\d\d)\s+(\d\d:\d\d:\d\d[:;]\d\d)")
M2 = re.compile(r"^\s*M2\s+(\S+)\s+(-?[\d.]+)\s+(\d\d:\d\d:\d\d[:;]\d\d)")
LOC = re.compile(r"^\s*\*\s*LOC:\s*(\d\d:\d\d:\d\d[:;]\d\d)\s+(\w+)\s*(.*)$")


def tc(us, fps):
    tb, _ = T.ntsc(fps)
    n = T.frames(us, fps)
    f = n % tb
    s = n // tb
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{f:02d}"


def frames_of(text, fps):
    tb, _ = T.ntsc(fps)
    h, m, s, f = (int(x) for x in re.split("[:;]", text))
    return ((h * 60 + m) * 60 + s) * tb + f


# -- writing ------------------------------------------------------------------------------------------------
def _media_tracks(tl, warnings):
    """(the picture track to write, [sound tracks]) - the first picture track with files; the rest are named."""
    vids = [t for t in tl["tracks"] if t["kind"] == "video" and any(c["kind"] != "title" for c in t["clips"])]
    if len(vids) > 1:
        warnings.add(N_("多出來的畫面軌道（EDL 只有一條）"))
    if any(c["kind"] == "title" for t in tl["tracks"] for c in t["clips"]) or len(vids) > 1 and any(
            c["kind"] == "title" for t in vids[1:] for c in t["clips"]):
        warnings.add(N_("文字片段"))
    auds = [t for t in tl["tracks"] if t["kind"] == "audio" and t["clips"]]
    if len(auds) > len(AUDIO):
        warnings.add(N_("多出來的聲音軌道（EDL 最多四條）"))
    return (vids[0] if vids else None), auds[:len(AUDIO)]


def write(tl, path):
    fps = tl["fps"]
    warnings = set()
    vids = [t for t in tl["tracks"] if t["kind"] == "video" and any(c["kind"] != "title" for c in t["clips"])]
    keep = vids[:1]                                    # (only the written picture track's sound comes along)
    tl = T.split_audio(dict(tl, tracks=[t for t in tl["tracks"] if t["kind"] == "audio" or t in keep]))
    tl["tracks"] += [t for t in vids[1:]]               # (named as left out below)
    video, audios = _media_tracks(tl, warnings)
    lines = [f"TITLE: {tl.get('name') or 'KiaseCut'}", "FCM: NON-DROP FRAME", f"* KIASECUT FPS: {fps:g}", ""]
    n = 0
    events = []
    if video is not None:
        events += [("V", t) for t in [video]]
    events += [(ch, t) for ch, t in zip(AUDIO, audios)]
    for ch, t in events:
        prev = None
        for c in sorted(t["clips"], key=lambda c: c["start_us"]):
            if c["kind"] == "title" or (prev is not None and c["start_us"] < T.end(prev)):
                continue
            tf = c.get("transform") or {}
            if any(T.animated(v) or v != d for k, d in (("x", 0.0), ("y", 0.0), ("scale", 1.0), ("rotation", 0.0),
                                                        ("opacity", 1.0)) for v in [tf.get(k, d)]):
                warnings.add(N_("位置、縮放、旋轉、不透明度"))
            vol = c.get("volume", 1.0)
            if T.animated(vol) or vol != 1.0:
                warnings.add(N_("音量"))
            if c.get("fade_in_us") or c.get("fade_out_us"):
                warnings.add(N_("淡入淡出"))
            n += 1
            sp = c.get("speed", 1.0)
            dur = c["duration_us"]
            src = c.get("source_start_us", 0) if c["kind"] != "image" else 0
            start = c["start_us"]
            x = c.get("transition")
            trans = "C   "
            if x and prev is not None and T.end(prev) == c["start_us"]:
                d, align = x["duration_us"], x.get("align", "center")
                before = d // 2 if align == "center" else (d if align == "end" else 0)
                # CMX: the overlap starts at the cut, so the cut moves to where the overlap starts
                start -= before
                dur += before
                src = max(0, src - int(round(before * sp)))
                p = prev
                psrc = p.get("source_start_us", 0) + int(round((p["duration_us"] - before) * p.get("speed", 1.0)))
                lines.append(f"{n:03d}  AX       {ch:<5} C        {tc(psrc, fps)} {tc(psrc, fps)} "
                             f"{tc(start + HOUR, fps)} {tc(start + HOUR, fps)}")
                trans = f"D    {T.frames(d, fps):03d}"
                _shorten(lines, before, fps)
            first = src + int(round(dur * sp)) if c.get("reverse") else src
            lines.append(f"{n:03d}  AX       {ch:<5} {trans} {tc(first, fps)} {tc(first + dur, fps)} "
                         f"{tc(start + HOUR, fps)} {tc(start + dur + HOUR, fps)}")
            if c.get("freeze") or c.get("reverse") or abs(sp - 1.0) > 1e-9:
                v = 0.0 if c.get("freeze") else (-sp if c.get("reverse") else sp) * float(T.rate(fps))
                lines.append(f"M2   AX       {v:05.1f}    {tc(first, fps)}")
            lines.append(f"* FROM CLIP NAME: {os.path.basename(c['path'])}")
            lines.append(f"* SOURCE FILE: {c['path']}")
            lines.append("")
            prev = c
    for m in tl["markers"]:
        lines.append(f"* LOC: {tc(m['t_us'] + HOUR, fps)} {T.colour_name(m['color']):<7} {m['name']}")
    with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return sorted(warnings)


def _shorten(lines, before, fps):
    """The event written last ends `before` earlier (its record out and source out), for the dissolve after it."""
    if not before:
        return
    for i in range(len(lines) - 2, -1, -1):
        m = EVENT.match(lines[i])
        if m and m.group(4) != "C" or m and frames_of(m.group(9), fps) != frames_of(m.group(8), fps):
            f = T.frames(before, fps)
            so, ro = frames_of(m.group(7), fps) - f, frames_of(m.group(9), fps) - f
            lines[i] = lines[i][:m.start(7)] + _tcf(so, fps) + lines[i][m.end(7):m.start(9)] + _tcf(ro, fps) + lines[i][m.end(9):]
            return


def _tcf(n, fps):
    return tc(T.us_of(n, fps), fps)


# -- reading ------------------------------------------------------------------------------------------------
def read(path, fps=None):
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        text = fh.read()
    base = os.path.dirname(os.path.abspath(path))
    lines = text.splitlines()
    fps = fps or _guess_fps(lines)
    title = next((ln.split(":", 1)[1].strip() for ln in lines if ln.upper().startswith("TITLE:")), "")
    events, warnings, markers = [], set(), []
    for ln in lines:
        m = EVENT.match(ln)
        if m:
            events.append({"num": m.group(1), "reel": m.group(2), "ch": m.group(3).upper(), "tr": m.group(4).strip(),
                           "dur": int(m.group(5)) if m.group(5) else 0,
                           "src": [frames_of(m.group(6), fps), frames_of(m.group(7), fps)],
                           "rec": [frames_of(m.group(8), fps), frames_of(m.group(9), fps)], "notes": {}})
            continue
        m2 = M2.match(ln)
        if m2 and events:
            events[-1]["speed"] = float(m2.group(2))
            continue
        lc = LOC.match(ln)
        if lc:
            markers.append((frames_of(lc.group(1), fps), lc.group(2), lc.group(3).strip()))
            continue
        s = ln.strip()
        if s.startswith("*") and ":" in s and events:
            k, v = s[1:].split(":", 1)
            events[-1]["notes"][k.strip().upper()] = v.strip()
    if not events:
        raise ValueError("no events in this EDL")
    off = min(e["rec"][0] for e in events)
    tb, _ = T.ntsc(fps)
    hour = 3600 * tb
    off = (off // hour) * hour
    tl = T.new(title, fps)
    tl["size_unknown"] = True
    chans = {}
    for i, e in enumerate(events):
        if e["tr"] == "C" and e["rec"][0] == e["rec"][1]:
            continue                                   # (a dissolve's outgoing side: its clip is the event before)
        if e["tr"].startswith(("W", "K")):
            warnings.add(N_("劃像和鍵控轉場（換成交叉淡化）") if e["tr"].startswith("W") else N_("其他效果"))
        if e["reel"].upper() in ("BL", "BLK", "BLACK"):
            continue
        name = e["notes"].get("FROM CLIP NAME") or e["notes"].get("CLIP NAME") or e["reel"]
        src = e["notes"].get("SOURCE FILE") or ""
        p = paths.from_url(src, base) if src else paths.from_url(name, base)
        rec0, rec1 = e["rec"][0] - off, e["rec"][1] - off
        dur = T.us_of(rec1 - rec0, fps)
        if dur <= 0:
            continue
        c = T.new_clip("video", T.us_of(rec0, fps), dur, name=name, path=p, source_start_us=T.us_of(e["src"][0], fps))
        if "speed" in e:
            v = e["speed"] / float(T.rate(fps))
            if v == 0:
                c["freeze"] = True
            elif v < 0:
                c["reverse"], c["speed"] = True, -v
                c["source_start_us"] = max(0, c["source_start_us"] - int(round(dur * -v)))
            else:
                c["speed"] = v
        if e["tr"] != "C":
            c["transition"] = {"duration_us": T.us_of(e["dur"] or 0, fps), "align": "start"}
        kinds = []
        for part in e["ch"].split("/"):
            if part in ("V", "B"):
                kinds.append(("video", "V"))
            if part in ("B", "AA"):
                kinds.append(("audio", "A"))
            elif re.fullmatch(r"A\d*", part):
                kinds.append(("audio", part))
        for kind, key in kinds:
            x = dict(c, kind=kind)
            chans.setdefault((kind, key), []).append(x)
    for (kind, key) in sorted(chans, key=lambda k: (k[0] != "video", k[1])):
        tl["tracks"].append({"kind": kind, "name": key, "enabled": True, "clips": chans[(kind, key)]})
    tl["markers"] = [{"t_us": T.us_of(f - off, fps), "name": name, "color": T.colour_of(col)} for f, col, name in markers]
    T.join_audio(tl)
    return tl, sorted(warnings)


def _guess_fps(lines):
    """EDLs do not say their rate: the one KiaseCut wrote in a comment, else 60 when a timecode has a frame past 29, else
    30 (the import asks)."""
    for ln in lines:
        m = re.match(r"\s*\*\s*KIASECUT FPS:\s*([\d.]+)", ln)
        if m:
            return float(m.group(1))
    top = max((int(x) for ln in lines for x in re.findall(r"\d\d:\d\d:\d\d[:;](\d\d)", ln)), default=0)
    return 60.0 if top >= 30 else 30.0


def stated_fps(path):
    """The rate KiaseCut wrote into an EDL, or None (another program's: the import asks)."""
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        for ln in fh:
            m = re.match(r"\s*\*\s*KIASECUT FPS:\s*([\d.]+)", ln)
            if m:
                return float(m.group(1))
    return None
