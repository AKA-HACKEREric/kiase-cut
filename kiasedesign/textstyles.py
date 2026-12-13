"""段落樣式 (text styles, as Figma's): named sets of a text's type settings kept in the document (root["text_styles"]
{style id: {"name", "values": {key: value}}}), which a text follows (its text spec's "style_id"). The values are copied into
the text itself, so KiaseCut - which knows no styles - draws it as it is. A text that differs from its style somewhere has
overrides (shown, kept); 更新樣式 makes the style what that text is and every text following it takes the new values -
those it did not override; 還原 gives a text its style's values again; 解除 lets it go its own way."""
import copy
import uuid

from kiasecut import project, textlayout

KEYS = ("font_path", "size", "line_spacing", "letter_spacing", "word_spacing", "space_before", "space_after", "indent", "align",
        "text_case", "italic_deg", "ot_features", "kerning")
DEFAULTS = {"font_path": None, "size": 5.0, "line_spacing": 0.0, "letter_spacing": 0.0, "align": "center", "italic_deg": 0.0}


def default(key):
    return copy.deepcopy(DEFAULTS[key] if key in DEFAULTS else textlayout.DECOR.get(key))


def value(spec, key):
    return spec[key] if key in spec else default(key)


def styles(root):
    """{style id: style} of the document (the dict itself)."""
    return root.setdefault("text_styles", {})


def style_of(root, spec):
    """(style id, style) the text spec follows, or (None, None)."""
    sid = spec.get("style_id")
    st = (root.get("text_styles") or {}).get(sid)
    return (sid, st) if st is not None else (None, None)


def overrides(root, spec):
    """The keys where text spec differs from the style it follows ([] for none, or for no style)."""
    _sid, st = style_of(root, spec)
    if st is None:
        return []
    return [k for k in KEYS if value(spec, k) != st["values"].get(k, default(k))]


def create(root, name, spec):
    """A new style with text spec's values, followed by it from now on. Its id."""
    sid = "ts" + uuid.uuid4().hex[:10]
    styles(root)[sid] = {"name": str(name).strip() or "樣式", "values": {k: copy.deepcopy(value(spec, k)) for k in KEYS}}
    spec["style_id"] = sid
    return sid


def apply(root, spec, sid):
    """Text spec follows style sid: its values become the style's."""
    st = styles(root)[sid]
    for k in KEYS:
        spec[k] = copy.deepcopy(st["values"].get(k, default(k)))
    spec["style_id"] = sid


def reset(root, spec):
    """還原: the text's overrides go (its style's values again)."""
    sid, st = style_of(root, spec)
    if st is not None:
        apply(root, spec, sid)


def detach(spec):
    """解除: the text no longer follows a style (it keeps the values it has)."""
    spec.pop("style_id", None)


def texts(root, sid):
    """Every text spec of the document that follows style sid (inside groups and components too)."""
    return [c["text"] for comp in (root.get("compounds") or {}).values() for c in project.walk_clips(comp["tracks"])
            if c.get("text") and c["text"].get("style_id") == sid]


def update(root, spec):
    """更新樣式: the style text spec follows becomes what it is now; every other text following it takes the new values where
    it had the old ones (what it overrode stays its own). How many texts changed."""
    sid, st = style_of(root, spec)
    if st is None:
        return 0
    old = st["values"]
    new = {k: copy.deepcopy(value(spec, k)) for k in KEYS}
    st["values"] = new
    n = 0
    seen = {id(spec)}
    for t in texts(root, sid):
        if id(t) in seen:
            continue
        seen.add(id(t))
        changed = False
        for k in KEYS:
            if value(t, k) == old.get(k, default(k)) and old.get(k, default(k)) != new[k]:
                t[k] = copy.deepcopy(new[k])
                changed = True
        n += changed
    return n


def rename(root, sid, name):
    if sid in styles(root) and str(name).strip():
        styles(root)[sid]["name"] = str(name).strip()


def delete(root, sid):
    """A style goes; the texts that followed it keep their values."""
    for t in texts(root, sid):
        detach(t)
    styles(root).pop(sid, None)
