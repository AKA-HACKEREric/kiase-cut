"""An isolated HOME for timing the real app (tools/startbench.py, tools/uibench.py).

The app run with the user's own HOME writes to the real settings, the real Library and the real Projects folder
(which may be links to another drive). So every timed run gets a HOME of its own:

- ~/.config/KiaseCut/KiaseCut.conf is copied, with the real home folder in it rewritten to the isolated one (Windows has the settings
  in the registry: they are left alone, and the program starts with its own defaults);
- Documents/KiaseCut/Library and Projects are real, empty folders (never links);
- a test project is only ever a copy (its .json and its Media folder, links followed) in the isolated Projects.

Each timed run is a fresh process started with run_child(): held in that HOME as a test is (tests/apart.py: a variable moves neither
the settings nor 文件 on Windows; so the folder's name begins as those of the tests' homes do), and PYTHONDONTWRITEBYTECODE unset (without .pyc files imports look ~0.16 s slower than when the app is started
normally). The settings file is copied again before every run, so one run's changes do not reach the next; caches
(shaders, thumbnails) stay, as they do for the user.

Run the bench scripts under a memory cap:
    systemd-run --user --scope --quiet -p MemoryMax=2500M -p MemorySwapMax=0 -- choom -n 900 -- timeout 600 python ...
"""
import importlib.util
import json
import os
import re
import shutil
import statistics
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _apart():
    """tests/apart.py of the tree this script is in, loaded without its package (which puts this very process in a home)."""
    spec = importlib.util.spec_from_file_location("kiasecut_bench_apart", os.path.join(REPO, "tests", "apart.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


apart = _apart()
REAL_HOME = os.path.expanduser("~")
DEFAULT_ROOT = os.path.join(REAL_HOME, ".cache", apart.PREFIX + "bench")


def _real_dir(path):
    """path as a real, empty-or-ours folder: a link there is removed (not what it points at)."""
    if os.path.islink(path):
        os.unlink(path)
    os.makedirs(path, exist_ok=True)
    return path


def prepare(root=DEFAULT_ROOT):
    """Make (or refresh) the isolated HOME at root and return root."""
    root = os.path.abspath(root)
    if root == REAL_HOME or REAL_HOME.startswith(root + os.sep):
        raise SystemExit(f"benchhome: {root} would be the real home folder")
    if not apart.is_home(root):
        raise SystemExit(f"benchhome: the folder's name has to begin with {apart.PREFIX}: {root}")
    os.makedirs(root, exist_ok=True)
    conf_dir = _real_dir(os.path.join(root, ".config", "KiaseCut"))
    src = os.path.join(REAL_HOME, ".config", "KiaseCut", "KiaseCut.conf")
    text = open(src, encoding="utf-8").read() if os.path.exists(src) else "[General]\n"
    text = text.replace(REAL_HOME, root)
    # anything still pointing outside the isolated home (another drive, say) is dropped from the copy
    text = "\n".join(line for line in text.split("\n")
                     if not re.match(r"^\w+=(/run/media|/media|/mnt)/", line))
    with open(os.path.join(conf_dir, "KiaseCut.conf"), "w", encoding="utf-8") as f:
        f.write(text)
    base = _real_dir(os.path.join(root, "Documents", "KiaseCut"))
    for name in ("Library", "Projects", "auto-save"):
        _real_dir(os.path.join(base, name))
    return root


def copy_project(path, root=DEFAULT_ROOT):
    """A copy of the project file at path (its .json and Media folder) inside the isolated Projects; its new path."""
    path = os.path.abspath(path)
    folder = os.path.dirname(path)
    dest = os.path.join(root, "Documents", "KiaseCut", "Projects", "bench-" + os.path.basename(folder))
    os.makedirs(dest, exist_ok=True)
    shutil.copy2(path, os.path.join(dest, os.path.basename(path)))   # fresh every time: a run may have saved it
    media = os.path.join(folder, "Media")
    if os.path.isdir(media) and not os.path.isdir(os.path.join(dest, "Media")):
        shutil.copytree(media, os.path.join(dest, "Media"), symlinks=False)
    return os.path.join(dest, os.path.basename(path))


def child_env(root, src):
    env = dict(os.environ, **apart.environment(root))
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env["KIASECUT_BENCH_SRC"] = os.path.abspath(src)
    return env


def run_child(script, args, root, src, timeout=300):
    """Run script (a path) with args in a fresh process under the isolated HOME, with src first on sys.path; the
    JSON object its last output line holds, or None (its output is shown then)."""
    prepare(root)
    r = subprocess.run([sys.executable, script, "--child", *args], env=child_env(root, src),
                       capture_output=True, text=True, timeout=timeout)
    for line in reversed(r.stdout.strip().split("\n")):
        if line.startswith("{"):
            return json.loads(line)
    sys.stderr.write(f"run failed ({r.returncode}):\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}\n")
    return None


def source_path():
    """In a child: the source tree to time (put first on sys.path). The child is held in its home from here on, by this tree's tests/ -
    the one that is timed may be older than that."""
    src = os.environ.get("KIASECUT_BENCH_SRC") or REPO
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]   # no tools/*.py shadowing a module
    sys.path.insert(0, REPO)
    import tests  # noqa: F401
    sys.path.remove(REPO)
    sys.path.insert(0, src)
    return src


def interleave(script, args_for, sources, runs, root, warmup=1):
    """Run each source tree runs times, taking turns (A B A B ...), after warmup untimed runs each (.pyc, shader
    cache); {label: [result, ...]}."""
    out = {label: [] for label in sources}
    for _ in range(warmup):
        for label, src in sources.items():
            run_child(script, args_for(label), root, src)
    for i in range(runs):
        for label, src in sources.items():
            r = run_child(script, args_for(label), root, src)
            if r is not None:
                out[label].append(r)
            print(f"  run {i + 1}/{runs} {label}: " + ("ok" if r else "FAILED"), file=sys.stderr, flush=True)
    return out


def table(results, keys, unit="ms"):
    """Print the median (and range) of each key over the runs of each source tree, side by side."""
    labels = list(results)
    w = max(len(k) for k in keys) + 2
    print(" " * w + "".join(f"{lab:>28}" for lab in labels))
    for k in keys:
        row = f"{k:<{w}}"
        for lab in labels:
            vals = [r[k] for r in results[lab] if k in r]
            if vals:
                row += f"{statistics.median(vals):9.1f} {unit} ({min(vals):.0f}–{max(vals):.0f})".rjust(28)
            else:
                row += f"{'—':>28}"
        print(row)


def parse_sources(items):
    """'label=path' (or just a path) items into {label: path}; none given: the tree this script is in, as 'now'."""
    if not items:
        return {"now": REPO}
    out = {}
    for it in items:
        label, _, path = it.rpartition("=")
        out[label or os.path.basename(os.path.normpath(it))] = path
    return out
