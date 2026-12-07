"""自動字幕…: asks which sound of the selected clip to listen to, the language, the model and the track the words go to, then
recognises it in the background (autosub.py) and hands the words back as resultReady([(start_us, end_us, words)], track id)."""
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from .. import autosub, build, edit
from ..i18n import tr
from .inspector import ComboBox


class Worker(QThread):
    step = Signal(str)
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, clips, stream, lang, model, prompt="", vad=True):
        super().__init__()
        self.clips, self.stream, self.lang, self.model, self.prompt, self.vad = clip, stream, lang, model, prompt, vad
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

    def __init__(self, clips, tracks, parent=None):
        """clips: the selected sound clips (the first one is the primary); tracks: the level's tracks (the picture ones can
        take the words, and the sound ones can be listened to whole)."""
        super().__init__(parent)
        clip = clips[0]
        here = next((t["clips"] for t in tracks if any(c["id"] == clip["id"] for c in t["clips"])), clips)
        self.track_clips = [c for c in here if edit.has_sound(c) and c.get("media")]
        picked = {c["id"] for c in clips}
        self.clips = [c for c in self.track_clips if c["id"] in picked] or clips      # (the sounds of one track: on two they would overlap)
        self.worker = None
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
        self.scope.addItem(tr("選取的片段（{n} 個）").format(n=len(self.clips)), "selected")
        if len(self.track_clips) > len(self.clips):
            self.scope.addItem(tr("整條軌道（{n} 個片段）").format(n=len(self.track_clips)), "track")
            self.scope.setCurrentIndex(1 if len(self.clips) == 1 else 0)
        form.addRow(tr("範圍"), self.scope)
        self.lang = ComboBox()
        for k, name in (("zh", tr("中文")), ("en", "English"), ("auto", tr("自動偵測（中英夾雜）"))):
            self.lang.addItem(name, k)
        form.addRow(tr("語言"), self.lang)
        self.model = ComboBox()
        for k, (_, size) in autosub.MODELS.items():
            state = tr("已下載") if autosub.has_model(k) else tr("第一次使用要下載 {m} MB").format(m=size // 1_000_000)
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

    def start(self):
        for w in (self.stream, self.scope, self.lang, self.model, self.prompt, self.vad, self.track, self.go):
            w.setEnabled(False)
        self.worker = Worker(self.track_clips if self.scope.currentData() == "track" else self.clips, self.stream.currentData(), self.lang.currentData(), self.model.currentData(), self.prompt.text(), self.vad.isChecked())
        self.worker.step.connect(self.status.setText)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _done(self, items):
        self.resultReady.emit(items, self.track.currentData())
        self.accept()

    def _failed(self, msg):
        if not msg:
            self.reject()
            return
        self.status.setText(msg)
        for w in (self.stream, self.scope, self.lang, self.model, self.prompt, self.vad, self.track, self.go):
            w.setEnabled(True)

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop = True
            self.worker.wait(5000)
        super().reject()
