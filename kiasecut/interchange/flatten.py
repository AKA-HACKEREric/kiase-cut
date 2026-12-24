"""A KiaseCut project's open timeline as a plain timeline (timeline.py) for the 交換專案 formats.

What other editors have no use for is left out and named in the warnings: effects, masks, blend modes, 3D, built-in
assets, shapes and the like. Compound clips and groups are taken apart (攤平): the clips inside go onto tracks of their
own next to the track they were on, at the times they show, with the compound's speed and opacity worked in.
"""
from .. import curves, layoutrun, project
from ..i18n import N_
from . import timeline as T

IDENTITY = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0}


class Flattener:
    def __init__(self, proj, level_id=None):
        self.p = proj
        self.level_id = level_id
        root = project.timeline(proj, level_id)
        self.W, self.H = int(root.get("width") or proj["width"]), int(root.get("height") or proj["height"])
        self.fps = float(proj.get("fps") or 30.0)
        self.warnings = set()

    def warn(self, text):
        self.warnings.add(text)

    # -- one clip ---------------------------------------------------------------------------------------
    def _speed(self, c, out):
        sc = c.get("speed_curve")
        if project.frozen(c) is not None:
            out["freeze"] = True
            out["source_start_us"] = int(project.frozen(c))
            out["speed"] = 1.0
            return
        out["speed"] = project.speed(c)
        if sc:
            pts = sc.get("points") or []
            vals = [s for _, s in pts]
            if vals and sc.get("reverse") and all(s < 0 for s in vals) and max(vals) - min(vals) < 1e-6:
                out["reverse"] = True                  # (倒放: a 可倒放 curve that is one speed below 0 all along)
            elif vals and max(vals) - min(vals) > 1e-6 or any(s <= 0 for s in vals):
                self.warn(N_("曲線變速（換成平均速度）"))

    def _look(self, c, out):
        """What of a picture clip other editors cannot have: warned of."""
        tf = layoutrun.plain(c).get("transform") or {}
        if c.get("effects"):
            self.warn(N_("效果、調色和節點效果"))
        if (c.get("mask") or {}).get("kind") and (c.get("mask") or {}).get("enabled", True):
            self.warn(N_("遮罩"))
        if c.get("blend") and c.get("blend") != "normal":
            self.warn(N_("混合模式"))
        if any(k in tf and tf[k] not in (0, 0.0) for k in ("pivot_x", "pivot_y", "anchor_x", "anchor_y")):
            self.warn(N_("中心點、錨點"))
        if curves.on(tf.get("flip_h")) or curves.on(tf.get("flip_v")):
            self.warn(N_("翻轉"))
        if project.has_corners(c):
            self.warn(N_("圓角"))
        if any(k in tf for k in ("z", "rot_x", "rot_y")) or (c.get("camera") or {}).get("on"):
            self.warn(N_("3D 和相機"))
        out["transform"] = {k: T.from_curve(tf.get(k, d), self.fps, c["duration_us"])
                            for k, d in (("x", 0.0), ("y", 0.0), ("scale", 1.0), ("rotation", 0.0), ("opacity", 1.0))}
        if "scale_y" in tf:
            out["transform"]["scale_y"] = T.from_curve(tf["scale_y"], self.fps, c["duration_us"])

    def _sound(self, c, out):
        if c.get("sound_effects"):
            self.warn(N_("聲音效果"))
        out["volume"] = T.from_curve(c.get("volume", 1.0), self.fps, c["duration_us"])
        for k in ("fade_in_us", "fade_out_us"):
            if c.get(k):
                out[k] = int(c[k])

    def clip(self, c):
        """The plain clip of a media or text clip (None: one other editors cannot have)."""
        kind = c.get("type")
        base = T.new_clip("title" if kind == "text" else kind, c["start_us"], c["duration_us"],
                          name=project.clip_name(c) if kind != "text" else (c.get("name") or ""),
                          source_start_us=int(c.get("source_start_us", 0)))
        tr_ = c.get("transition")
        if tr_ and tr_.get("duration_us"):
            base["transition"] = {"duration_us": int(tr_["duration_us"]), "align": tr_.get("align", "center")}
        if kind == "text":
            text = c.get("text") or {}
            base["text"] = text.get("content") if isinstance(text.get("content"), str) else ""
            base["style"] = {k: v for k, v in text.items() if k != "content"}
            self._look(c, base)
            return base
        if kind not in ("video", "image", "audio"):
            if kind == "filter":
                self.warn(N_("濾鏡片段"))
            else:
                self.warn(N_("形狀、路徑、模型和其他 KiaseCut 自己的片段"))
            return None
        if c.get("asset") or c.get("viz") or c.get("obs"):
            self.warn(N_("內建素材"))
            return None
        m = c.get("media") or {}
        if not m.get("path"):
            return None
        base["path"] = m["path"]
        base["media"] = {k: m[k] for k in ("width", "height", "duration_us") if m.get(k)}
        if kind != "image":
            self._speed(c, base)
            self._sound(c, base)
        if kind != "audio":
            self._look(c, base)
        return base

    # -- levels -----------------------------------------------------------------------------------------
    def level(self, tracks, place, lanes, audio_lanes):
        """Put the clips of tracks (a level, bottom track first) into lanes (lists of clips for picture tracks, one list
        per track) and audio_lanes; place(c) gives (start, duration, source shift, speed, opacity, gain) where clip c of
        this level shows in the timeline, or None when it does not show."""
        lane = 0
        for t in tracks:
            if t.get("reference"):
                continue
            if t["kind"] == "audio":
                into = []
                for c in t["clips"]:
                    self._put(c, place, into, None, muted=project.muted(t))
                if into:
                    audio_lanes.append((t.get("name") or "", not project.muted(t), into))
                continue
            if t.get("hidden"):
                continue
            here = [[]]
            for c in t["clips"]:
                self._put(c, place, here[0], here, muted=project.muted(t))
            for i, clips in enumerate(here):
                while len(lanes) <= lane + i:
                    lanes.append([])
                lanes[lane + i].extend(clips)
            lane += len(here)

    def _put(self, c, place, into, more, muted=False):
        got = place(c)
        if got is None:
            return
        start, dur, cut, rate, opacity, gain = got
        if c.get("type") in ("compound", "group"):
            self._open(c, place, into, more, got)
            return
        out = self.clip(c)
        if out is None:
            return
        out["start_us"], out["duration_us"] = start, dur
        if cut or rate != 1.0:
            out["source_start_us"] = int(out.get("source_start_us", 0) + cut * out.get("speed", 1.0))
            if out["kind"] != "image" and not out.get("freeze"):
                out["speed"] = out.get("speed", 1.0) * rate
            shift = -cut / rate
            for name, v in list((out.get("transform") or {}).items()):
                out["transform"][name] = T.retimed(v, 1 / rate, shift)
            if "volume" in out:
                out["volume"] = T.retimed(out["volume"], 1 / rate, shift)
            trimmed_end = cut + dur * rate < c["duration_us"] - 1
            for k, gone in (("fade_in_us", cut > 0), ("fade_out_us", trimmed_end)):
                if k in out:
                    out[k] = 0 if gone else int(round(out[k] / rate))
            if "transition" in out:
                out["transition"]["duration_us"] = int(round(out["transition"]["duration_us"] / rate))
        if opacity != 1.0 and "transform" in out:
            out["transform"]["opacity"] = T.scaled(out["transform"]["opacity"], opacity)
        if "volume" in out:
            out["volume"] = T.scaled(out["volume"], 0.0 if muted else gain)
        into.append(out)

    def _open(self, c, place, into, more, got):
        """A compound clip or group: its content onto lanes from this one up (more), its sound onto into's level."""
        start, dur, cut, rate, opacity, gain = got
        comp = c.get("compound") or {}
        if comp.get("static"):
            self.warn(N_("靜態片段和元件"))
            return
        tf = c.get("transform") or {}
        if any(T.from_curve(tf.get(k, d), self.fps, c["duration_us"]) != d for k, d in IDENTITY.items()) or "scale_y" in tf:
            self.warn(N_("複合片段和群組本身的位置、縮放、旋轉"))
        if c.get("effects") or (c.get("mask") or {}).get("kind"):
            self.warn(N_("效果、調色和節點效果"))
        if layoutrun.on(comp) and (layoutrun.group_varies(c) if c.get("type") == "group" else layoutrun.component_varies(c)):
            self.warn(N_("會隨時間變的自動排版（照圖層一開始的位置）"))
        if (comp.get("width"), comp.get("height")) not in ((None, None), (self.W, self.H)) \
                and c.get("type") == "compound":
            self.warn(N_("畫布大小和時間線不同的複合片段（裡面的位置照原本的數字）"))
        op = T.from_curve(tf.get("opacity", 1.0), self.fps, c["duration_us"])
        if T.animated(op):
            self.warn(N_("複合片段和群組的不透明度關鍵幀"))
            op = T.value(op, 0)
        vol = T.from_curve(c.get("volume", 1.0), self.fps, c["duration_us"])
        if T.animated(vol):
            self.warn(N_("複合片段的音量關鍵幀"))
            vol = T.value(vol, 0)
        if c.get("type") == "group":
            speed = 1.0
        else:
            speed = project.speed(c)
            if c.get("speed_curve") or project.frozen(c) is not None:
                self.warn(N_("複合片段的曲線變速和凍結幀"))
        src0 = c.get("source_start_us", 0) + cut * speed          # inner time at this clip's start
        lo, hi = src0, src0 + dur * speed * rate

        def inner(ic):
            a, b = max(ic["start_us"], lo), min(ic["start_us"] + ic["duration_us"], hi)
            if b - a < 1:
                return None
            k = rate * speed
            s = start + (a - lo) / k
            d = (b - a) / k
            return (int(round(s)), int(round(d)), int(a - ic["start_us"]), k, opacity * op, gain * vol)

        lanes, audio = [], []
        self.level(comp.get("tracks") or [], inner, lanes, audio)
        if more is None:                                         # (a compound clip on an audio track: its sound only)
            for _, _, clips in audio:
                into.extend(clips)
            return
        for i, clips in enumerate(lanes):
            while len(more) <= i:
                more.append([])
            more[i].extend(clips)
        self.audio_extra.extend(audio)

    def run(self):
        root = project.timeline(self.p, self.level_id)
        tl = T.new(root.get("name") or "", self.fps, self.W, self.H)
        if root.get("camera") and (root.get("camera") or {}).get("on"):
            self.warn(N_("3D 和相機"))
        whole = lambda c: (int(c["start_us"]), int(c["duration_us"]), 0, 1.0, 1.0, 1.0)  # noqa: E731
        videos, audios = [], []
        for t in root["tracks"]:
            if t.get("reference"):
                continue
            self.audio_extra = []
            if t["kind"] == "audio":
                clips = []
                for c in t["clips"]:
                    self._put(c, whole, clips, None, muted=project.muted(t))
                audios.append({"kind": "audio", "name": t.get("name") or "", "enabled": not project.muted(t), "clips": clips})
                for name, on, more in self.audio_extra:
                    audios.append({"kind": "audio", "name": name, "enabled": on, "clips": more})
                continue
            lanes = [[]]
            if not t.get("hidden"):
                for c in t["clips"]:
                    self._put(c, whole, lanes[0], lanes, muted=project.muted(t))
            for i, clips in enumerate(lanes):
                name = t.get("name") or ""
                videos.append({"kind": "video", "name": name if i == 0 else f"{name} {i + 1}", "enabled": not t.get("hidden"),
                               "clips": clips})
            for name, on, clips in self.audio_extra:
                audios.append({"kind": "audio", "name": name, "enabled": on, "clips": clips})
        tl["tracks"] = videos + audios
        for t in tl["tracks"]:
            t["clips"].sort(key=lambda c: c["start_us"])
            _drop_orphan_transitions(t)
        tl["markers"] = [{"t_us": int(m["t_us"]), "name": m.get("name") or "", "color": m.get("color") or "#4c8dff"}
                         for m in sorted(root.get("markers") or [], key=lambda m: m["t_us"])]
        return tl


def _drop_orphan_transitions(track):
    """A transition only stays where a clip of the same track ends right where its clip starts."""
    prev = None
    for c in track["clips"]:
        if c.get("transition") and (prev is None or abs(T.end(prev) - c["start_us"]) > 1):
            del c["transition"]
        prev = c


def from_project(proj, level_id=None):
    """(plain timeline, [what was left out]) of the project's open timeline, or of compound level_id."""
    f = Flattener(proj, level_id)
    tl = f.run()
    return tl, sorted(f.warnings)
