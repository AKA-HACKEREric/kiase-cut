"""What is being changed in the editor - dragged, scrubbed, typed - shown in OBS while it is changed. The project's file, which the
helper reads (show.py), has it only a moment after it is let go.

The editor sends each helper, over its local server (editor.server_name), lines of JSON: everything that is not in the file yet, a list of
batches, whenever that changes. A batch is of one level (the scene, or a compound opened in it):

    {"level": compound id, "canvas": [w, h], "values": [[clip id, group, key, value, whole]], as liveedit.Holds has them
     "words": [clip id, text node or null, words],     being typed
     "dups": {clip id: {x, y}},                         copies being Alt-dragged
     "file": null, or the time (ns) of the first file that has it}

What was let go goes on being sent until a file has it, and the helper puts it over what it read until it has read that file: so the
picture never goes back to where it was in between. When the editor is gone, only the file counts."""
import json
import os
import threading
import time

from kiasecut import liveedit

from . import editor

RETRY_S = 0.5                              # how often an editor is looked for
KEEP_S = 10                                # a batch is sent this long after a file with it was written, at most


def fresh(batches, read_ns):
    """The batches that a file of time read_ns does not have."""
    return [b for b in batches if b.get("file") is None or b["file"] > read_ns]


def put_over(proj, batches):
    """Put batches over proj (a copy of one's own, linked), each on its level, oldest first."""
    for b in batches:
        comp = proj["compounds"].get(b["level"])
        if comp is None:
            continue
        holds = liveedit.Holds()
        holds.canvas = tuple(b["canvas"])
        for cid, group, key, value, whole in b.get("values") or ():
            holds.set((cid, group, key), value, "obs", whole)
        level = {"tracks": comp["tracks"], "rack": proj.get("rack") or [], "width": b["canvas"][0], "height": b["canvas"][1]}
        holds.apply(level)
        proj["rack"] = level["rack"]
        if b.get("dups"):
            liveedit.add_dups(level, b["dups"])
        if b.get("words"):
            from kiasecut.ui import typecaret                # (only here: the helper draws without the interface)
            cid, source, words = b["words"]
            typecaret.apply(level, cid, tuple(source) if source else None, words, None)


def finished(words, caret):
    """words without what the input method is still composing: that is no one's to see on air."""
    a, b = caret.get("compose") or (0, 0)
    return words[:a] + words[b:]


class Teller:
    """The editor's side: sends what its window is changing to the helpers that listen."""

    def __init__(self, win):
        self.win = win
        self.watchers = []                 # the helpers' connections (QLocalSocket)
        self.owed = set()                  # those that have not taken the line before yet: they get the newest one then
        self.line = b"[]\n"
        self.now = []                      # what is held at this moment: [batch], one or none
        self.let_go = []                   # [[batch, when a file with it was written (time.monotonic) or None]] let go, oldest first
        self.edits = None                  # (undo history, its version) when `now` was looked at

    # -- the connections ------------------------------------------------------------------------------------
    def add(self, sock):
        self.watchers.append(sock)
        sock.disconnected.connect(lambda: self._gone(sock))
        sock.bytesWritten.connect(lambda _n: self._more(sock))
        self._send(sock)

    def _gone(self, sock):
        if sock in self.watchers:
            self.watchers.remove(sock)
            self.owed.discard(sock)
            sock.deleteLater()

    def _more(self, sock):
        if sock in self.owed and not sock.bytesToWrite():
            self.owed.discard(sock)
            self._send(sock)

    def _send(self, sock):
        if sock.bytesToWrite():            # (it is busy: lines do not pile up)
            self.owed.add(sock)
            return
        sock.write(self.line)
        sock.flush()

    # -- what to say ----------------------------------------------------------------------------------------
    def _level(self):
        return {"level": self.win.open_kid(), "canvas": list(self.win.level_size()), "file": None}

    def _held(self):
        """What is being changed now, as [batch] (or [])."""
        win, holds = self.win, self.win.sync.holds
        b = self._level()
        if holds.values:
            b["values"] = [[*name, h.value, h.whole] for name, h in holds.values.items()]
        if holds.dups:
            b["dups"] = holds.dups
        typed = win.typed_words()
        if typed is not None:
            cid, source, words, caret = typed
            b["words"] = [cid, list(source) if source else None, finished(words, caret)]
        return [json.loads(json.dumps(b))] if len(b) > 3 and b["level"] else []

    def _edits(self):
        h = self.win.history
        return id(h), h.version if h else 0

    def tell(self):
        """Send what is being changed, when it is not what was sent last."""
        if self.win.proj is None:
            return
        held, edits = self._held(), self._edits()
        if self.edits is not None and edits != self.edits:   # (else what is held no more was given up)
            self._keep(self.now, held)
        self.now, self.edits = held, edits
        old = time.monotonic() - KEEP_S
        self.let_go = [[b, at] for b, at in self.let_go if at is None or at >= old]
        line = json.dumps([b for b, _at in self.let_go] + self.now, ensure_ascii=False).encode("utf-8") + b"\n"
        if line != self.line:
            self.line = line
            for sock in list(self.watchers):
                self._send(sock)

    def _keep(self, before, held):
        """An edit was made: what was held before it and is no more is in the project now."""
        still = {tuple(v[:3]) for b in held for v in b.get("values") or ()}
        for b in before:
            gone = dict(b, values=[v for v in b.get("values") or () if tuple(v[:3]) not in still])
            for key in ("words", "dups"):
                if any(key in h for h in held):
                    gone.pop(key, None)
            if gone["values"] or "words" in gone or "dups" in gone:
                self._let_go(gone)

    def _let_go(self, batch):
        last = self.let_go[-1][0] if self.let_go else None
        if last is not None and last["file"] is None and last["level"] == batch["level"] and not {"words", "dups"} & (set(last) | set(batch)):
            names = {tuple(v[:3]) for v in batch["values"]}  # (the arrow key held down: one batch, not one for each step)
            last["values"] = [v for v in last["values"] if tuple(v[:3]) not in names] + batch["values"]
        else:
            self.let_go.append([batch, None])

    def committed(self, items):
        """items [(clip id, group, key, value)] are about to become an edit of the project (it is told once they are)."""
        self._let_go(json.loads(json.dumps(dict(self._level(), values=[[*i, False] for i in items]))))
        self.now = []                      # (they were what was held)

    def wrote(self, path):
        """The project, all that was let go in it, was just written to path."""
        at = os.stat(path).st_mtime_ns
        for entry in self.let_go:
            if entry[1] is None:
                entry[0]["file"], entry[1] = at, time.monotonic()
        self.tell()


class Listener:
    """The helper's side: heard(batches) on a thread of its own, whenever the editor of the project path() says something."""

    def __init__(self, path, heard):
        self.path, self.heard = path, heard
        self._stop = threading.Event()
        threading.Thread(target=self._run, name="editor", daemon=True).start()

    def _run(self):
        while not self._stop.is_set():
            path = self.path()
            try:
                if path:
                    self._listen(path)
            except OSError:                # (no editor is open, or it was closed)
                pass
            self._stop.wait(RETRY_S)

    def _listen(self, path):
        with editor.reach(editor.server_name(path), None) as f:
            f.write(b'{"watch": true}\n')
            lines = editor.lines(f)
            try:
                for line in lines:
                    if self._stop.is_set() or self.path() != path:
                        return
                    self.heard(json.loads(line))
            finally:
                if not self._stop.is_set():
                    self.heard([])

    def close(self):
        """(The thread may still wait for a line; it ends with the program, or with the editor.)"""
        self._stop.set()
