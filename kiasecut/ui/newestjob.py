"""Work done on a thread of its own, one job at a time, the newest one waiting (older waiting ones are dropped): the scopes
(scopes_panel.py) and the 移動路線 (motion_trail.py)."""
import threading

from PySide6.QtCore import QObject

IDLE_S = 5.0                                       # a thread without work ends after this long; the next job makes another


class NewestJob(QObject):
    """work(*job) is called on that thread; it tells what it made by a signal of its own, and lets no exception out."""
    NAME = "newest job"                            # the thread's

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lock = threading.Condition()
        self.waiting = None                        # the job to do next
        self.busy = False
        self.runner = None                         # (not self.thread: that hides QObject.thread())

    def work(self, *job):
        raise NotImplementedError

    def submit(self, *job):
        with self.lock:
            self.waiting = job
            if self.runner is None or not self.runner.is_alive():
                self.runner = threading.Thread(target=self._run, name=self.NAME, daemon=True)
                self.runner.start()
            self.lock.notify()

    def _run(self):
        while True:
            with self.lock:
                if self.waiting is None:
                    self.lock.wait(timeout=IDLE_S)
                    if self.waiting is None:
                        self.runner = None if self.runner is threading.current_thread() else self.runner
                        return
                job = self.waiting
                self.waiting = None
                self.busy = True
            self.work(*job)
            job = None                             # (what it was about is not kept while nothing is asked for)
            with self.lock:
                self.busy = False

    def idle(self):
        with self.lock:
            return self.waiting is None and not self.busy
