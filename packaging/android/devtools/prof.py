import threading, collections, sys, time, traceback
prof = {"n": 0, "by": collections.defaultdict(collections.Counter), "names": {}}
def sampler(seconds=6.0):
    names = {t.ident: t.name for t in threading.enumerate()}
    me = threading.get_ident()
    end = time.time() + seconds
    while time.time() < end:
        for tid, fr in sys._current_frames().items():
            if tid == me: continue
            st = traceback.extract_stack(fr)
            own = [f for f in st if "/kiasecut/" in f.filename]
            leaf = st[-1]
            key = " < ".join(f"{f.name}:{f.lineno}" for f in reversed(own[-4:])) + f" || leaf {leaf.filename.split('/')[-1]}:{leaf.name}:{leaf.lineno}"
            prof["by"][names.get(tid, str(tid))][key] += 1
        prof["n"] += 1
        time.sleep(0.02)
def start_prof(seconds=6.0):
    prof["n"] = 0; prof["by"].clear()
    threading.Thread(target=sampler, args=(seconds,), daemon=True).start()
def show_prof(top=7):
    print("samples", prof["n"])
    for name, c in prof["by"].items():
        busy = sum(v for k, v in c.items())
        print(f"== {name}")
        for k, v in c.most_common(top):
            print(f"  {100*v/max(1,prof['n']):.0f}%  {k[:330]}")
print("prof ok")
