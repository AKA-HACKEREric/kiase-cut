"""The start and the end of an export through MLT (Engine.start). MLT makes the thread that writes the file first and marks the consumer as
running afterwards. When the thread was quicker, the export ended at once with an empty file, or was never over: it stayed at 0 %.

It is made to be quicker here, every time: with a small library put before the system's own pthread_create (Linux), which returns late from
making that thread, and with MLT's mark set once more after the thread has ended (anywhere)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import test_upright as files  # noqa: E402
from kiasecut import build, mltlib  # noqa: E402
from kiasecut.client import EngineClient  # noqa: E402
from test_mlt_fit import mlt_works  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
LATE = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <string.h>
#include <unistd.h>

/* pthread_create, back a second late when the thread is the one of MLT's avformat consumer */
int pthread_create(pthread_t *thread, const pthread_attr_t *attr, void *(*run)(void *), void *arg)
{
    static int (*real)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
    Dl_info at;
    if (!real)
        real = dlsym(RTLD_NEXT, "pthread_create");
    int made = real(thread, attr, run, arg);
    if (dladdr((void *) run, &at) && at.dli_fname && strstr(at.dli_fname, "libmltavformat"))
        sleep(1);
    return made;
}
"""
ENGINE = """
import ctypes as C, json, sys, time
from kiasecut import engine
eng = engine.Engine()
start = eng.m.consumer_start


def late(cons):
    failed = start(cons)
    while LATE and not eng.m.consumer_is_stopped(cons):
        time.sleep(.01)
    if LATE:
        eng.m.set(cons, running=1)
    return failed


def closed(cons):
    held.append(count(cons))
    close(cons)


held, close, count = [], eng.m.consumer_close, eng.m.lib.mlt_properties_ref_count
count.argtypes = [C.c_void_p]
eng.m.consumer_start, eng.m.consumer_close = late, closed
try:
    print("SAID" + json.dumps(dict(eng.export(sys.argv[1], sys.argv[2], {"in": 0, "out": 3}, lambda _said: None), held=held[0])))
except engine.Unfinished as exc:
    print("SAID" + json.dumps({"unfinished": str(exc)}))
"""


@unittest.skipUnless(build.find_ffmpeg() and mlt_works(), "no ffmpeg or MLT")
class Start(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        view = files.view_of(files.photo(self.tmp, 1, ".png"), "image")
        self.xml = build.build(view, os.path.join(self.tmp, "cache"), os.path.join(self.tmp, "x.mlt"))
        self.out = f"{self.tmp}/out.mp4"

    def said(self, late, out=None, **env):
        """What an engine says of an export of four frames. One that never ends is stopped, and an error here."""
        run = subprocess.run([sys.executable, "-c", ENGINE.replace("LATE", str(late)), self.xml, out or self.out], capture_output=True, text=True,
                             timeout=30, env=dict(mltlib.env(), **env), cwd=ROOT)
        got = [line[4:] for line in run.stdout.splitlines() if line.startswith("SAID")]
        self.assertEqual(len(got), 1, run.stderr[-2000:])
        return json.loads(got[0])

    def frames(self):
        raw = subprocess.run([build.find_ffmpeg(), "-v", "error", "-i", self.out, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60).stdout
        return len(raw) / (files.UP[0] * files.UP[1] * 3)

    @unittest.skipUnless(sys.platform.startswith("linux") and CC, "Linux, with a C compiler")
    def test_the_thread_is_quicker_than_the_mark(self):
        with open(f"{self.tmp}/late.c", "w") as fh:
            fh.write(LATE)
        subprocess.run([CC, "-shared", "-fPIC", "-o", f"{self.tmp}/late.so", f"{self.tmp}/late.c", "-ldl"], check=True, timeout=60)
        self.assertIn("done", self.said(False, LD_PRELOAD=f"{self.tmp}/late.so"))
        self.assertEqual(self.frames(), 4)

    def test_marked_as_running_after_its_end(self):
        self.assertIn("done", self.said(True))
        self.assertEqual(self.frames(), 4)

    def test_its_threads_have_ended_when_it_is_closed(self):
        """The frames read ahead hold on to it: with one of them left, closing it does nothing, and its threads draw on while the program ends."""
        self.assertEqual(self.said(False)["held"], 1)

    def test_a_file_that_cannot_be_written_is_told(self):
        """(it was 'done', like one that was)"""
        self.assertIn("unfinished", self.said(False, f"{self.tmp}/no/such/folder/out.mp4"))
        eng = EngineClient(16, 16)
        try:
            with self.assertRaisesRegex(RuntimeError, "MLT 沒有把檔案寫完"):
                eng.export(self.xml, f"{self.tmp}/no/such/folder/out.mp4", None, **{"in": 0, "out": 3})
        finally:
            eng.close()

    def test_done_with_no_file_or_an_empty_one_is_not_done(self):
        """Whatever the reason."""
        for left in (None, b""):
            with self.subTest(left=left):
                eng = EngineClient(16, 16)
                try:
                    if left is not None:
                        open(self.out, "wb").close()
                    eng._read = lambda: {"done": self.out, "elapsed": 0.25}
                    with self.assertRaisesRegex(RuntimeError, "沒有寫出檔案"):
                        eng.export(self.xml, self.out, None)
                finally:
                    eng.close()


if __name__ == "__main__":
    unittest.main()
