"""OBS's picture goes before the editor's: when a source's helper does not get its frames drawn in time, the editor's own preview draws
less often (player.Worker.set_yields) and leaves the graphics card to it.

Windows gives the window in front more of the card. With a scene that fills it, the editor drew 30 pictures a second and OBS got 8.

A helper says how it goes over the editor's local server (editor.server_name), on a connection of its own - on Windows nothing can be
written to one that is being read from (follow.Listener's):

    {"pace": who, "wanted": the frames OBS went on by since the last line, "drawn": those drawn}

It does so only once the editor has said that it listens to that (follow.Teller: "pace" in its lines): one of before would take the
connection for a source whose 編輯 was pressed."""
import json
import os
import threading
import time

from PySide6.QtCore import QObject, QTimer

from . import editor

EVERY_S = 0.5                              # how often a helper says it
KEEPS = 0.9                                # drawing this much of what OBS wants is keeping up
HOLD_S = 3.0                               # the preview holds back until a source has kept up this long ...
MOST_S = 60.0                              # ... and twice as long, up to this, each time it falls behind again
AGAIN_S = 10.0                             # ... within this time of being let go
GONE_S = 2.0                               # a source that said nothing for this long is not shown any more


class Judge:
    """Whether the preview is to hold back, from what the helpers say. now: seconds of any clock."""

    def __init__(self):
        self.yields = False
        self.heard = {}                    # who -> when it was heard last
        self.until = {}                    # who fell behind -> until when it is held back for
        self.hold = 0.0
        self.let_go = float("-inf")

    def hear(self, who, wanted, drawn, now):
        self.heard[who] = now
        if drawn < wanted * KEEPS:
            if not self.yields:
                self.hold = min(self.hold * 2, MOST_S) if now - self.let_go < AGAIN_S else HOLD_S
                self.yields = True
            self.until[who] = now + self.hold
        self.look(now)

    def look(self, now):
        """Whether it holds back, time having gone on."""
        self.heard = {who: at for who, at in self.heard.items() if now - at < GONE_S}
        self.until = {who: at for who, at in self.until.items() if now < at and who in self.heard}
        if self.yields and not self.until:
            self.yields, self.let_go = False, now
        return self.yields


class Paces(QObject):
    """The editor's side: listens to the helpers and tells yields(whether to hold back) when that changes."""

    def __init__(self, yields):
        super().__init__()
        self.judge, self.tell, self.told = Judge(), yields, False
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._look)

    def add(self, sock, first):
        """sock (QLocalSocket): a helper's connection, whose first line was `first`."""
        sock.readyRead.connect(lambda: self._read(sock))
        sock.disconnected.connect(sock.deleteLater)
        self._hear(first)
        self._read(sock)

    def _read(self, sock):
        while sock.canReadLine():
            self._hear(json.loads(bytes(sock.readLine().data()).decode("utf-8")))

    def _hear(self, said):
        if not self.timer.isActive():      # (it stops when nobody is heard; a source hidden for a while goes on with the same connection)
            self.timer.start()
        self.judge.hear(said["pace"], said["wanted"], said["drawn"], time.monotonic())
        self._say()

    def _look(self):
        self.judge.look(time.monotonic())
        if not self.judge.heard:
            self.timer.stop()
        self._say()

    def _say(self):
        if self.judge.yields != self.told:
            self.told = self.judge.yields
            self.tell(self.told)


class Reports:
    """The helper's side, on a thread of its own. path(): the project whose editor is told; counts(): (the newest frame OBS wants, how
    many were drawn so far), None while nothing is shown; listens(): whether the editor takes it."""

    def __init__(self, path, counts, listens):
        self.path, self.counts, self.listens = path, counts, listens
        self._stop = threading.Event()
        threading.Thread(target=self._run, name="pace", daemon=True).start()

    def _run(self):
        while not self._stop.wait(EVERY_S):
            path = self.path()
            if not path or not self.listens():
                continue
            try:
                with editor.reach(editor.server_name(path)) as f:
                    self._tell(f, path)
            except OSError:                # (no editor is open, or it was closed)
                pass

    def _tell(self, f, path):
        was = self.counts()
        while not self._stop.wait(EVERY_S) and self.path() == path and self.listens():
            now = self.counts()
            if was is not None and now is not None and now[0] > was[0]:     # (else hidden, or begun anew)
                f.write(json.dumps({"pace": os.getpid(), "wanted": now[0] - was[0], "drawn": now[1] - was[1]}).encode() + b"\n")
            was = now

    def close(self):
        self._stop.set()
