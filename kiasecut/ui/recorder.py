"""錄音 in the main window: the microphones of the readied (R) sound tracks, the count-in, and the recorded clips.

A readied track opens its input at once (Tap: one a device, however many tracks use it), so its header shows how loud the
microphone is before anything is recorded. 錄音 (Shift+R, 播放 menu) counts in (使用習慣 錄音前倒數), then plays the
timeline from the playhead - the other tracks are heard, the microphone is not - and every Tap writes a WAV
(recording.WavWriter) and keeps peaks for the timeline's red clip that grows as it records. Space or Shift+R stops it;
it goes on past the timeline's end (the playhead stops there) until then. The files then go
into the library folder 錄音 and the clips onto the tracks, one undo step (recording.place: a new track when the place
is taken).
"""
import os

from PySide6.QtCore import QCoreApplication, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSource, QMediaDevices  # noqa: F401 (QAudio: so stateChanged can pass its State)
from PySide6.QtWidgets import QLabel

from .. import library, recording
from ..i18n import tr
from . import backtoclip, habits

US = 1_000_000
TICK_MS = 66                         # the red clip and the header meters grow this often


def device_id(dev):
    return bytes(dev.id().data()).hex()


def inputs():
    """The microphones there are: [(id, name)], the system's default first."""
    default = QMediaDevices.defaultAudioInput()
    devs = list(QMediaDevices.audioInputs())
    devs.sort(key=lambda d: d.id() != default.id())
    return [(device_id(d), d.description()) for d in devs if not d.isNull()]


def find_device(spec):
    """The device a track's rec_input names ({"id", "name"}; None: the system's default), else the default."""
    if spec:
        for d in QMediaDevices.audioInputs():
            if device_id(d) == spec.get("id"):
                return d
        for d in QMediaDevices.audioInputs():                  # (the id of a device may change after a restart; its name not)
            if d.description() == spec.get("name"):
                return d
    return QMediaDevices.defaultAudioInput()


def _format(dev):
    """A 16-bit format the device takes: 48 kHz if it can, mono or stereo as it gives."""
    pref = dev.preferredFormat()
    channels = max(1, min(2, pref.channelCount() or 1))
    for rate in (48000, 44100, pref.sampleRate()):
        for ch in (channels, 1, 2):
            fmt = QAudioFormat()
            fmt.setSampleRate(rate)
            fmt.setChannelCount(ch)
            fmt.setSampleFormat(QAudioFormat.Int16)
            if dev.isFormatSupported(fmt):
                return fmt
    fmt = QAudioFormat()
    fmt.setSampleRate(48000)
    fmt.setChannelCount(channels)
    fmt.setSampleFormat(QAudioFormat.Int16)
    return fmt


class Tap(QObject):
    """One input device, open while a readied track uses it: how loud it is now, and while recording, the WAV."""
    failed = Signal(str)

    def __init__(self, dev, parent=None):
        super().__init__(parent)
        self.dev = dev
        self.fmt = _format(dev)
        self.rate, self.channels = self.fmt.sampleRate(), self.fmt.channelCount()
        self.peak = 0.0
        self.writer, self.peaks, self.carry = None, [], b""
        self.source = QAudioSource(dev, self.fmt, self)
        self.source.setBufferSize(self.rate * self.channels * 2)           # (a second: a slow picture must not lose sound)
        self.source.stateChanged.connect(lambda *_a: self._state())
        self.io = self.source.start()
        if self.io is not None:
            self.io.readyRead.connect(self._read)

    def _state(self):
        err = self.source.error()                              # (QAudio's and QtAudio's enums do not compare equal: by name)
        if getattr(err, "name", str(err)).split(".")[-1] not in ("NoError", "UnderrunError"):
            self.failed.emit(tr("麥克風無法使用：{name}").format(name=self.dev.description()))

    def _read(self):
        data = bytes(self.io.readAll().data())
        if not data:
            return
        self.peak = max(self.peak, recording.level(data))
        if self.writer is not None:
            self.writer.write(data)
            got, self.carry = recording.peaks(data, self.channels, self.rate, self.carry)
            self.peaks += got

    def take_peak(self):
        """The loudest since it was last asked (the header meter)."""
        p, self.peak = self.peak, 0.0
        return p

    def begin(self, path):
        if self.io is not None:
            self.io.readAll()                                  # (what came before is not part of it)
        self.writer, self.peaks, self.carry = recording.WavWriter(path, self.channels, self.rate), [], b""

    def end(self):
        """(path, duration us) of what was recorded."""
        w, self.writer = self.writer, None
        if w is None:
            return None
        self._read()                                           # (the last of it)
        w.close()
        return w.path, w.duration_us()

    def close(self):
        self.end()
        self.source.stop()
        self.source.deleteLater()


