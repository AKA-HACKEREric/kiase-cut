"""A panel that is filled for each selection, but only while it can be seen: the 效果 panel, of which each clip with effects needs another form.

KiaseLive's editor has it behind another tab, and half of the time a click on a layer took went into it. What it was to show last is put in
when it comes into view, before it is painted."""
from PySide6.QtCore import QObject


class LateFill(QObject):
    def __init__(self, win, dock, busy=lambda: False):
        """dock (docks.Dock): the panel's. busy(): whether something in it is under way that a new selection ends: it is filled then, seen or not."""
        super().__init__(win)
        self.win, self.dock, self.busy = win, dock, busy
        self.waiting = None                # what fills it, put off
        dock.visibilityChanged.connect(lambda on: on and self.fill())

    def put(self, fill):
        """fill() now, or when the panel is seen. (With the window not on the screen, as a test's is, nothing is: now.)"""
        self.waiting = fill
        if self.dock.isVisible() or not self.win.isVisible() or self.busy():
            self.fill()

    def fill(self):
        fill, self.waiting = self.waiting, None
        if fill is not None:
            fill()
