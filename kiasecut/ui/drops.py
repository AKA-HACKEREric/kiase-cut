"""Where what was dropped is to go, until it is there: files are imported behind the window, and it is the edit that puts them in which
moves them to the point of the picture, the row of the layer list or the lane of the group they were dropped on (window_layers.py:
_centre_dropped, _place_dropped_layers, _place_into_group; after_added for the playhead). Each knows a new clip by not having been in the
level as it was dropped - so a wait is its level's only: in another one every clip would be new, and was moved by the next edit there."""
WAITS = ("layer_drop_at", "centre_drop", "group_drop_at", "added_watch")       # (attributes of the window: of the level that is open)
NONE = (None,) * len(WAITS)


class PendingDrops:
    def __init__(self, win):
        self.win = win
        self.level = None                      # the id of the level the window's own are of
        self.kept = {}                         # the others': {level id: their values}

    def _take(self):
        return tuple(getattr(self.win, n) for n in WAITS)

    def _put(self, values):
        for n, v in zip(WAITS, values):
            setattr(self.win, n, v)

    def follow(self):
        """Maybe another level is open than before: its own waits are the window's."""
        level = self.win.level_key()
        if level == self.level:
            return
        was = self._take()
        if was != NONE:
            self.kept[self.level] = was
        self._put(self.kept.pop(level, NONE))
        self.level = level

    def forget(self):
        """Another project, or none."""
        self.kept.clear()
        self._put(NONE)
        self.level = self.win.level_key()

    def land(self, level):
        """What was dropped on another level than the open one has been put in there (the session is within() it): to where it was dropped."""
        w, own = self.win, self._take()
        self._put(self.kept.pop(level, NONE))
        try:
            w._place_dropped_layers()
            w._centre_dropped()
            w._place_into_group()
            left = self._take()
            if left != NONE:                   # (it was something else that was put in: the files are still being read)
                self.kept[level] = left
        finally:
            self._put(own)
