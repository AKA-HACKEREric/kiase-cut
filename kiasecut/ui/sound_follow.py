"""The right-click items by which a sound parameter follows a global parameter (全局參數), an expression or an LFO (followmenu.py's,
as a clip's number): soundfx keeps it as entry["expr"][name]."""
from .. import curves, edit, lfo, mapping, rack, soundedit
from ..i18n import N_, tr
from . import exprdialog, followmenu, lfodialog, mapdialog

TITLE = N_("綁定全局參數")


def followed_by(page, target, address, name):
    """What the parameter follows now, or None."""
    try:
        return (soundedit.effect(page.level(), target, address).get("expr") or {}).get(name)
    except edit.EditError:
        return None


def said(text):
    """A line for a tooltip."""
    if lfo.is_lfo(text):
        return lfo.label(text)
    if mapping.is_mapping(text):
        return tr("{name}（{how}）").format(name=text.get("src") or "", how=mapping.label(text))
    return str(text)


class _SoundNumber(followmenu.Follower):
    """Parameter spec of target's effect at address, for the menu of what it can follow. time: the chain's time."""

    def __init__(self, page, target, address, spec, time, done):
        self.page, self.win, self.target, self.address, self.spec, self.time, self.done = page, page.win, target, address, spec, time, done
        self.name = spec["name"]
        self.have = followed_by(page, target, address, self.name)
        self.range = (0.0, 1.0) if spec.get("free") else (float(spec["min"]), float(spec["max"]))

    def put(self, what, label=TITLE):
        win = self.win
        win.apply_root(label, lambda root: soundedit.bind(root, win.container(root), self.target, self.address, self.name, what))
        self.done()

    def current(self):
        held = (soundedit.effect(self.page.level(), self.target, self.address).get("params") or {}).get(self.name, self.spec["default"])
        return float(curves.value(held, self.time or 0))

    def start_us(self):
        """Where on the level's time the chain's own time begins: a clip's start (a track's, a bus's and the master's: 0)."""
        return edit.abs_start(self.page.level(), self.target[1]) if self.target[0] == "clip" else 0

    def _ask_mapping(self, src, source_label, value, values):
        m = self.have if mapping.is_mapping(self.have) and self.have.get("src") == src else mapping.make(src=src)
        return mapdialog.ask_mapping(self.win, tr("綁定：{name}").format(name=tr(self.spec["label"])), m, source_label, value, values, self.range)

    def bind(self, src):
        values = rack.values(self.win.proj, self.win.playhead_us())
        x = values.get(src)
        out = self._ask_mapping(src, tr("全局參數「{name}」").format(name=src), None if x is None else float(x), values)
        if out is not None:
            self.put(out)

    def bind_new(self):
        win, made = self.win, self.win.ask_rack_name()
        if not made:
            return
        value = self.current()
        out = self._ask_mapping(made, tr("新的全局參數「{name}」").format(name=made), value, {made: value})
        if out is None:
            return

        def fn(root):
            edit.add_rack_param(root, made, value)
            soundedit.bind(root, win.container(root), self.target, self.address, self.name, out)
        win.apply_root("新增全局參數並綁定", fn)
        self.done()

    def ask_expression(self):
        text = exprdialog.ask_expression(
            self.win, tr("表達式：{name}").format(name=tr(self.spec["label"])), self.have if isinstance(self.have, str) else "",
            {"value": self.current(), "time": 0.0, **rack.values(self.win.proj, self.win.playhead_us())}, default="value",
            note=tr("value 是原本的數值，time 是秒，全局參數直接寫名稱。例：value + lfo(0.5, 3)"))
        if text is not None:
            self.put("" if text == "value" else text, N_("聲音參數表達式"))

    def ask_lfo(self):
        lo, hi = self.range
        have = self.have if lfo.is_lfo(self.have) else lfo.make(offset=self.current(), amp=(hi - lo) / 10)
        level, start = self.page.level(), self.start_us()
        out = lfodialog.ask_lfo(self.win, tr("LFO：{v}").format(v=tr(self.spec["label"])), have,
                                tr("這個參數會跟著低頻振盪器擺動：數字 = 偏移 ± 振幅 × 波形。"),
                                beats=lambda: edit.beats_for(level, [start]), controls=self.win.lfo_controls(),
                                by=rack.Moments(self.win.view(), start))
        if out is not None:
            self.put(out, "LFO")

    def copy_lfo(self):
        lfodialog.copy_lfo(self.have, self.range[1] - self.range[0], (self.win.level_key(), self.start_us() / 1_000_000))

    def paste_lfo(self):
        centre = self.have["offset"] if lfo.is_lfo(self.have) and not self.have.get("rel") else self.current()
        self.put(lfodialog.paste_lfo(centre, self.range[1] - self.range[0], False, (self.win.level_key(), self.start_us() / 1_000_000)), "貼上 LFO")


def add_items(menu, page, target, address, spec, time, done=lambda: None):
    """Add the items for parameter spec of target's effect at address; time: the chain's time."""
    followmenu.add_items(menu, page.win.proj, _SoundNumber(page, target, address, spec, time, done))
