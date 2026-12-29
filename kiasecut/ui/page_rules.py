"""What a page (剪輯 / 聲音 / 製圖) shows of what is open: the panels follow the page, not the kind of compound.

- 製圖: pictures are made there. The compound browser lists the static ones only, and offers only them new.
  Whatever is open shows as layers in the 圖層 panel, as it is at its first frame; what has time can only be looked at there
  (but a component's parameters can be changed): any edit of it is refused, and 只讀 flashes over the list.
- 剪輯: no 圖層 panel. A picture's layers take the timeline's place there, inside the 時間線 panel; a layout that has the panel is
  put up without it (its file stays as it is). The 製圖 page's layouts are not offered here, nor this page's there.
- 聲音: a picture (a static compound) has no sound, so none is open there. Coming to the page with one open goes to the project's timeline;
  leaving the page goes back to that picture, unless another tab was opened meanwhile. One opened on the page shows on the 製圖 page.

A window without the three pages (KiaseLive: MainWindow.HAS_PAGES) is always as on the 製圖 page, and none of the 聲音 page's part is for it.
"""
import contextlib
import functools
import os

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit

from .. import clipstore, edit, layouts, project
from ..i18n import N_, tr
from ..session import is_static_level
from . import backtoclip, dockmodel
from .flashword import FlashWord


class Refused(edit.EditError):
    """An edit of something that can only be looked at on this page."""


def _always(_win, *_a, **_k):
    return True


def _onto_the_timeline(_win, _files, _folder, place=None, **_k):
    return place is not None


def _asks_first(_win, action, _ident):
    """A menu of the timeline: what asks for a name, or copies something into the project (召回), before it edits."""
    return action == "rename" or action.startswith("summon:")


# the window's methods that do something before their edit (PageRules.watch_beginnings): {name: whether this call of it is for what is open}
BEGINNINGS = {
    **dict.fromkeys(("place_asset", "place_library_compound", "place_library_shape", "import_models", "add_visualizer", "replace_source",
                     "paste_design", "paste_svg", "paste_vector", "paste_outside", "develop_raw", "on_shape_drawn", "add_path_clips",
                     "on_node_media", "on_transition_dropped", "group_drop", "expand_svg"), _always),
    "drop_files": _onto_the_timeline, "import_files": _onto_the_timeline,
    "on_clip_action": _asks_first, "on_track_action": _asks_first, "on_marker_action": _asks_first,
    "do_copy": lambda win, cut=False: cut and win._typing_widget() is None,          # (剪下: what is on the clipboard stays; words in a field are cut)
}


# the methods that begin work which ends in the level it was begun in (PageRules.goes_back): {name: what is said when that is not the open one}
WORK = {"import_files": N_("素材匯入好了，放在「{name}」裡"), "import_models": N_("素材匯入好了，放在「{name}」裡"),
        "develop_raw": N_("RAW 沖洗好了，片段在「{name}」裡")}


def _depth():
    """How many event loops run inside each other: one more while a message is shown and waited for."""
    return QThread.currentThread().loopLevel()


