"""What a page (剪輯 / 聲音 / 製圖) shows of what is open: the panels follow the page, not the kind of compound.

- 製圖: pictures are made there. The compound browser lists the static ones only, and offers only them new.
  Whatever is open shows as layers in the 圖層 panel, as it is at its first frame; what has time can only be looked at there
  (but a component's parameters can be changed): any edit of it is refused, and 只讀 flashes over the list.
- 剪輯: no 圖層 panel. A picture's layers take the timeline's place there, inside the 時間線 panel; a layout that has the panel (made on
  the 製圖 page, or before the panel was that page's) is put up without it. The layout's own file stays as it is.
- 聲音: a picture (a static compound) has no sound, so none is open there. Coming to the page with one open goes to the project's timeline;
  leaving the page goes back to that picture, unless another tab was opened meanwhile. One opened on the page shows on the 製圖 page.

A window without the three pages (KiaseLive: MainWindow.HAS_PAGES) is always as on the 製圖 page, and none of the 聲音 page's part is for it.
"""
import contextlib

from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit

from .. import clipstore, edit, project
from ..i18n import tr
from ..session import is_static_level
from . import dockmodel
from .flashword import FlashWord


class Refused(edit.EditError):
    """An edit of something that can only be looked at on this page."""


class PageRules:
    def __init__(self, win):
        self.win = win
        self.letting = 0                       # inside allowed(): how many of them
        self.no_clip_changed = False           # the edit just made went by every clip (guarded)
        self.stamp = None, 0                   # layers_stamp: (the project as it was then, what was said)
        self.words = {}                        # the widget 只讀 flashes over -> its FlashWord
        self.left = None                       # the picture the 聲音 page closed: (its tab, its path, the tab and path shown instead)

    # -- the 製圖 page ------------------------------------------------------------------------------
    def drawing(self):
        return self.win.retouch_open or not self.win.HAS_PAGES

    def reading_layers(self):
        """The 圖層 panel lists something that has time (a timeline, a plain compound, a component): to look at, not to edit."""
        w = self.win
        return w.HAS_PAGES and w.retouch_open and w.proj is not None and not w.blank_tab and not w.editing_static()

    # Everything that edits goes through MainWindow.apply / _do: that is where what has time is kept as it is, whatever asked for the
    # edit (a key, a menu, a drop, a panel, a handle on the preview). An undo or a redo is no edit: it goes on working.
    def protects(self):
        return self.reading_layers() and not self.letting

    @contextlib.contextmanager
    def allowed(self):
        """Edits that are let through: a component's parameters, what was begun before (a stabilised clip that is done now), what puts the
        whole project right (a font that is missing)."""
        self.letting += 1
        try:
            yield
        finally:
            self.letting -= 1

    def allow(self, fn):
        """fn, its edits let through."""
        def run(*args):
            with self.allowed():
                return fn(*args)
        return run

    def refuse(self):
        """Whether what is asked for - an edit of what is open - is refused here: 只讀 is said, and what showed it already (a value typed
        or dragged) shows the project again."""
        if not self.protects():
            return False
        self.say_refused()
        return True

    def say_refused(self):
        w = self.win
        over = next((x for x in (w.layers.list, w.preview) if x.isVisible()), w.preview)
        if over not in self.words:
            self.words[over] = FlashWord(over)
        self.words[over].show_word(tr("只讀"))
        box = QApplication.focusWidget()
        if isinstance(box, (QLineEdit, QPlainTextEdit)) and w.inspector.isAncestorOf(box):
            box.clearFocus()                   # (a box that is typed in keeps its words while it has the focus)
        w._show_as_it_is()
        w.refresh_inspector()
        w.rebuild()

    def guarded(self, fn):
        """fn (an edit of the whole project), refused when it turns out to have changed what is open: a new picture, a folder, a global
        parameter's value are no edit of it. Its name and the folder it is in are not its content."""
        if not self.protects():
            return fn
        w = self.win
        ids = [w.level_key()] + [c["compound_id"] for c in project.walk_clips(w.container()["tracks"]) if project.is_group(c)]

        def run(root, *args):
            out = fn(root, *args)
            before, now = w.history.before_and_now()
            if not clipstore.same_compounds(before, now, ids, ("name", "folder")):
                raise Refused()
            self.no_clip_changed = clipstore.same_compounds(before, now, {*before.comps, *now.comps})
            return out
        return run

    def layers_stamp(self):
        """The same as last time while no clip of the project changed: the list of layers is not gone through again then (a global
        parameter dragged, with thousands of clips open)."""
        now, none = self.win.project_stamp(), self.no_clip_changed
        self.no_clip_changed = False
        if now != self.stamp[0]:
            self.stamp = now, self.stamp[1] if none else self.stamp[1] + 1
        return self.stamp[1]

    def layers_listed(self):
        return self.win.editing_static() or self.reading_layers()

    def page_changed(self):
        """The 製圖 page was opened or left (or the window is new)."""
        self.win.compounds.set_pictures_only(self.drawing())

    # -- layouts ------------------------------------------------------------------------------------
    def layout_here(self, state, closed):
        """A saved layout (docks.Panels.state(), closed()) as the page that is open takes it."""
        if self.drawing():
            return state, closed
        closed = set(closed)
        try:
            lay = dockmodel.loads(bytes(state), set(self.win.panels.docks))
        except ValueError:                     # (Panels.restore says what is wrong with it)
            lay = None
        g = lay.group_of("layers") if lay is not None and "layers" not in closed else None
        if g is not None:
            closed.discard("timeline")         # (the 製圖 page's arrangement has the layers instead of the timeline: here that is the main panel)
            if g.current == "layers" and "timeline" in g.panels:
                g.current = "timeline"         # (the tab in front goes: the timeline's is wanted, not just any beside it)
                state = dockmodel.dumps(lay)
        return state, sorted(closed | {"layers"})

    # -- the 聲音 page ------------------------------------------------------------------------------
    def forget(self):
        """Another tab was opened, or another project: there is no picture to go back to."""
        self.left = None

    def _here(self):
        return self.win.current_tab(), list(self.win.path_ids)

    def leave_picture(self):
        """The 聲音 page shows, or is about to: from an open picture to the project's timeline."""
        w = self.win
        if not w.HAS_PAGES or w.proj is None or not w.editing_static():
            return
        tab, path = self._here()
        tl = w.proj["active_timeline"]
        if tab != tl:
            w.open_tab(tl)
        while w.path_ids and w.editing_static():         # (a picture gone into from the timeline itself: 3D 視角)
            w.leave_compound()
        self.left = tab, path, self._here()

    def sound_page_left(self):
        """The 聲音 page is gone: back in the picture it closed."""
        w = self.win
        left, self.left = self.left, None
        if left is None or w.proj is None:
            return
        tab, path, instead = left
        if self._here() != instead or tab not in (w.open_tls or []) or not is_static_level(w.proj, path):
            return
        w.open_tab(tab)
        if w.path_ids != path and not w.blank_tab:
            w.path_ids = path
            w._switch_level(0)

    def picture_opened(self):
        """Something was opened by hand: a picture opened on the 聲音 page shows on the 製圖 page."""
        w = self.win
        if w.HAS_PAGES and w.audio_page_open() and w.editing_static():
            w.page_tabs.setCurrentIndex(2)       # (as a click on it)
