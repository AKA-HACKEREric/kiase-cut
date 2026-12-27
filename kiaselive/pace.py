"""Who gets the graphics card when it is not enough for both: the editor's preview or OBS's picture, which a source's helper draws.

Windows gives the window in front more of it. With a scene that fills the card, the editor drew 35 pictures a second and OBS got 8. So
when a helper does not get its frames drawn in time, the preview draws less often (player.Worker.set_yields): how often, the user says
(檢視 ▸ OBS 來不及時的預覽), once for while OBS is streaming or recording - its picture goes first - and once for while it is not.

A helper says how it goes over the editor's local server (editor.server_name), on a connection of its own - on Windows nothing can be
written to one that is being read from (follow.Listener's):

    {"pace": who, "wanted": the frames OBS went on by since the last line, "drawn": those drawn, "air": wire's (0: the plugin does not say)}

It does so only once the editor has said that it listens to that (follow.Teller: "pace" in its lines): one of before would take the
connection for a source whose 編輯 was pressed."""
import json
import os
import threading
import time

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QAction, QActionGroup

from kiasecut.i18n import N_, tr

from . import editor, wire

EVERY_S = 0.5                              # how often a helper says it
KEEPS = 0.9                                # drawing this much of what OBS wants is keeping up
TIMES = 2                                  # falling behind is not keeping up so many times on end (a hitch is nothing)
HOLD_S = 3.0                               # the preview holds back until a source has kept up this long ...
MOST_S = 60.0                              # ... and twice as long, up to this, each time it falls behind again
AGAIN_S = 10.0                             # ... within this time of being let go
GONE_S = 2.0                               # a source that said nothing for this long is not shown any more
# what the preview may be drawn at meanwhile: key -> (words, set_yields' answer). At 15 a second or less at least half of the time is
# OBS's, however long a picture takes
RATES = {"4": (N_("每秒 4 格"), (4, 0.5)), "8": (N_("每秒 8 格"), (8, 0.5)), "15": (N_("每秒 15 格"), (15, 0.5)), "30": (N_("每秒 30 格"), (30, 0.8)),
         "75%": (N_("約 75%"), (0, 0.75)), "all": (N_("不少畫"), None)}
# setting -> (words, the rate at first): while OBS is streaming or recording, and while it is not
STATES = {"obs_rate_air": (N_("直播或錄影時"), "8"), "obs_rate_idle": (N_("沒有直播或錄影時"), "75%")}


class Judge:
    """Whether the preview is to hold back, from what the helpers say. now: seconds of any clock."""

    def __init__(self):
        self.yields = False
        self.heard = {}                    # who -> when it was heard last
        self.missed = {}                   # who -> how many times on end it did not keep up
        self.until = {}                    # who fell behind -> until when it is held back for
        self.hold = 0.0
        self.let_go = float("-inf")

    def hear(self, who, wanted, drawn, now):
        self.heard[who] = now
        self.missed[who] = self.missed.get(who, 0) + 1 if drawn < wanted * KEEPS else 0
        if self.missed[who] and (self.yields or self.missed[who] >= TIMES):
            if not self.yields:
                self.hold = min(self.hold * 2, MOST_S) if now - self.let_go < AGAIN_S else HOLD_S
                self.yields = True
            self.until[who] = now + self.hold
        self.look(now)

    def look(self, now):
        """Whether it holds back, time having gone on."""
        self.heard = {who: at for who, at in self.heard.items() if now - at < GONE_S}
        self.missed = {who: n for who, n in self.missed.items() if who in self.heard}
        self.until = {who: at for who, at in self.until.items() if now < at and who in self.heard}
        if self.yields and not self.until:
            self.yields, self.let_go = False, now
        return self.yields


class Paces(QObject):
    """The editor's side: listens to the helpers, and has the preview of window win hold back as the user wants it."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.judge, self.told = Judge(), None
        self.air = False                   # whether OBS is streaming or recording
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._look)

    # -- the setting ----------------------------------------------------------------------------------------
    def rate(self, state):
        key = str(self.win.settings().value(state, "") or "")
        return key if key in RATES else STATES[state][1]

    def set_rate(self, state, key):
        self.win.settings().setValue(state, key)
        self._say()

    def fill(self, menu):
        """The choices, one submenu for each state OBS may be in."""
        for state, (words, _first) in STATES.items():
            sub = menu.addMenu(tr(words))
            group = QActionGroup(sub)
            for key, (text, _to) in RATES.items():
                a = QAction(tr(text), sub, checkable=True)
                a.setData(key)
                a.triggered.connect(lambda _on=False, state=state, key=key: self.set_rate(state, key))
                group.addAction(a)
                sub.addAction(a)
            sub.aboutToShow.connect(lambda group=group, state=state: [a.setChecked(a.data() == self.rate(state)) for a in group.actions()])

    # -- the helpers ----------------------------------------------------------------------------------------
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
        self.air = said.get("air") == wire.ON_AIR            # (all of them are of the same OBS)
        self.judge.hear(said["pace"], said["wanted"], said["drawn"], time.monotonic())
        self._say()

    def _look(self):
        self.judge.look(time.monotonic())
        if not self.judge.heard:
            self.timer.stop()
        self._say()

    def _say(self):
        to = RATES[self.rate("obs_rate_air" if self.air else "obs_rate_idle")][1] if self.judge.yields else None
        if to != self.told:
            self.told = to
            self.win.player.worker.set_yields(to)


class Reports:
    """The helper's side, on a thread of its own. path(): the project whose editor is told; counts(): (the newest frame OBS wants, how
    many were drawn so far, wire's air), None while nothing is shown; listens(): whether the editor takes it."""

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
                f.write(json.dumps({"pace": os.getpid(), "wanted": now[0] - was[0], "drawn": now[1] - was[1], "air": now[2]}).encode() + b"\n")
            was = now

    def close(self):
        self._stop.set()
