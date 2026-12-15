"""下載管理: a download runs in the background and can be stopped; 設定 ▸ 下載 shows it; 自動字幕's 在背景下載 hides the
dialog with the download going on and recognises once it is done, tells where to find it once (不再提醒), and 取消 stops only what the dialog started."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from kiasecut import autosub  # noqa: E402
from kiasecut.ui import ask, autosub_dialog, downloads  # noqa: E402

APP = QApplication.instance() or QApplication([])


def wait_for(cond, s=5.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        APP.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


class Fake:
    """A download that writes `steps` pieces, each after the gate lets it (gate.set()), or fails."""

    def __init__(self, folder, key, steps=5, fail=False):
        self.path = os.path.join(folder, key.replace(":", "_"))
        self.steps, self.fail, self.go = steps, fail, True
        self.item = downloads.Item(key, key, steps * 10, lambda: self.path, self.fetch, lambda: os.path.exists(self.path))

    def fetch(self, progress, cancelled):
        for i in range(self.steps):
            while not self.go:
                if cancelled():
                    raise autosub.Cancelled("")
                time.sleep(0.005)
            if cancelled():
                raise autosub.Cancelled("")
            if self.fail:
                raise autosub.AutoSubError("no network")
            progress((i + 1) * 10, self.steps * 10)
            time.sleep(0.01)
        open(self.path, "w").close()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.m = downloads.Manager()
        patch = mock.patch.object(downloads, "_manager", self.m)
        patch.start()
        self.addCleanup(patch.stop)
        self.fakes = {}

    def fake(self, key, **kw):
        f = self.fakes[key] = Fake(self.dir, key, **kw)
        self.m.items[key] = f.item
        return f


class Manager(Base):
    def test_downloads_in_the_background_with_progress(self):
        self.fake("t:a")
        seen, ended = [], []
        self.m.changed.connect(seen.append)
        self.m.finished.connect(lambda k, s: ended.append((k, s)))
        job = self.m.start("t:a")
        self.assertIs(self.m.start("t:a"), job)          # (already going: the same one)
        self.assertTrue(wait_for(lambda: ended))
        self.assertEqual(ended, [("t:a", downloads.DONE)])
        self.assertEqual(job.percent(), 100)
        self.assertTrue(self.m.items["t:a"].present())
        self.assertGreater(len(seen), 1)

    def test_cancel_and_failure(self):
        slow = self.fake("t:slow")
        slow.go = False
        self.fake("t:bad", fail=True)
        ended = {}
        self.m.finished.connect(lambda k, s: ended.__setitem__(k, s))
        self.m.start("t:slow")
        self.m.start("t:bad")
        self.assertTrue(self.m.running("t:slow"))
        self.m.cancel("t:slow")
        self.assertTrue(wait_for(lambda: len(ended) == 2))
        self.assertEqual(ended, {"t:slow": downloads.CANCELLED, "t:bad": downloads.FAILED})
        self.assertIn("no network", self.m.job("t:bad").error)
        self.assertFalse(self.m.items["t:slow"].present())

    def test_settings_page_follows_the_downloads(self):
        f = self.fake("t:a")
        f.go = False
        page = downloads.DownloadsPage()
        state, bar, act = page.rows["t:a"]                    # (one button a row, in one column)
        self.assertEqual((state.text(), act.text()), ("未下載", "下載"))
        act.click()
        self.assertTrue(wait_for(lambda: self.m.running("t:a")))
        self.assertTrue(wait_for(lambda: state.text().endswith("/ 0.0 MB")))     # (how much of how much, beside the bar)
        self.assertEqual((act.text(), bar.isHidden(), bar.isTextVisible()), ("取消", False, False))
        f.go = True
        self.assertTrue(wait_for(lambda: state.text() == "已下載"))
        self.assertEqual((act.text(), bar.isHidden()), ("刪除", True))
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            act.click()
        self.assertFalse(os.path.exists(f.path))
        self.assertEqual(state.text(), "未下載")


class Notice(unittest.TestCase):
    def test_not_shown_again_once_ticked(self):
        ask.set_notice("background_download", True)
        self.addCleanup(ask.set_notice, "background_download", True)
        shown = []

        def exec_(box):
            shown.append(box.text())
            box.checkBox().setChecked(True)
            return QMessageBox.Ok
        with mock.patch.object(QMessageBox, "exec", exec_):
            ask.notice(None, "background_download", "t", "first")
            ask.notice(None, "background_download", "t", "second")
        self.assertEqual(shown, ["first"])
        self.assertFalse(ask.notice_on("background_download"))


class Dialog(Base):
    def make(self):
        clip = {"id": "c1", "media": {"path": "/no/such.wav"}, "start_us": 0, "duration_us": 1_000_000}
        patches = [mock.patch.object(autosub_dialog.build, "audio_streams", return_value=[]),
                   mock.patch.object(autosub_dialog.build, "audio_stream", return_value=0),
                   mock.patch.object(autosub_dialog.edit, "has_sound", return_value=True),
                   mock.patch.object(autosub, "program", return_value="/bin/true"),
                   mock.patch.object(autosub, "has_model", side_effect=lambda m: os.path.exists(self.fakes["whisper:" + m].path))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for key in ("whisper:small", "whisper:medium", "whisper:large-v3-turbo", "whisper:vad"):
            self.fake(key).go = False
        dlg = autosub_dialog.AutoSubDialog([clip], [{"id": "t1", "kind": "audio", "clips": [clip]}])
        dlg.recognise = mock.Mock()
        return dlg

    def test_background_keeps_the_download_going_then_recognises(self):
        dlg = self.make()
        dlg.show()
        dlg.start()
        notes = []
        dlg.note.connect(notes.append)
        self.assertTrue(self.m.running("whisper:small") and self.m.running("whisper:vad"))
        self.assertFalse(dlg.background.isHidden())
        told = []
        with mock.patch.object(autosub_dialog.ask, "notice", side_effect=lambda *a: told.append(a[1])):
            dlg.background.click()
        self.assertEqual(told, ["background_download"])
        self.assertFalse(dlg.isVisible())
        self.assertTrue(self.m.running("whisper:small"))     # (still going)
        for f in self.fakes.values():
            f.go = True
        self.assertTrue(wait_for(lambda: not self.m.running()))
        self.assertEqual(self.m.job("whisper:small").state, downloads.DONE)
        self.assertTrue(wait_for(lambda: dlg.recognise.called))      # (by itself, the dialog still hidden)
        self.assertTrue(any("下載模型" in n for n in notes))         # (the progress went to the status bar)
        self.assertFalse(dlg.isVisible())

    def test_waits_then_recognises_and_cancel_stops_only_its_own(self):
        dlg = self.make()
        self.m.start("whisper:vad")                         # (started earlier, in the background)
        dlg.start()
        self.assertEqual(dlg.own, ["whisper:small"])
        dlg.reject()
        self.assertTrue(wait_for(lambda: not self.m.running("whisper:small")))
        self.assertEqual(self.m.job("whisper:small").state, downloads.CANCELLED)
        self.assertTrue(self.m.running("whisper:vad"))

        old = list(self.fakes.values())
        dlg = self.make()
        dlg.start()
        for f in old + list(self.fakes.values()):
            f.go = True
        self.assertTrue(wait_for(lambda: dlg.recognise.called))
        self.assertTrue(dlg.background.isHidden())


if __name__ == "__main__":
    unittest.main()
