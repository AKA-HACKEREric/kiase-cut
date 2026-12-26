"""The video pictures of the layers' small pictures (MainWindow.layer_thumb): up to 200 layers are drawn at once when their panel opens,
and each takes time - the file is looked at first (ffprobe, 30 - 60 ms; which way up it is decides who reads it), then read, by the MLT
engine or, without it (mltlib.ENABLED), by an ffmpeg started for it, 0.05 - 1 s.

look() gives a picture that has been read, and else has it read on a thread of its own: the layer is drawn without it for now, and
again once it is there, as a layer that was changed is (MainWindow.draw_due_layer_thumbs). The thread knows files, times and sizes
only: the project is not looked at there, nor is anything drawn."""
import collections
import os
import sys
import threading

from PySide6.QtCore import QObject, Qt, Signal

from .. import gpu, renderexport, upright, videoreader

KEEP_BYTES = 32 << 20             # small pictures: 46 x 26 on the screen, kept at the source's size halved as often as it can be
TURN_S = 0.02                     # so long the interface waits for the end of a frame the preview is drawing (while it plays there is one in that time)
IDLE_S = 5.0                      # with nothing to read for so long the engine is ended (it holds the files open that it has read)


class LayerVideos(QObject):
    _one = Signal(object, object, object)    # (the thread to the window's: what was asked for, its picture or None, the file's size and date)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.pictures = collections.OrderedDict()        # (path, us, w, h) -> its picture, or None: it cannot be read
        self.bytes = 0
        self.failed = {}                                 # what cannot be read -> the file's size and date then: another try once they are others
        self.drawing = {}                                # layer id -> what it has looked for since it was last drawn whole: that stays (_fit)
        self.asked = collections.OrderedDict()           # the same -> the ids of the layers waiting for it, in the order they are read
        self.cv = threading.Condition()
        self.todo = collections.deque()                  # (what the thread reads next)
        self.worker = None
        self.closed = False
        self._one.connect(self._came)

    def take_turn(self):
        """Whether the layers may be drawn now: the card (gpu.ui_lock) is the caller's then, who gives it back. False: the preview draws."""
        return gpu.ui_lock.acquire(timeout=TURN_S)

    def begin(self, cid):
        """Layer cid is about to be drawn: what it asked for before and does not have yet is not read for it any more."""
        self.drawing[cid] = set()
        for key in [k for k, ids in self.asked.items() if cid in ids]:
            self.asked[key].discard(cid)
            if not self.asked[key]:
                del self.asked[key]                      # (the thread leaves it out)

    def look(self, cid, path, us, w, h):
        """(the picture of the file at source time us for layer cid, whether that is all there is to come)."""
        key = (path, us, w, h)
        self.drawing.setdefault(cid, set()).add(key)
        if key in self.failed and self.failed[key] != self._stamp(path):
            del self.failed[key], self.pictures[key]     # (a drive that was not there, a file still being copied)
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

    def drawn(self, cid):
        """Layer cid is drawn with all it looked for: its pictures may go."""
        self.drawing.pop(cid, None)
        self._fit()

    def _fit(self, *new):
        """No more than KEEP_BYTES of pictures, the ones not looked at for longest go first - but none of a layer that waits for others: two
        big ones of a layer, or of two layers, threw each other out and were read for ever. new: these stay too."""
        if self.bytes <= KEEP_BYTES:
            return
        waiting = self.win._layer_thumbs_due.union(*self.asked.values())            # (a layer that was deleted meanwhile is not drawn again)
        self.drawing = {cid: keys for cid, keys in self.drawing.items() if cid in waiting}
        wanted = set(new).union(*self.drawing.values())
        for k in [k for k in self.pictures if k not in wanted]:
            if self.bytes <= KEEP_BYTES:
                return
            old = self.pictures.pop(k)
            self.failed.pop(k, None)
            self.bytes -= old.sizeInBytes() if old is not None else 0

    @staticmethod
    def _stamp(path):
        try:
            st = os.stat(upright.path_of(path))
        except OSError:
            return None
        return st.st_size, st.st_mtime_ns

    def forget(self):
        """Another project is open."""
        with self.cv:
            self.todo.clear()
        self.asked.clear()
        self.failed.clear()
        self.drawing.clear()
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

    def _came(self, key, img, stamp):
        waiting = self.asked.pop(key, None)
        if waiting is None:                              # (nobody waits for it any more; of the project before)
            return
        self.pictures[key] = img
        if img is None:
            self.failed[key] = stamp
        self.bytes += img.sizeInBytes() if img is not None else 0
        self.win._layer_thumbs_due |= waiting
        self._fit(key)
        if not self.win.layer_thumb_timer.isActive():    # (not put off by each one that comes)
            self.win.layer_thumb_timer.start()

    def _run(self):
        video = None                                     # (one for all of them: the engine takes half a second to start)
        try:
            while True:
                with self.cv:
                    while not self.todo and not self.closed:
                        if not self.cv.wait(IDLE_S if video is not None else None) and video is not None and not self.todo:
                            video.close()
                            video = None
                    if self.closed:
                        return
                    key, fps = self.todo.popleft()
                if key not in self.asked:
                    continue
                if video is None:
                    video = renderexport._Video(fps, 1920, 1080)
                video.fps = fps
                stamp = self._stamp(key[0])
                try:
                    img = self._small(video(*key), *key[2:])
                except Exception as exc:                 # (the layer is drawn without it, as the preview does, which says so)
                    print(f"kiasecut: a layer's small picture: {type(exc).__name__}: {exc}", file=sys.stderr)
                    img = None
                    video.close()                        # (an engine that ended is not asked again)
                    video = None
                else:
                    video.readers.close()                # (the next picture is another file's, or somewhere else in this one)
                try:
                    self._one.emit(key, img, stamp)
                except RuntimeError:                     # (the window is gone)
                    return
        finally:
            if video is not None:
                video.close()

    @staticmethod
    def _small(img, w, h):
        """The engine gives a picture at the file's own size: 8 MB and more each, of which few would be kept."""
        if img is None:
            return None
        size = videoreader.stream_size(img.width(), img.height(), w, h)
        return img if (img.width(), img.height()) == size else img.scaled(*size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
