"""自動字幕…: asks which sound of the selected clip to listen to, the language, the model and the track the words go to, then
recognises it in the background (autosub.py) and hands the words back as resultReady([(start_us, end_us, words)], track id).
A model not there yet is downloaded first by the download manager (downloads.py): 在背景下載 hides the dialog (behind is then True), and
once the download is done the recognition starts by itself, its steps said through note(text) (the window's status bar). The clips are
looked up when it starts: meanwhile they may have been moved, and an undo makes new ones. (autosub_control.py opens it.)"""
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from .. import autosub, build, edit
from ..i18n import tr
from . import closedwindows, downloads
from .inspector import ComboBox


class Worker(QThread):
    step = Signal(str)
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, clips, stream, lang, model, prompt="", vad=True):
        super().__init__()
        self.clips, self.stream, self.lang, self.model, self.prompt, self.vad = clips, stream, lang, model, prompt, vad
        self.stop = False

    def run(self):
        try:
            self.done.emit(autosub.transcribe_clips(self.clips, self.stream, self.lang, self.model, self.step.emit, lambda: self.stop, self.prompt, self.vad))
        except autosub.Cancelled:
            self.failed.emit("")
        except Exception as exc:
            self.failed.emit(str(exc))


class AutoSubDialog(QDialog):
    resultReady = Signal(list, object)
    note = Signal(str)                               # (behind: what it is doing, for the status bar)

    def __init__(self, clips, tracks, now, parent=None):
        """clips: the selected sound clips (the first one is the primary); tracks: the level's tracks (the picture ones can
        take the words, and the sound ones can be listened to whole); now(clip ids): copies of those clips as they are by then,
        without those that are gone."""
        super().__init__(parent)
        clip = clips[0]
        here = next((t["clips"] for t in tracks if any(c["id"] == clip["id"] for c in t["clips"])), clips)
        whole = [c["id"] for c in here if edit.has_sound(c) and c.get("media")]
        picked = {c["id"] for c in clips}
        some = [cid for cid in whole if cid in picked] or [c["id"] for c in clips]      # (the sounds of one track: on two they would overlap)
        self.ids, self.now = {"track": whole, "selected": some}, now
        self.worker = None
        self.behind = False                              # (在背景下載 pressed: hidden, going on by itself)
        self.stopped = False                             # (stop_behind: what the thread said before that may still be on its way here)
        self.waiting, self.own = [], []                  # download keys this dialog waits for, and those of them it started
        self.setWindowTitle(tr("自動字幕"))
        self.setModal(True)
        self.resize(420, 0)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.stream = ComboBox()
        streams = build.audio_streams(clip["media"]["path"])
        for n in range(max(len(streams), 1)):
            self.stream.addItem(build.stream_label(streams, n) if streams else tr("音軌 {n}").format(n=1), n)
        self.stream.setCurrentIndex(min(build.audio_stream(clip), self.stream.count() - 1))
        form.addRow(tr("音軌"), self.stream)
        self.scope = ComboBox()
        self.scope.addItem(tr("選取的片段（{n} 個）").format(n=len(some)), "selected")
        if len(whole) > len(some):
            self.scope.addItem(tr("整條軌道（{n} 個片段）").format(n=len(whole)), "track")
            self.scope.setCurrentIndex(1 if len(some) == 1 else 0)
        form.addRow(tr("範圍"), self.scope)
        self.lang = ComboBox()
        for k, name in (("zh", tr("中文")), ("en", "English"), ("auto", tr("自動偵測（中英夾雜）"))):
            self.lang.addItem(name, k)
        form.addRow(tr("語言"), self.lang)
        self.model = ComboBox()
        for k, (_, size) in autosub.MODELS.items():
            job = downloads.manager().job(downloads.model_key(k))
            state = (tr("已下載") if autosub.has_model(k) else
                     tr("下載中 {p}%").format(p=job.percent()) if job and job.state == downloads.RUNNING else
                     tr("第一次使用要下載 {m} MB").format(m=size // 1_000_000))
            self.model.addItem(f"{k}（{state}）", k)
        form.addRow(tr("模型"), self.model)
        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText(tr("例如：缺斤少兩、人名、專有名詞"))
        self.prompt.setToolTip(tr("這支影片會出現的詞：辨識時會比較傾向用這些字，不保證每次都對"))
        form.addRow(tr("提示詞"), self.prompt)
        self.vad = QCheckBox(tr("只辨識有人聲的地方"))
        self.vad.setChecked(True)
        self.vad.setToolTip(tr("先找出有人說話的地方再辨識：字幕的時間貼著人聲，靜音裡不會多出字；第一次使用要另外下載約 1 MB"))
        form.addRow("", self.vad)
        self.track = ComboBox()
        self.track.addItem(tr("新軌道"), None)
        for t in reversed(tracks):
            if t["kind"] != "audio":
                self.track.addItem(t.get("name") or t["id"], t["id"])
        form.addRow(tr("輸出到軌道"), self.track)
        lay.addLayout(form)
        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.background = QPushButton(tr("在背景下載"))
        self.background.setToolTip(tr("關掉這個視窗，下載好之後自動開始辨識；進度在「設定 ▸ 下載」"))
        self.background.clicked.connect(self.to_background)
        self.background.hide()
        row.addWidget(self.background)
        row.addStretch(1)
        self.cancel = QPushButton(tr("取消"))
        self.cancel.clicked.connect(self.reject)
        self.go = QPushButton(tr("開始"))
        self.go.setDefault(True)
        self.go.clicked.connect(self.start)
        row.addWidget(self.cancel)
        row.addWidget(self.go)
        lay.addLayout(row)
        if not autosub.program():
            self.status.setText(tr("找不到 whisper.cpp 的 whisper-cli：放在程式的 tools 資料夾，或設定環境變數 KIASECUT_WHISPER。"))
            self.go.setEnabled(False)

    FIELDS = ("stream", "scope", "lang", "model", "prompt", "vad", "track", "go")

    def _lock(self, on):
        for name in self.FIELDS:
            getattr(self, name).setEnabled(not on)

    def start(self):
        self._lock(True)
        need = [self.model.currentData()] + (["vad"] if self.vad.isChecked() else [])
        self.waiting = [downloads.model_key(n) for n in need if not autosub.has_model(n)]
        if not self.waiting:
            self.recognise()
            return
        m = downloads.manager()
        m.changed.connect(self._download_progress)
        m.finished.connect(self._download_ended)
        self.own = [k for k in self.waiting if not m.running(k)]      # (one already going, started before: left going on 取消)
        for key in self.waiting:
            m.start(key)
        self.background.show()
        self._download_progress()

    def _download_progress(self, *_):
        m = downloads.manager()
        jobs = [m.job(k) for k in self.waiting if m.job(k)]
        if jobs:
            done, total = sum(j.done for j in jobs), sum(j.total for j in jobs)
            self.say(tr("下載模型… {p}%").format(p=100 * done // max(total, 1)))

    def say(self, text):
        if self.stopped:
            return
        self.status.setText(text)
        if self.behind:
            self.note.emit(text)

    def _stop_watching(self):
        m = downloads.manager()
        for sig, slot in ((m.changed, self._download_progress), (m.finished, self._download_ended)):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.background.hide()

    def _download_ended(self, key, state):
        if key not in self.waiting:
            return
        if state == downloads.DONE:
            self.waiting.remove(key)
            if not self.waiting:
                self._stop_watching()
                self.recognise()
            return
        m = downloads.manager()
        for k in self.own:
            m.cancel(k)
        self.waiting = []
        self._stop_watching()
        self._lock(False)
        self._failed(m.job(key).error if state == downloads.FAILED else "")

    def to_background(self):
        """在背景下載: the dialog is hidden (its exec() returns), the download goes on, and the recognition starts once it is done.
        (What there is to tell about it is told by who opened it, after exec(): the download may end while that is read.)"""
        self.behind = True
        closedwindows.keep(self)                         # (exec() returns, and with it goes the last name it has: it waits on by itself)
        self.background.hide()
        self.hide()

    def recognise(self):
        clips = self.now(self.ids[self.scope.currentData()])
        if not clips:
            self._failed(tr("要辨識的片段已經不在了"))
            return
        self.worker = Worker(clips, self.stream.currentData(), self.lang.currentData(), self.model.currentData(), self.prompt.text(), self.vad.isChecked())
        self.worker.step.connect(self.say)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _done(self, items):
        if self.stopped:
            return
        self.worker.wait()                               # (it has said its last, and may not have ended yet)
        self.resultReady.emit(items, self.track.currentData())
        if self.behind:
            self.deleteLater()
        else:
            self.accept()

    def _failed(self, msg):
        if self.stopped:
            return
        if self.worker is not None:
            self.worker.wait()
        if self.behind:
            if msg:
                self.note.emit(tr("自動字幕失敗：{e}").format(e=msg))
            self.deleteLater()
            return
        if not msg:
            self.reject()
            return
        self.status.setText(msg)
        self._lock(False)

    def _stop_waiting(self, downloads_too):
        if self.waiting:
            for k in self.own if downloads_too else ():
                downloads.manager().cancel(k)
            self.waiting = []
            self._stop_watching()

    def stop_behind(self, downloads_too=False):
        """See closedwindows.stop. (A download goes on unless downloads_too: the model is this computer's, not the project's.)"""
        self.stopped = True
        self._stop_waiting(downloads_too)
        if self.worker is not None:
            self.worker.stop = True
            if not self.worker.wait(closedwindows.STOP_MS):
                return                                   # (left as it is: a thread that runs must not be let go of)
        self.deleteLater()

    def reject(self):
        self._stop_waiting(True)                         # (取消 while downloading: the download stops too)
        if self.worker and self.worker.isRunning():
            self.worker.stop = True
            self.worker.wait(5000)
        super().reject()
