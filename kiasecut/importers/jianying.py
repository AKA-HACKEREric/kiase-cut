"""Import a decrypted Jianying (剪映) draft_content.json into a KiaseCut project.

Jianying stores keyframe times relative to the material's time zero (clip start minus
source start); KiaseCut keeps them relative to the clip start.
"""
import json
import os
import re

from PIL import Image

from .. import assets, curves, edit, fx, project, textlayout, upright

# 剪映 writes a file it made inside the draft's folder (a 定格 still, say) with this in front
DRAFT_DIR = re.compile(r"^##_draftpath_placeholder_[^#]*_##")
DEFAULT_FPS = 30.0                  # older drafts name no frame rate
# 混合模式, by the name the draft keeps
MIX_MODES = {"正片叠底": "multiply", "滤色": "screen", "叠加": "overlay", "变暗": "darken", "变亮": "lighten",
             "颜色减淡": "color_dodge", "颜色加深": "color_burn", "强光": "hard_light", "柔光": "soft_light"}
BRIGHTNESS = 1.0                    # 亮度 added to a colour (0 - 1) at strength 1
BLUR_PX = 80.0                      # 模糊 effect: blur radius px (1080-high) at strength 1
BLACK_ID = "6971036565162167586"    # 剪映's 黑场 (素材庫 ▸ 热门)


def _kfs(seg):
    return {k["property_type"]: k["keyframe_list"]
            for k in seg.get("common_keyframes", []) if k.get("keyframe_list")}


def _all_white(path):
    """Whether the picture at path is opaque white all over."""
    try:
        with Image.open(path) as im:
            return all(lo == 255 for lo, _ in im.convert("RGBA").getextrema())
    except (OSError, ValueError):
        return False


