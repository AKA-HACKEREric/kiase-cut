"""The video pictures of the layers' small pictures (MainWindow.layer_thumb) where there is no MLT engine to ask (mltlib.ENABLED):
every one is an ffmpeg started for it, 0.05 - 1 s, and up to 200 layers are drawn at once when their panel opens.

look() gives a picture that has been read, and else has it read on a thread of its own: the layer is drawn without it for now, and
again once it is there, as a layer that was changed is (MainWindow.draw_due_layer_thumbs). The thread knows files, times and sizes
only: the project is not looked at there, nor is anything drawn."""
import collections
import sys
import threading

from PySide6.QtCore import QObject, Signal

from .. import renderexport

KEEP_BYTES = 32 << 20             # small pictures: 46 x 26 on the screen, read at the source's size halved as often as it can be


class LayerVideos(QObject):
    _one = Signal(object, object)            # (the thread to the window's: what was asked for, its picture or None)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.pictures = collections.OrderedDict()        # (path, us, w, h) -> its picture, or None: it cannot be read
        self.bytes = 0
        self.asked = collections.OrderedDict()           # the same -> the ids of the layers waiting for it, in the order they are read
        self.cv = threading.Condition()
        self.todo = collections.deque()                  # (what the thread reads next)
        self.worker = None
        self.closed = False
        self._one.connect(self._came)

    def begin(self, cid):
        """Layer cid is about to be drawn: what it asked for before and does not have yet is not read for it any more."""
        for key in [k for k, ids in self.asked.items() if cid in ids]:
            self.asked[key].discard(cid)
            if not self.asked[key]:
                del self.asked[key]                      # (the thread leaves it out)

    def look(self, cid, path, us, w, h):
        """(the picture of the file at source time us for layer cid, whether that is all there is to come)."""
        key = (path, us, w, h)
        if key in self.pictures:
            self.pictures.move_to_end(key)
            return self.pictures[key], True
        if self.closed:
            return None, True
        if key not in self.asked:
            self.asked[key] = set()
            with self.cv:
                self.todo.append((key, self.win.proj["fps"]))
                if self.worker is None:
                    self.worker = threading.Thread(target=self._run, name="layer videos", daemon=True)
                    self.worker.start()
                self.cv.notify()
        self.asked[key].add(cid)
        return None, False

    def forget(self):
        """Another project is open."""
        with self.cv:
            self.todo.clear()
        self.asked.clear()
        self.pictures.clear()
        self.bytes = 0

    def stop(self):
        """The program ends (runs() says when the thread has)."""
        self.closed = True
        self.forget()
        with self.cv:
            self.cv.notify()

    def runs(self):
        return self.worker is not None and self.worker.is_alive()

    def _came(self, key, img):
        waiting = self.asked.pop(key, None)
        if waiting is None:                              # (nobody waits for it any more; of the project before)
            return
        self.pictures[key] = img
        self.bytes += img.sizeInBytes() if img is not None else 0
        while self.bytes > KEEP_BYTES and len(self.pictures) > 1:
            _key, old = self.pictures.popitem(last=False)
            self.bytes -= old.sizeInBytes() if old is not None else 0
        self.win._layer_thumbs_due |= waiting
        if not self.win.layer_thumb_timer.isActive():    # (not put off by each one that comes)
            self.win.layer_thumb_timer.start()

    def _run(self):
        while True:
            with self.cv:
                while not self.todo and not self.closed:
                    self.cv.wait()
                if self.closed:
                    return
                key, fps = self.todo.popleft()
            if key not in self.asked:
                continue
            video = renderexport._Video(fps, 1920, 1080)
            try:
                img = video(*key)
            except Exception as exc:                     # (the layer is drawn without it, as the preview does, which says so)
                print(f"kiasecut: a layer's small picture: {type(exc).__name__}: {exc}", file=sys.stderr)
                img = None
            finally:
                video.close()
            try:
                self._one.emit(key, img)
            except RuntimeError:                         # (the window is gone)
                return
