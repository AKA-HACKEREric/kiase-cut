"""Run the test modules named in selftest_modules.txt one after another; a line per module goes to selftest_out.txt."""
import os, sys, time, threading, traceback, unittest, io
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = os.path.join(HERE, "selftest_out.txt")
names = open(os.path.join(HERE, "selftest_modules.txt")).read().split()
done = set()
if os.path.exists(OUT):
    done = {l.split()[1] for l in open(OUT) if l.startswith(("END", "BEGIN"))}
os.environ["QT_QPA_PLATFORM"] = "android"
from PySide6.QtWidgets import QApplication
qapp = QApplication.instance() or QApplication(["kiasecut"])
state = {"mod": ""}
def watch():
    n = 0
    while True:
        time.sleep(30); n += 30
        with open(os.path.join(HERE, "selftest_frames.txt"), "w") as f:
            f.write(f"{state['mod']} t={n}\n")
            for tid, fr in sys._current_frames().items():
                f.write(f"--- {tid}\n" + "".join(traceback.format_stack(fr)))
threading.Thread(target=watch, daemon=True).start()
def log(s):
    with open(OUT, "a") as f:
        f.write(s + "\n")
    print(s, flush=True)
for name in names:
    if name in done:
        continue
    state["mod"] = name
    log(f"BEGIN {name}")
    t = time.time()
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName("tests." + name)
        buf = io.StringIO()
        res = unittest.TextTestRunner(stream=buf, verbosity=1).run(suite)
        log(f"END {name} ran={res.testsRun} fail={len(res.failures)} err={len(res.errors)} skip={len(res.skipped)} {time.time()-t:.1f}s")
        for kind, items in (("FAIL", res.failures), ("ERROR", res.errors)):
            for test, tb in items:
                log(f"  {kind} {test.id()}\n" + "\n".join("    " + l for l in tb.strip().splitlines()[-22:]))
    except BaseException:
        log(f"END {name} LOADERROR\n" + traceback.format_exc())
log("ALLDONE")
os._exit(0)