class PageRules:
    def __init__(self, win):
        self.win = win
        self.letting = 0                       # inside allowed(): how many of them
        self.beginning = None                  # inside a method of WORK: (what is said when it is done, the depth of the event loop)
        self.begun_in = None                   # as such work ends: (the id of the level it was begun in, the depth of the event loop)
        self.landed = False                    # (it wrote something in a level that is not the open one)
        self.drawn_in = None                   # what is being drawn on the preview: (the project, the id of the level) it was begun in
        self.stamp = None, None, 0             # layers_stamp: (the level, the compounds as they were then, what was said)
        self.list_waits = False                # the list is as it was before an edit (list_again)
        self.words = {}                        # the widget 只讀 flashes over -> its FlashWord
        self.pages = {}                        # (a layout file, its time, its size) -> the page it is of (layout_names)
        self.left = None                       # the picture the 聲音 page closed: (its tab, its path, the tab and path shown instead)

    # -- the 製圖 page ------------------------------------------------------------------------------
    def drawing(self):
        return self.win.retouch_open or not self.win.HAS_PAGES

    def reading_layers(self):
        """The 圖層 panel lists something that has time (a timeline, a plain compound, a component): to look at, not to edit."""
        w = self.win
        return w.retouch_open and w.proj is not None and not w.blank_tab and not w.editing_static()

    # Everything that edits goes through MainWindow.apply / _do: that is where what has time is kept as it is, whatever asked for the
    # edit (a key, a menu, a drop, a panel, a handle on the preview). An undo or a redo is no edit: it goes on working.
    def protects(self):
        return self.reading_layers() and not self.letting and self.landing() is None

    @contextlib.contextmanager
    def allowed(self):
        """Edits that are let through: a component's parameters, the global ones, what was begun before (a recording, a stabilised
        clip: backtoclip.py), what puts the whole project right (a font that is missing)."""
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

    # What a method of the window does before its edit - a file written into the project, a name asked for, a photo read - is not begun for
    # an edit that would be refused. The methods themselves know nothing of pages: the window's own copies of them are put behind this,
    # whoever calls them (a menu, a drop, a key, another method).
    def watch_beginnings(self):
        for name, said in WORK.items():
            setattr(self.win, name, self._begins_work(getattr(self.win, name), said))
        for name, when in BEGINNINGS.items():
            setattr(self.win, name, self._begins(getattr(self.win, name), when))

    def _begins(self, fn, when):
        @functools.wraps(fn)
        def run(*args, **more):
            return None if when(self.win, *args, **more) and self.refuse() else fn(*args, **more)
        return run

    # Files being read, a photo being developed: what comes of it goes into the level it was asked for in, whichever page or level is open
    # by then (WORK: the methods that begin such work with MainWindow.run_task). The window itself does not go there and come back - the
    # user is in the middle of something in the level that is open. Only the project is written as if that level were open (Session.run),
    # and only by the end of that work: not by what the user was doing, which an edit finishes first (aside), nor by anything that happens
    # while the end of it shows a message and waits (the event loop is a deeper one then).
    def _begins_work(self, fn, said):
        @functools.wraps(fn)
        def run(*args, **more):
            was, self.beginning = self.beginning, (said, _depth())
            try:
                return fn(*args, **more)
            finally:
                self.beginning = was
        return run

    def goes_back(self, done):
        """done, the end of work that begins now (MainWindow.run_task)."""
        w, proj = self.win, self.win.proj
        if self.beginning is None or self.beginning[1] != _depth() or proj is None:
            return done                        # (work for the whole project, or none: its edits are as any other)
        said, kid = self.beginning[0], w.level_key()

        def run(result):
            if w.proj is not proj:
                return done(result)
            was, self.begun_in, self.landed = self.begun_in, (kid, _depth()), False
            try:
                out = done(result)
                if self.landed:
                    w.statusBar().showMessage(tr(said).format(name=backtoclip.where(w, kid)), 8000)
                return out
            finally:
                self.begun_in = was
        return run

    def landing(self):
        """The id of the level that is written now by work that was begun in it; None: it is the user who edits."""
        return self.begun_in[0] if self.begun_in is not None and self.begun_in[1] == _depth() else None

    def elsewhere(self):
        """The id of the level that is edited now when it is another than the open one, else None."""
        kid = self.landing()
        return None if kid is None or kid == self.win.level_key() else kid

    @contextlib.contextmanager
    def aside(self):
        """What is edited meanwhile is the user's, in the level that is open."""
        was, self.begun_in = self.begun_in, None
        try:
            yield
        finally:
            self.begun_in = was

    def _there(self, fn, kid):
        def run(root, *args):
            if kid not in root["compounds"]:
                raise edit.EditError(tr("原本的時間線或複合片段已經不在了"))
            out = fn(root, *args)
            self.win.drops.land(kid)
            self.landed = True
            return out
        return run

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
        w.compounds.set_project(w.proj, w.path_ids)      # (it had what the edit had made of them)
        w.refresh_inspector()
        w.rebuild()

    def guarded(self, fn):
        """fn (an edit of the whole project), refused when it turns out to have changed what is open: a new picture, a folder, a global
        parameter are no edit of it. Its name and the folder it is in are not its content."""
        kid = self.elsewhere()
        if kid is not None:
            return self._there(fn, kid)
        if not self.protects():
            return fn
        w = self.win
        ids = [w.level_key()] + [c["compound_id"] for c in project.walk_clips(w.container()["tracks"]) if project.is_group(c)]

        def run(root, *args):
            out = fn(root, *args)
            if not clipstore.same_compounds(*w.history.before_and_now(), ids, ("name", "folder")):
                raise Refused()
            return out
        return run

    # The list of layers is gone through again (a timeline can have thousands) when the project's clips are not what they were: told by the
    # state the undo history keeps, whose pieces are the very same ones where nothing changed. After an edit that is read as the preview gets
    # the project (rebuild) - the list waits for it (list_again) instead of having every clip read once more.
    def _comps(self):
        """The compounds of the project's state as last read, or None: something was edited since."""
        h = self.win.history
        return h._now[1].comps if h is not None and h._now is not None and h._now[0] == h.version else None

    def layers_stamp(self):
        """The same as last time while the list shows what is open."""
        w = self.win
        level, comps = (id(w.proj), w.level_key(), tuple(w.path_ids)), self._comps()
        was, seen, n = self.stamp
        self.list_waits = comps is None
        if level != was or comps is not None and comps != seen:
            n += 1
        self.stamp = level, seen if comps is None else comps, n
        return n

    def list_again(self):
        """After an edit, the project read."""
        if self.list_waits and self.reading_layers():
            if self._comps() is None:
                self.win.history.now()
            self.win._update_layers()

    # A path, a stroke or a shape that is being drawn is of the level it was begun in: it is put in there before that level is left
    # (leaving), and never into another one (drawn).
    def _drawn_where(self):
        return self.win.proj, self.win.level_key()

    def _is_open(self, where):
        proj, level = self._drawn_where()
        return proj is where[0] and level == where[1]

    def drawing_begins(self):
        """Whether something can be drawn on what is open (Preview.may_draw: the first point of it is about to be put)."""
        if self.refuse():
            return False
        self.drawn_in = self._drawn_where()
        return True

    def drawn(self, fn):
        """fn, what puts a drawn path or shape in: let through on a page that was opened meanwhile, but only in the level it was drawn on."""
        def run(*args):
            where, self.drawn_in = self.drawn_in, None
            if where is None:
                return fn(*args)
            if not self._is_open(where):
                return self._say_not_drawn()
            with self.allowed():
                return fn(*args)
        return run

    def _say_not_drawn(self):
        self.win.statusBar().showMessage(tr("正在畫的東西沒有留下：它所在的時間線或複合片段已經不在畫面上了"), 8000)

    def leaving(self):
        """The open level is about to be left (another tab, back out of it, another project): the path that is being drawn is put in.
        (A stroke or a shape is drawn with the button held: it cannot be ended here, and is let go of.)"""
        pv = self.win.preview
        pen = pv.pen
        if pen is not None and pen["edit"] is None:
            if any(p["nodes"] for p in pen["paths"]) or pen.get("mask_for"):
                pv._pen_finish()
            else:
                pen["into"] = None             # (the tool stays; the group a path would have gone into is not here any more)
        elif pen is not None and pen["cur"] is not None:
            pv._pen_finish()                   # (points being added to a path that is edited: into its clip)
        self._let_go()

    def _let_go(self):
        pv = self.win.preview
        if pv.pencil is not None and pv.pencil["pts"] is not None:
            pv.pencil["pts"] = None
            self._say_not_drawn()
        if pv.shape_tool is not None and pv.shape_tool["a"] is not None:
            pv.shape_tool.update(a=None, b=None)
            self._say_not_drawn()

    def level_gone(self):
        """After an edit, an undo, another project: what was being drawn on a level that is not there any more cannot be put in."""
        if self.drawn_in is None or self._is_open(self.drawn_in):
            return
        pv, self.drawn_in = self.win.preview, None
        if pv.pen is not None and pv.pen["edit"] is None and any(p["nodes"] for p in pv.pen["paths"]):
            pv.pen_end()                       # (a tool that was only chosen stays)
            self._say_not_drawn()
        self._let_go()

    def layers_listed(self):
        return self.win.editing_static() or self.reading_layers()

    def page_changed(self):
        """The 製圖 page was opened or left (or the window is new)."""
        self.win.compounds.set_pictures_only(self.drawing())
        if self.win.blank_tab:
            self.win._refresh_blank_page()

    # -- layouts ------------------------------------------------------------------------------------
    # A layout is one page's: the 製圖 page's are offered and put up there only, the 剪輯 page's on that one. A layout file says which
    # it is (layouts.write). One from before that did: the 製圖 page's when it has the 圖層 panel and no timeline, as that page's own
    # arrangement and no other - with a timeline (or without layers) it is the 剪輯 page's, as every layout was then.
    def page(self):
        return layouts.DESIGN if self.drawing() else layouts.EDIT

    def first_layout(self):
        """The built-in layout of the page that is open."""
        return layouts.builtin_key(self.page())

    def _tree(self, state):
        try:
            return dockmodel.loads(bytes(state), set(self.win.panels.docks))
        except ValueError:                     # (not a tree: Panels.restore says what is wrong with it)
            return None

    def page_of(self, state, closed):
        """Whose arrangement of panels this is, by what is in it."""
        lay = self._tree(state)
        there = set(lay.keys()) - set(closed) if lay is not None else set()
        return layouts.DESIGN if "layers" in there and "timeline" not in there else layouts.EDIT

    def fits(self, state, closed):
        return not self.win.HAS_PAGES or self.page_of(state, closed) == self.page()

    def layout_names(self):
        """The user's layouts of the page that is open. (A file is read again only when it changed.)"""
        where, seen, out = self.win.layout_dir(), {}, []
        for name in layouts.list_user(where):
            path = layouts.path_of(where, name)
            try:
                st = os.stat(path)
            except OSError:
                continue                       # (gone since the folder was listed)
            key = path, st.st_mtime_ns, st.st_size
            if key not in self.pages:
                try:
                    self.pages[key] = layouts.page(where, name) or self.page_of(*layouts.read(where, name))
                except ValueError:
                    self.pages[key] = layouts.EDIT     # (one that cannot be read: listed where it always was, and said when it is chosen)
            seen[key] = page = self.pages[key]
            if page == self.page():
                out.append(name)
        self.pages = seen
        return out

    def other_pages_layout(self, name):
        """Whether name is a layout of the other page: its file is not written over from here, where it is not even listed."""
        same = [n for n in layouts.list_user(self.win.layout_dir()) if n.casefold() == name.casefold()]    # (one file on Windows)
        return bool(set(same) - set(self.layout_names()))

    def free_layout_name(self, name):
        """name, or with a number when it is a layout of the other page."""
        if not self.other_pages_layout(name):
            return name
        taken = {n.casefold() for n in layouts.list_user(self.win.layout_dir())}
        return next(n for n in (name if i < 2 else f"{name} {i}" for i in range(1, len(taken) + 3)) if n.casefold() not in taken)

    def layout_here(self, state, closed):
        """A saved layout (docks.Panels.state(), closed()) as the page that is open takes it: the 剪輯 page without the 圖層 panel."""
        if self.drawing():
            return state, closed
        lay = self._tree(state)
        g = lay.group_of("layers") if lay is not None else None
        if g is not None and g.current == "layers" and "timeline" in g.panels:
            g.current = "timeline"             # (the tab in front goes: the timeline's is wanted, not just any beside it)
            state = dockmodel.dumps(lay)
        return state, sorted({*closed, "layers"})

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