class Recorder(QObject):
    """The Taps of the readied tracks: armed {track id: rec_input}."""
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.taps = {}                   # device id -> Tap
        self.armed = {}                  # track id -> device id
        self.files = None                # while recording: device id -> path

    def set_armed(self, armed):
        if self.files is not None:       # (a track readied or not while recording counts from the next take)
            self.pending = armed
            return
        self.pending = None
        self.armed = {}
        for tid, spec in armed.items():
            dev = find_device(spec)
            if dev.isNull():
                self.failed.emit(tr("找不到麥克風"))
                continue
            key = device_id(dev)
            if key not in self.taps:
                tap = self.taps[key] = Tap(dev, self)
                tap.failed.connect(self.failed)
            self.armed[tid] = key
        for key in [k for k in self.taps if k not in self.armed.values()]:
            self.taps.pop(key).close()

    def level(self, tid):
        tap = self.taps.get(self.armed.get(tid))
        return tap.peak if tap is not None else 0.0

    def take_levels(self):
        """{track id: the loudest since last asked}."""
        got = {key: tap.take_peak() for key, tap in self.taps.items()}
        return {tid: got.get(key, 0.0) for tid, key in self.armed.items()}

    @property
    def recording(self):
        return self.files is not None

    def start(self, folder, names):
        """Record every readied track's device into folder; names {track id: the track's name} name the files."""
        self.files = {}
        for tid, key in self.armed.items():
            if key not in self.files:
                path = recording.unique_path(folder, recording.file_name(names.get(tid)))
                self.taps[key].begin(path)
                self.files[key] = path

    def live(self):
        """{track id: (duration us, peaks)} of what is being recorded."""
        out = {}
        for tid, key in self.armed.items():
            tap = self.taps.get(key)
            if tap is not None and tap.writer is not None:
                out[tid] = (tap.writer.duration_us(), tap.peaks)
        return out

    def stop(self):
        """[(track id, path, duration us)] - a device recorded for several tracks gives each the same file."""
        done = {}
        for key in self.files or {}:
            got = self.taps[key].end() if key in self.taps else None
            if got is not None:
                done[key] = got
        self.files = None
        out = [(tid, *done[key]) for tid, key in self.armed.items() if key in done]
        if getattr(self, "pending", None) is not None:
            self.set_armed(self.pending)
        return out

    def close(self):
        for tap in self.taps.values():
            tap.close()
        self.taps, self.armed, self.files = {}, {}, None


