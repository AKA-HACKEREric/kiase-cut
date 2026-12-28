"""What a page (剪輯 / 聲音 / 製圖) shows of what is open: the panels follow the page, not the kind of compound.

- 製圖: pictures are made there. The compound browser lists the static ones only, and offers only them new.
- 聲音: a picture (a static compound) has no sound, so none is open there. Coming to the page with one open goes to the project's timeline;
  leaving the page goes back to that picture, unless another tab was opened meanwhile. One opened on the page shows on the 製圖 page.

A window without the three pages (KiaseLive: MainWindow.HAS_PAGES) is always as on the 製圖 page, and none of the 聲音 page's part is for it.
"""
from ..session import is_static_level


class PageRules:
    def __init__(self, win):
        self.win = win
        self.left = None                       # the picture the 聲音 page closed: (its tab, its path, the tab and path shown instead)

    # -- the 製圖 page ------------------------------------------------------------------------------
    def drawing(self):
        return self.win.retouch_open or not self.win.HAS_PAGES

    def page_changed(self):
        """The 製圖 page was opened or left (or the window is new)."""
        self.win.compounds.set_pictures_only(self.drawing())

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
            w.set_page(2)