class Importer:
    def __init__(self, draft, remap=(), folder=""):
        self.d = draft
        self.folder = folder.replace("\\", "/")
        self._src = None
        self.height = (draft.get("canvas_config") or {}).get("height", 1080)
        self.remap = list(remap)
        self.registry = {}
        self.warnings = []
        self._n = 0
        self._collect(draft)

    def _collect(self, draft):
        """Compound drafts may live in any ancestor's material lists."""
        for kind, lst in draft.get("materials", {}).items():
            if isinstance(lst, list):
                for x in lst:
                    if isinstance(x, dict) and "id" in x:
                        self.registry.setdefault(kind, {}).setdefault(x["id"], x)
                        if kind == "drafts" and x.get("draft"):
                            self._collect(x["draft"])

    def _mats(self, draft, kind):
        return {**self.registry.get(kind, {}),
                **{v["id"]: v for v in draft.get("materials", {}).get(kind, [])}}

    def _path(self, p):
        p = (p or "").replace("\\", "/")
        p = DRAFT_DIR.sub(lambda m: self.folder, p)
        for old, new in self.remap:
            if p.startswith(old):
                p = new + p[len(old):]
                break
        if p and self.folder and not os.path.exists(p):
            return self._kept().get(p.rsplit("/", 1)[-1].lower(), p)
        return p

    def _kept(self):
        """{file name: path} of the media kept for this draft in .SRC beside the drafts' folder, where a file whose
        recorded place has gone (the drafts were moved) is looked for."""
        if self._src is None:
            home, name = os.path.split(self.folder.rstrip("/"))
            self._src = {}
            for base, _, files in os.walk(os.path.join(home, ".SRC", name)):
                for f in files:
                    self._src.setdefault(f.lower(), os.path.join(base, f).replace("\\", "/"))
        return self._src

    def _detached(self):
        """The files whose sound was split off (分離音訊) somewhere in the draft, as the draft writes their paths."""
        return {a.get("path") for a in self.registry.get("audios", {}).values()
                if a.get("type") == "video_original_sound"}

    def _id(self):
        self._n += 1
        return f"c{self._n}"

    # -- per segment ----------------------------------------------------------------------
    def _param(self, kfs, ptype, static, shift):
        return curves.from_jianying(kfs[ptype], shift) if ptype in kfs else static

    def _transform(self, seg, kfs, shift, is_text, global_alpha=1.0):
        clip = seg.get("clip") or {}
        sc, tf = clip.get("scale", {}), clip.get("transform", {})
        alpha_key = "KFTypeGlobalAlpha" if is_text else "KFTypeAlpha"
        opacity = self._param(kfs, alpha_key, clip.get("alpha", 1.0) * global_alpha, shift)
        t = {
            "x": self._param(kfs, "KFTypePositionX", tf.get("x", 0.0), shift),
            "y": self._param(kfs, "KFTypePositionY", tf.get("y", 0.0), shift),
            # an empty uniform_scale still scales uniformly (checked against an export)
            "scale": self._param(kfs, "KFTypeScaleX", sc.get("x", 1.0), shift),
            "rotation": self._param(kfs, "KFTypeRotation", clip.get("rotation", 0.0), shift),
            "opacity": opacity,
        }
        if (seg.get("uniform_scale") or {}).get("on", True) is False:
            t["scale_y"] = self._param(kfs, "KFTypeScaleY", sc.get("y", 1.0), shift)
        flip = clip.get("flip") or {}
        if flip.get("horizontal"):
            t["flip_h"] = True
        if flip.get("vertical"):
            t["flip_v"] = True
        return t

    def _mask(self, m, kfs, shift):
        kind = m.get("resource_type")
        if kind not in ("line", "mirror", "circle", "rectangle"):
            self.warnings.append(f"mask {m.get('name')!r} ({kind}) not supported")
            return None
        cfg = m.get("config", {})
        p = lambda name, key, default: self._param(kfs, "KFTypeCommonMask" + name,
                                                   cfg.get(key, default), shift)
        return {"kind": kind, "invert": bool(cfg.get("invert")),
                "cx": p("PositionX", "centerX", 0.0), "cy": p("PositionY", "centerY", 0.0),
                "w": p("SizeWidth", "width", 1.0), "h": p("SizeHeight", "height", 1.0),
                "rotation": p("Rotation", "rotation", 0.0), "feather": p("Feather", "feather", 0.0)}

    def _text(self, mat):
        c = json.loads(mat["content"])
        styles = c.get("styles") or [{}]

        def col(st):
            return st.get("fill", {}).get("content", {}).get("solid", {}).get("color", [1, 1, 1])[:3]

        spec = {
            "content": c["text"],
            "font_path": styles[0].get("font", {}).get("path") or mat.get("font_path"),
            "size": mat.get("font_size", styles[0].get("size", 5.0)),
            "color": col(styles[0]),
            "letter_spacing": mat.get("letter_spacing", 0.0),
            "line_spacing": mat.get("line_spacing", 0.0),
            "italic_deg": mat.get("italic_degree", 0) if any(s.get("italic") for s in styles) else 0,
        }
        line = (styles[0].get("strokes") or [None])[0]
        if line and line.get("width", 0) > 0:
            em = spec["size"] * textlayout.PX_PER_FONT_UNIT              # (1080-high canvas px)
            spec.update(stroke_on=True, stroke_align="outside", stroke=round(line["width"] * em, 2),
                        stroke_color=line.get("content", {}).get("solid", {}).get("color", [0, 0, 0])[:3])
        if len(styles) > 1:
            spec["styles"] = [{"range": s.get("range"), "size": s.get("size"), "color": col(s),
                               "font_path": s.get("font", {}).get("path")} for s in styles]
        return spec

    def _effect(self, ref, **params):
        e = fx.new_effect(ref, edit.new_effect_id())
        e["params"].update(params)
        return e

    def _looks(self, c, refs, kfs, shift, draft):
        """混合模式, 飽和度 and the 漸顯 / 漸隱 animations of a visual clip."""
        effects, anims = self._mats(draft, "effects"), self._mats(draft, "material_animations")
        saturation = None
        for e in (effects[r] for r in refs if r in effects):
            if e.get("type") == "mix_mode" and e.get("name") in MIX_MODES:
                c["blend"] = MIX_MODES[e["name"]]
            elif e.get("type") == "brightness":
                if e.get("value"):
                    c.setdefault("effects", []).append(
                        self._effect("builtin:color_adjust", brightness=e["value"] * BRIGHTNESS))
            elif e.get("type") == "saturation":
                saturation = e.get("value", 0.0)
            else:
                self.warnings.append(f"{e.get('type')} {e.get('name') or ''} not imported")
        if "KFTypeSaturation" in kfs or saturation:
            sat = self._param(kfs, "KFTypeSaturation", saturation or 0.0, shift)         # -1 grey ... 0 as it is
            if curves.is_animated(sat):
                for k in sat["keys"]:
                    k[1] += 1.0
            else:
                sat += 1.0
            c.setdefault("effects", []).append(self._effect("builtin:color_adjust", saturation=sat))
        if any(r in self._mats(draft, "hsl") for r in refs):
            self.warnings.append("HSL adjustment not imported")
        fade = {}
        for a in (x for r in refs if r in anims for x in anims[r].get("animations", [])):
            if a.get("name") in ("渐显", "渐隐"):
                fade[a["type"]] = min(int(a.get("duration", 0)), c["duration_us"])
            else:
                self.warnings.append(f"animation {a.get('name')!r} not imported")
        if fade:
            op = c["transform"]["opacity"]
            if curves.is_animated(op):
                self.warnings.append("fade animation on a clip with opacity keyframes not imported")
                return
            n, fin, fout = c["duration_us"], fade.get("in", 0), fade.get("out", 0)
            keys = {}
            if fin:
                keys.update({0: 0.0, fin: op})
            if fout:
                keys.setdefault(max(n - fout, 0), op)
                keys[n] = 0.0
            c["transform"]["opacity"] = {"keys": [[t, v, 0.0, 0.0, 0.0, 0.0] for t, v in sorted(keys.items())]}

    def _effect_track(self, tr, draft):
        """A 特效 track as filter clips (only 模糊 is known)."""
        vfx = self._mats(draft, "video_effects")
        clips = []
        for seg in tr.get("segments", []):
            m = vfx.get(seg["material_id"], {})
            if m.get("name") != "模糊":
                self.warnings.append(f"effect {m.get('name')!r} not imported")
                continue
            strength = next((a["value"] for a in m.get("adjust_params", []) if a["name"] == "effects_adjust_blur"), 0.5)
            rng = seg["target_timerange"]
            clips.append({"id": self._id(), "type": "filter", "name": m["name"], "start_us": rng.get("start", 0),
                          "duration_us": rng["duration"], "source_start_us": 0,
                          "transform": {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0},
                          "effects": [self._effect("builtin:blur", radius=round(strength * BLUR_PX, 2), extend=False)]})
        return clips

    def tracks(self, draft):
        vid, aud = self._mats(draft, "videos"), self._mats(draft, "audios")
        txt, drf = self._mats(draft, "texts"), self._mats(draft, "drafts")
        masks, fades = self._mats(draft, "common_mask"), self._mats(draft, "audio_fades")
        out, effects = [], []
        for ti, tr in enumerate(draft.get("tracks", [])):
            kind = tr.get("type")
            if kind == "effect":
                clips = self._effect_track(tr, draft)
                if clips:
                    effects.append({"id": f"t{ti}", "kind": "video", "name": f"filter {ti + 1}", "clips": clips})
                continue
            if kind not in ("video", "text", "audio"):
                if tr.get("segments"):
                    self.warnings.append(f"{kind} track not imported")
                continue
            clips = []
            for seg in tr.get("segments", []):
                rng = seg["target_timerange"]
                src = seg.get("source_timerange") or {}
                c = {"id": self._id(), "start_us": rng.get("start", 0), "duration_us": rng["duration"],
                     "source_start_us": src.get("start", 0)}
                shift = -c["source_start_us"]
                kfs = _kfs(seg)
                mid = seg["material_id"]
                refs = seg.get("extra_material_refs", [])
                if mid in txt:
                    mat = txt[mid]
                    c.update(type="text", text=self._text(mat), name=json.loads(mat["content"])["text"][:20])
                    ga = mat.get("global_alpha", 1.0)
                    c["transform"] = self._transform(seg, kfs, shift, True, ga)
                    self._looks(c, refs, kfs, shift, draft)
                elif mid in vid:
                    v = vid[mid]
                    c["transform"] = self._transform(seg, kfs, shift, False)
                    sub = [drf[r] for r in refs if r in drf]
                    if sub:
                        inner = sub[0]["draft"]
                        cc = inner.get("canvas_config", {})
                        c.update(type="compound", name=v.get("material_name") or "compound",
                                 compound={"width": cc.get("width", 1920), "height": cc.get("height", 1080),
                                           "duration_us": inner.get("duration"),
                                           "tracks": self.tracks(inner)})
                    elif v.get("type") == "photo" and (v.get("material_id") == BLACK_ID or
                                                       v.get("material_name") == "黑场"):
                        # 剪映's own 黑场 (a file in its cache, or none): our 內建素材 黑, drawn when the project opens
                        cc = draft.get("canvas_config") or {}
                        p = assets.make(assets.get("solid.1"), None, None, cc.get("width", 1920), cc.get("height", 1080))
                        c.update(type="image", name=v.get("material_name") or "黑场", asset=p, media={"path": ""})
                    elif v.get("path"):
                        c.update(type="image" if v["type"] == "photo" else "video",
                                 name=v.get("material_name") or v["path"].split("/")[-1],
                                 media={"path": self._path(v["path"]), "width": v["width"],
                                        "height": v["height"]})
                        if v["type"] != "photo":
                            c["media"]["duration_us"] = v.get("duration")
                        if c["type"] == "video":
                            c["volume"] = self._param(kfs, "KFTypeVolume", seg.get("volume", 1.0), shift)
                            # 分離音訊 leaves the video clip as it was and adds a 原聲 audio clip of the same file:
                            # the video clip is then silent in 剪映
                            if v["path"] in self._detached():
                                c["volume"] = 0.0
                    else:
                        self.warnings.append(f"video segment without media skipped ({mid})")
                        continue
                    for r in refs:
                        if r in masks:
                            c["mask"] = self._mask(masks[r], kfs, shift)
                    self._looks(c, refs, kfs, shift, draft)
                    # 剪映's 颜色减淡 with white gives white over black too (ours leaves black black): over a white
                    # picture that is just 正常
                    if c.get("blend") == "color_dodge" and c["type"] == "image" and _all_white(c["media"]["path"]):
                        del c["blend"]
                elif mid in aud:
                    a = aud[mid]
                    if not a.get("path"):
                        # the sound split off a 複合片段 has no file: the compound clip keeps playing it instead
                        self.warnings.append(f"sound split off {a.get('name')!r} left with its compound clip")
                        continue
                    c.update(type="audio", name=a.get("name") or a["path"].split("/")[-1],
                             media={"path": self._path(a["path"]), "duration_us": a.get("duration")},
                             volume=self._param(kfs, "KFTypeVolume", seg.get("volume", 1.0), shift))
                    fd = [fades[r] for r in refs if r in fades]
                    if fd:
                        c["fade_in_us"] = fd[0].get("fade_in_duration", 0)
                        c["fade_out_us"] = fd[0].get("fade_out_duration", 0)
                else:
                    continue
                clips.append(c)
            out.append({"id": f"t{ti}", "kind": kind, "name": f"{kind} {ti + 1}", "clips": clips})
        top = next((i for i, t in enumerate(out) if t["kind"] == "audio"), len(out))
        out[top:top] = effects                  # 剪映 lays a 特效 track over every picture track
        return out

    def run(self):
        p = project.new(self.d["canvas_config"]["width"], self.d["canvas_config"]["height"],
                        float(self.d.get("fps") or DEFAULT_FPS))
        p["tracks"] = p["compounds"][p["active_timeline"]]["tracks"] = self.tracks(self.d)
        p["duration_us"] = self.d.get("duration") or project.end_us(p["tracks"])
        return project.normalize(p)


def lunacy_roots(folder):
    """The folders a draft's pictures may have been exported to from Lunacy designs (.free) in: the draft's own and the
    .SRC beside the drafts' folder (lunacy.swap_pictures)."""
    folder = os.path.abspath(folder)
    return [d for d in (folder, os.path.join(os.path.dirname(folder), ".SRC")) if os.path.isdir(d)]


def import_draft(path, remap=(), folder=None):
    """(project, warnings) of the decrypted draft at path; folder: the draft's own folder, when path is a copy
    kept elsewhere."""
    with open(path, encoding="utf-8") as fh:
        draft = json.load(fh)
    imp = Importer(draft, remap, folder or os.path.dirname(os.path.abspath(path)))
    return upright.imported(imp.run()), imp.warnings
