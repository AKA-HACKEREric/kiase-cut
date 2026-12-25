"""Where the clips of a level are on it, in time - each place, when one is there more than once: the group it is in was copied (Ctrl+D, Alt
and dragged, cut in two), and what is in a group and its copies are the same clips, by the same ids. edit.abs_start gives the first place;
what is edited at the playhead goes by the one that is seen there."""
from . import edit, project

US = 1_000_000


class Places:
    """The places of every clip of a level (the project, or a compound's content) as it is now."""

    def __init__(self, level):
        self._first = {}                                 # clip id -> its start, in the level's time
        self._all = {}                                   # of those that are there more than once: [(start, from, to it is shown, from, to the groups round it are)]
        for c, s in edit._level_starts(level["tracks"]):
            if self._first.setdefault(c["id"], s) != s:
                self._all[c["id"]] = []
        if self._all:                                    # (most levels have no copies, and thousands of clips)
            self._walk(level["tracks"], 0, float("-inf"), float("inf"))

    def _walk(self, tracks, off, lo, hi):
        for t in tracks:
            for c in t["clips"]:
                s = off + c["start_us"]
                a, b = max(lo, s), min(hi, s + c["duration_us"])
                if c["id"] in self._all:
                    self._all[c["id"]].append((s, a, b, lo, hi))
                if project.is_group(c) and "tracks" in c:
                    self._walk(c["tracks"], s - c.get("source_start_us", 0), a, b)

    def at(self, clip_id, t_us, fps):
        """The start of a clip where it is seen at t_us, the time of a frame; else in the group t_us is in, else its first place. None: it is
        not there."""
        every = self._all.get(clip_id)
        if every is None:
            return self._first.get(clip_id)
        t = t_us + US / fps / 2                          # (a clip starts on the frame nearest its start: edit.time_in)
        for a, b in ((1, 2), (3, 4)):
            for place in every:
                if place[a] <= t < place[b]:
                    return place[0]
        return self._first[clip_id]
