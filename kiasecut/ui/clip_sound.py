"""The 剪輯 page's 效果 panel for sound (it is the same panel as the picture effects': EffectsHost shows either, by what is selected): the effects of the selected clip's own sound (the 聲音 page's chain and 效果庫, put beside
the editor's other panels), so a sound clip has its effects without leaving the page. It is the 聲音 page's ChainPanel and
SoundLibrary with this object as their page: what they ask of one (edit, live, level, time ...) is borrowed from AudioPage as it is."""
from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from ..i18n import tr

from .. import soundedit
from . import audio_page as ap
from .sound_library import SoundLibrary

_BORROWED = ("level", "level_time", "time", "target_name", "acting_on", "visible_params", "pick_band", "fold", "edit_target",
             "edit_many", "lane", "feed_params", "live_many", "edit", "live_target", "live", "add_effect", "ask_merge", "chain_to_nodes", "preset_menu",
             "library_root", "apply_preset", "apply_entries", "save_preset_here", "save_preset", "delete_preset")


class ClipSound(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.target = None                      # ("clip", id) of the one clip shown
        self.picked = []
        self.folded = set()
        self.bands = {}
        self.chain = ap.ChainPanel(self)
        self.library = SoundLibrary(self)
        self.widget = self.chain                # (the 效果 panel's sound side; the presets are a panel of their own)

    def usable(self, clips):
        return len(clips) == 1 and soundedit.sounding(clips[0])

    def show_clips(self, clips):
        """The selection changed, or an edit did: the chain of its one clip with sound (none: the panel is empty)."""
        self.target = ("clip", clips[0]["id"]) if self.usable(clips) and self.win.proj else None
        self.chain.refresh()
        self.library.apply.setEnabled(self.target is not None)

    def open_graph(self, effect_id):
        """A node effect is edited on the 聲音 page."""
        target = self.target
        self.win.set_audio_page(True)
        if self.win.page_rules.left is None:    # (a clip in a picture: the page has left it for the timeline, page_rules.py)
            self.win.audio_page.select(target, effect_id)

    def refresh(self):
        self.chain.refresh()


for _name in _BORROWED:
    setattr(ClipSound, _name, getattr(ap.AudioPage, _name))


class EffectsHost(QWidget):
    """The one 效果 panel: the picture effects for a clip that is a picture, the sound effects for one that only sounds, and for one that
    is both (a video) both, with 視覺 / 聲音 buttons to choose."""

    def __init__(self, visual, sound):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = QWidget()
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(8, 4, 8, 2)
        self.buttons = {}
        for key, text in (("visual", tr("視覺")), ("sound", tr("聲音"))):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, key=key: self.choose(key))
            row.addWidget(b)
            self.buttons[key] = b
        row.addStretch()
        lay.addWidget(self.bar)
        self.stack = QStackedWidget()
        self.stack.addWidget(visual)
        self.stack.addWidget(sound)
        lay.addWidget(self.stack, 1)
        self.kind, self.pref, self.both = "visual", "visual", False

    def choose(self, key):
        self.pref = key
        self.show_kind(self.both, self.kind_for(self.has_visual, self.has_sound))

    @staticmethod
    def kind_for(has_visual, has_sound):
        return "sound" if has_sound and not has_visual else "visual"

    def set_kinds(self, has_visual, has_sound):
        """What the selection has effects of; the form shown follows."""
        self.has_visual, self.has_sound = has_visual, has_sound
        self.both = has_visual and has_sound
        self.show_kind(self.both, self.pref if self.both else self.kind_for(has_visual, has_sound))

    def show_kind(self, both, kind):
        self.kind = kind
        self.bar.setVisible(both)
        for key, b in self.buttons.items():
            b.setChecked(key == kind)
        self.stack.setCurrentIndex(1 if kind == "sound" else 0)