class RecordControl(QObject):
    """Between the timeline's R buttons, the player and the project."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.rec = Recorder(self)
        self.rec.failed.connect(lambda m: win.statusBar().showMessage(m, 8000))
        self.start_us = 0
        self.proj = None                       # (the project it is recorded in)
        self.counting = 0
        self.loop = None
        self.tick = QTimer(self)
        self.tick.setInterval(TICK_MS)
        self.tick.timeout.connect(self._tick)
        self.count_timer = QTimer(self)
        self.count_timer.setInterval(1000)
        self.count_timer.timeout.connect(self._count)
        self.badge = None
        tl = win.timeline
        tl.armChanged.connect(self.arm)

    # -- readied tracks ----------------------------------------------------------------------------------------
    def arm(self):
        """The timeline's readied tracks changed (or a track's input did): open what they need."""
        if self.win.timeline.armed and not self._allowed():
            return
        tl, level = self.win.timeline, self.win.container() if self.win.proj else None
        if self.rec.recording and not set(self.rec.armed) <= tl.armed:      # (a recording track let go, or gone): it ends
            self.stop()
            return
        if level is None:
            tl.armed = set()
            self.rec.set_armed({})
        else:
            tracks = {t["id"]: t for t in level["tracks"] if t["kind"] == "audio"}
            tl.armed &= set(tracks)
            self.rec.set_armed({tid: tracks[tid].get("rec_input") for tid in tl.armed})
        if tl.armed or self.rec.recording:
            self.tick.start()
        else:
            self.tick.stop()
            tl.levels = {}
        tl.update()

    def _allowed(self):
        """Whether the microphone may be used (Android asks the user the first time: arm() runs again on the answer)."""
        try:
            from PySide6.QtCore import QMicrophonePermission
        except ImportError:
            return True
        app, perm = QCoreApplication.instance(), QMicrophonePermission()
        status = app.checkPermission(perm)
        if status == Qt.PermissionStatus.Granted:
            return True
        if status == Qt.PermissionStatus.Undetermined:
            app.requestPermission(perm, self, lambda *_a: self.arm())
            return False
        self.win.timeline.armed = set()
        self.win.timeline.update()
        self.win.statusBar().showMessage(tr("沒有使用麥克風的權限"), 6000)
        return False

    def busy(self):
        return self.rec.recording or self.counting > 0

    # -- recording -----------------------------------------------------------------------------------------
    def toggle(self):
        if self.rec.recording:
            self.stop()
        elif self.counting:
            self.cancel_count()
        else:
            self.start()

    def folder(self):
        win = self.win
        if win.root:
            return library.folder_dir(win.proj, win.root, self._lib_folder()["id"])
        return os.path.join(win.cache_dir(), recording.FOLDER)

    def _lib_folder(self):
        """The library's folder 錄音 at its top (made the first time)."""
        proj = self.win.proj
        for f in library.lib(proj)["folders"]:
            if f.get("parent") is None and f.get("recordings"):
                return f
        f = library.add_folder(proj, tr(recording.FOLDER))
        f["recordings"] = True
        self.win.dirty = True
        return f

    def start(self):
        win = self.win
        if win.proj is None or win.page_rules.refuse():
            return
        if not win.timeline.armed:
            win.statusBar().showMessage(tr("先按聲音軌道上的 R，選要錄在哪一條"), 5000)
            return
        if win.player.worker.playing:
            win.player.worker.set_playing(False)
        self.counting = int(habits.state.get("count_in") or 0)
        if self.counting:
            self._show_badge(str(self.counting))
            self.count_timer.start()
        else:
            self._begin()

    def _count(self):
        self.counting -= 1
        if self.counting > 0:
            self._show_badge(str(self.counting))
            return
        self.count_timer.stop()
        self._hide_badge()
        self._begin()

    def cancel_count(self):
        self.counting = 0
        self.count_timer.stop()
        self._hide_badge()

    def _begin(self):
        win = self.win
        if win.proj is None or not win.timeline.armed:
            return
        folder = self.folder()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            win.statusBar().showMessage(tr("無法建立錄音資料夾：{e}").format(e=exc), 8000)
            return
        level = win.container()
        names = {t["id"]: t.get("name") or "audio" for t in level["tracks"]}
        self.start_us = round(win.playhead_us())
        self.proj = win.proj
        try:
            self.rec.start(folder, names)
        except OSError as exc:
            self.rec.files = None
            win.statusBar().showMessage(tr("無法開始錄音：{e}").format(e=exc), 8000)
            return
        w = win.player.worker
        self.loop = w.loop
        w.set_loop(None)                                   # (a recording goes straight on, it does not loop)
        w.set_playing(True)
        win.timeline.recording = {}
        self.tick.start()
        win.statusBar().showMessage(tr("錄音中… 按空白鍵或 Shift+R 停止"))

    def stop(self):
        win = self.win
        w = win.player.worker
        w.set_playing(False)
        w.set_loop(self.loop)
        got = self.rec.stop()
        win.timeline.recording = {}
        self.arm()
        win.statusBar().clearMessage()
        if win.proj is None or win.proj is not self.proj:
            backtoclip.say_other_project(win, [path for _tid, path, dur in got if dur >= recording.SHORTEST_US])
            return
        kept = []
        for tid, path, dur in got:
            if dur < recording.SHORTEST_US:
                if all(p != path for _, p, _ in kept):
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                continue
            kept.append((tid, path, dur))
        if not kept:
            win.statusBar().showMessage(tr("錄音太短，沒有留下"), 4000)
            return
        level = win.container()
        here = {t["id"] for t in level["tracks"]}
        folder = self._lib_folder()["id"]
        paths = list(dict.fromkeys(p for _, p, _ in kept))
        probes = {}
        for p in paths:
            try:
                probes[library.norm(p)] = library.probe(p)
            except Exception:
                probes[library.norm(p)] = {"kind": "audio", "duration_us": next(d for _, q, d in kept if q == p)}
        items = {library.norm(it["path"]): it for it in library.add_files(win.proj, paths, folder, probes, reuse=True)}
        for key, it in items.items():                      # (the Media folder's watcher may have listed it half recorded)
            it.update(probes[key], folder=folder)
        win.dirty = True
        win.fs_epoch += 1
        win.refresh_library()
        start = self.start_us

        def place(proj):
            level = win.container(proj)
            clips = []
            for tid, path, dur in kept:
                c = library.clip_from(items[library.norm(path)], start)
                c["duration_us"] = c.get("duration_us") or dur
                recording.place(level, tid, c)
                clips.append(c)
            return clips

        if not all(tid in here for tid, _, _ in kept):     # (its track went, or another level is open): kept in the library only
            win.statusBar().showMessage(tr("錄音已放進素材庫的「錄音」資料夾"), 6000)
            return
        with win.page_rules.allowed():                     # (it was begun where the track could be recorded on)
            clips = win.apply_root("錄音", place)
        if not clips:
            win.statusBar().showMessage(tr("錄音已放進素材庫的「錄音」資料夾"), 6000)
            return
        win._select_new(clips)
        win.seek(round((start + max(d for _, _, d in kept)) / US * win.fps))   # (the playhead where the take ended)
        win.statusBar().showMessage(tr("已錄下 {s:.1f} 秒").format(s=max(d for _, _, d in kept) / US), 4000)

    def _tick(self):
        tl = self.win.timeline
        tl.levels = self.rec.take_levels()
        if self.rec.recording:
            tl.recording = {tid: (self.start_us, dur, pk) for tid, (dur, pk) in self.rec.live().items()}
            if not self.win.player.worker.playing and tl.recording:     # (past the timeline's end, or nothing on it yet): the
                win = self.win                                          # playhead goes on with what is recorded
                win.pos = round((self.start_us + max(d for _, d, _ in tl.recording.values())) / US * win.fps)
                tl.set_position(win.pos, follow=True, playing=True)
                win.show_time()
        tl.update()

    # -- the count-in's number over the preview ---------------------------------------------------------
    def _show_badge(self, text):
        pv = self.win.preview
        if self.badge is None:
            self.badge = QLabel(pv)
            self.badge.setAlignment(Qt.AlignCenter)
            self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
            f = QFont()
            f.setPointSize(64)
            f.setBold(True)
            self.badge.setFont(f)
            self.badge.setStyleSheet("color: #ff5a5a; background: rgba(0,0,0,120); border-radius: 16px;")
        self.badge.setText(text)
        self.badge.resize(160, 160)
        self.badge.move((pv.width() - 160) // 2, (pv.height() - 160) // 2)
        self.badge.show()
        self.badge.raise_()

    def _hide_badge(self):
        if self.badge is not None:
            self.badge.hide()

    def shutdown(self):
        if self.rec.recording:
            self.stop()
        self.cancel_count()
        self.rec.close()
