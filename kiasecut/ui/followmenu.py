"""What a number's right-click menu offers to make it follow something: a global parameter (through a 映射), an expression, an LFO. One
list for every number that can - a clip's (main_window.number_menu), a sound effect's and a sound node's (sound_follow) and a
track's - so that what one of them gains the others have too."""
from .. import lfo, mapping, rack
from ..i18n import N_, tr
from . import lfodialog


class Follower:
    """A number (or the same one of several clips) as the menu needs it. have: what it follows now (an expression, a 映射 or an LFO's
    spec), or None. The rest is what the items do; a subclass answers them."""
    have = None

    def put(self, what, label=N_("綁定全局參數")):
        """what (an expression, a 映射, an LFO's spec; "": nothing) is what it follows from now on: one undo step."""
        raise NotImplementedError

    def bind(self, name):
        """Asks for the 映射 through which it follows global parameter `name`."""
        raise NotImplementedError

    def bind_new(self):
        """Asks for a new global parameter, made from its value, and how it follows it."""
        raise NotImplementedError

    def ask_expression(self):
        raise NotImplementedError

    def ask_lfo(self):
        raise NotImplementedError

    def copy_lfo(self):
        raise NotImplementedError

    def paste_lfo(self):
        raise NotImplementedError


def add_items(menu, proj, one):
    """Add the items for Follower `one` of project proj to menu."""
    have = one.have
    sub = menu.addMenu(tr("綁定全局參數"))
    sub.addAction(tr("新增全局參數並綁定…"), one.bind_new)
    names = [p["name"] for p in rack.params(proj) if rack.kind_of(p) in rack.NUMERIC]
    vectors = [p for p in rack.params(proj) if rack.kind_of(p) in rack.SIZES]
    if names or vectors:
        sub.addSeparator()
    for n in names:
        sub.addAction(n, lambda n=n: one.bind(n))
    for p in vectors:                              # (one of a vector's numbers, as it is)
        parts = sub.addMenu(p["name"])
        for i, axis in enumerate("XYZ"[:rack.SIZES[rack.kind_of(p)]]):
            text = f"{p['name']}[{i}]"
            parts.addAction(tr("{axis}　{text}").format(axis=axis, text=text), lambda text=text: one.put(text))
    if mapping.is_mapping(have) and have.get("src"):
        menu.addAction(tr("映射…（{v}）").format(v=mapping.label(have)), lambda: one.bind(have["src"]))
    menu.addAction(tr("自訂表達式…"), one.ask_expression)
    menu.addAction(tr("LFO…（{v}）").format(v=lfo.label(have)) if lfo.is_lfo(have) else "LFO…", one.ask_lfo)
    if lfo.is_lfo(have):
        menu.addAction(tr("複製 LFO"), one.copy_lfo)
    if lfodialog.copied is not None:
        menu.addAction(tr("貼上 LFO"), one.paste_lfo)
    if have:
        menu.addAction(tr("解除綁定／清除表達式"), lambda: one.put("", N_("清除表達式")))
