"""Run the tests, one file in a process of its own, and sum up.

    python tools/run_tests.py [test_name ...] [-t SECONDS] [-j JOBS] [--shard K/N] [--json OUT] [--summary FILE]

    (no names: every tests/test_*.py, less those in tests/ci_skip.txt when --ci is given)

All of them in one process (`unittest discover`) never finished: a test file that leaves a widget or a thread to the end of the process
crashes it there (a segmentation fault, an abort), and the crash takes the whole run's summary with it. Here a file whose tests all passed but
whose process then crashed is told apart ("ok, crashed at exit") from one that failed, and one that hangs is stopped after the time given.

  -t SECONDS     a file that has not ended after this long is stopped and counted as hung (default 300)
  -j JOBS        how many files run at once (default 1)
  --shard K/N    run only the K-th of N about equally long parts (1-based; the times in tests/test_durations.json share them out,
                 `tools/test_report.py --durations` brings them up to date from CI's reports - not needed for a new test, which
                 counts as 60 s)
  --ci           leave out the files tests/ci_skip.txt names (what a machine without a GPU, Blender, ... cannot run)
  --json OUT     write every file's result to OUT (tools/test_report.py puts several of them together); "times" of a file has the
                 seconds of each of its tests, setUp and tearDown with them (needs Python 3.12; none for a file that hung or crashed half way)
  --summary FILE add a Markdown summary to FILE (on GitHub Actions: $GITHUB_STEP_SUMMARY)
  --durations    rewrite tests/test_durations.json from this run's times

tests/known_failing.txt lists failures that are known and not this change's doing: they are shown but the exit code stays 0.
A line names a whole file (`test_motion`) or one test of it (`test_motion::FaderTest.test_hover`, or `test_motion::test_hover`),
then a reason after `#`. A file counts as known-failing when every test that failed in it is listed (or the file is), and a hung file
only when the file itself is listed. Exit code: 0 when nothing failed or hung but what is listed, 1 otherwise."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
KNOWN = os.path.join(TESTS, "known_failing.txt")
CI_SKIP = os.path.join(TESTS, "ci_skip.txt")
DURATIONS = os.path.join(TESTS, "test_durations.json")

sys.path.insert(0, TESTS)
import apart  # noqa: E402  (tests/apart.py)

BAD = ("FAIL", "hang")


def read_list(path):
    """{entry: reason} of a list file: one entry per line, the reason after '#', blank and '#' lines left out."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            entry, _, reason = line.partition("#")
            entry = entry.strip()
            if entry:
                out[entry] = reason.strip()
    return out


def failed_tests(text):
    """['Class.test_name', ...] of the tests unittest reported as FAIL or ERROR."""
    out = []
    for m in re.finditer(r"^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)", text, re.M):
        method, where = m.group(1), m.group(2)
        cls = where.split(".")[-2] if where.endswith("." + method) else where.split(".")[-1]
        out.append(f"{cls}.{method}")
    return out


def skipped_tests(text):
    """[(test, reason), ...] of what unittest -v said it skipped: on the line of the test's name, on the next one when it has a docstring,
    or set in when only one of its subtests was."""
    out, name = [], ""
    for line in text.splitlines():
        m = re.match(r" *(\w+) \([\w.]+\)", line)
        name = m.group(1) if m else name
        m = re.search(r"\.\.\. skipped (['\"])(.*)\1$", line)
        if m:
            out.append((name, m.group(2)))
    return out


def take_times(text):
    """(text without the table of durations, {"Class.test_name": seconds}): what unittest --durations and pytest --durations added.
    (Taken out: it stands between a failure and the end of the output, which is what tail() shows.)"""
    times = {}
    block = re.search(r"^Slowest test durations\n-+\n(.*?)(?=^-{70}\nRan )", text, re.M | re.S)
    if block:
        for secs, name in re.findall(r"^([\d.]+)s +\w+ \(([\w.]+)\)", block.group(1), re.M):
            times[".".join(name.split(".")[-2:])] = float(secs)
        return text[:block.start()] + text[block.end():], times
    line = r"^([\d.]+)s (?:setup|call|teardown) +\S+?\.py::(\S+)\n"
    for secs, name in re.findall(line, text, re.M):           # (pytest: its three parts apart)
        name = name.replace("::", ".")
        times[name] = round(times.get(name, 0.0) + float(secs), 3)
    return re.sub(r"^=+ slowest durations =+\n", "", re.sub(line, "", text, flags=re.M), flags=re.M), times


def uses_pytest(name):
    """A file written for pytest (plain `def test_...` functions, no unittest) is run by pytest."""
    with open(os.path.join(TESTS, name + ".py"), encoding="utf-8") as f:
        return "unittest" not in f.read()


def run_one(name, timeout):
    """Run a test file, in a home of its own (tests/apart.py: never the user's settings), which goes afterwards - also when the file
    hung or crashed."""
    if not os.path.exists(os.path.join(TESTS, name + ".py")):
        return dict(name=name, status="FAIL", note="no such test file", secs=0.0, text="", failed=[], skipped=[])
    home = apart.make_home()
    try:
        return run_in(home, name, timeout)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def run_in(home, name, timeout):
    env = dict(os.environ, **apart.environment(home), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"),
               PYTHONPATH=ROOT + os.pathsep + os.environ.get("PYTHONPATH", ""),
               PYTHONFAULTHANDLER="1")       # (a crash says where: "exit -11" alone gave nothing to go on)
    pytest = uses_pytest(name)
    cmd = [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "--durations=0", "--durations-min=0",
           f"tests/{name}.py"] if pytest else \
        [sys.executable, "-m", "unittest", "-v", *(["--durations", "0"] if sys.version_info >= (3, 12) else []), f"tests.{name}"]
    start = time.time()
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        out = exc.stderr or b""
        out = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
        return dict(name=name, status="hang", note=f"no end after {timeout} s", secs=time.time() - start, text=out, failed=[], skipped=[])
    text, times = take_times(proc.stderr + proc.stdout)
    if pytest:
        return dict(run_pytest_result(name, proc, text, time.time() - start), times=times)
    ran = re.search(r"^Ran (\d+) tests?", text, re.M)
    # (unittest's own last line, and no FAILED: a line of a test's output starting with "OK" made a failed file "ok, crashed at exit")
    passed = bool(re.search(r"^OK( \(.*\))?$", text, re.M)) and not re.search(r"^FAILED \(", text, re.M)
    res = dict(name=name, secs=time.time() - start, text=text, failed=failed_tests(text), skipped=skipped_tests(text), times=times,
               tests=int(ran.group(1)) if ran else 0)
    if proc.returncode == 0:
        return dict(res, status="ok", note=ran.group(0) if ran else "")
    if passed:
        return dict(res, status="ok-crash", note=f"{ran.group(0)}, then the process ended with {proc.returncode}")
    failed = re.search(r"^FAILED.*$", text, re.M)
    return dict(res, status="FAIL", note=failed.group(0) if failed else f"exit {proc.returncode}, no result (crashed?)")


def run_pytest_result(name, proc, text, secs):
    counts = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|error|errors|skipped)", text)}
    tests = sum(counts.values())
    res = dict(name=name, secs=secs, text=text, tests=tests,
               failed=re.findall(r"^(?:FAILED|ERROR) tests/[\w.]+::(\w+)", text, re.M),
               skipped=[("", m) for m in re.findall(r"^SKIPPED \[\d+\] [^:]+:\d+: (.*)$", text, re.M)])
    if proc.returncode == 0:
        return dict(res, status="ok", note=f"Ran {tests} tests (pytest)")
    if proc.returncode == 5:
        return dict(res, status="FAIL", note="pytest found no tests")
    return dict(res, status="FAIL", note=f"pytest: {text.strip().splitlines()[-1] if text.strip() else proc.returncode}")


def apply_known(res, known):
    """Turn a FAIL / hang whose every failure is listed in known_failing.txt into 'known'."""
    if res["status"] not in BAD:
        return res
    name = res["name"]
    if name in known:
        return dict(res, status="known", known=known[name])
    if res["status"] == "FAIL" and res["failed"]:
        reasons = []
        for t in res["failed"]:
            r = known.get(f"{name}::{t}", known.get(f"{name}::{t.split('.')[-1]}"))
            if r is None:
                return res
            reasons.append(r)
        return dict(res, status="known", known="; ".join(dict.fromkeys(reasons)))
    return res


def read_durations():
    """{test file: seconds} of tests/test_durations.json ({} when it is not there or not readable)."""
    try:
        with open(DURATIONS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_durations(new):
    """Bring tests/test_durations.json up to date with new ({test file: seconds}): a file not in new keeps its time, one that is no
    longer in tests/ is left out."""
    times = {n: s for n, s in {**read_durations(), **new}.items() if os.path.exists(os.path.join(TESTS, n + ".py"))}
    tmp = DURATIONS + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(sorted(times.items())), f, indent=0)
        f.write("\n")
    os.replace(tmp, DURATIONS)


def shard(names, k, n):
    """The k-th (1-based) of n parts of names, about equally long by the times in test_durations.json (60 s for a file not in it)."""
    times = read_durations()
    parts = [[0.0, []] for _ in range(n)]
    for name in sorted(names, key=lambda x: (-times.get(x, 60), x)):
        part = min(parts, key=lambda p: p[0])
        part[0] += times.get(name, 60)
        part[1].append(name)
    return parts[k - 1][1]            # (the longest first: a long file started last would leave the others' workers idle)


def tail(text, lines=30):
    """The last lines of a file's output, with the seeds its stress tests said (tests/stresskit.py: '[stress] name: seed n') put
    first when they are further up - a failure with a random seed could not be run again once its line was cut off."""
    rows = text.strip().splitlines()
    seeds = [ln for ln in rows[:-lines] if ln.startswith("[stress] ")]
    return "\n".join(seeds[-20:] + (["..."] if seeds else []) + rows[-lines:])


def summary_markdown(results, skipped, title="測試結果"):
    """A Markdown summary of results (and of the files skipped on purpose)."""
    by = {s: [r for r in results if r["status"] == s] for s in ("ok", "ok-crash", "known", "FAIL", "hang")}
    bad = by["FAIL"] + by["hang"]
    head = "❌" if bad else "✅"
    out = [f"## {head} {title}", "",
           "| 通過 | 通過（結束時崩潰）| 失敗 | 卡住 | 已知失敗 | 刻意略過的檔案 |",
           "|---:|---:|---:|---:|---:|---:|",
           f"| {len(by['ok'])} | {len(by['ok-crash'])} | {len(by['FAIL'])} | {len(by['hang'])} | {len(by['known'])} | {len(skipped)} |", ""]
    secs = sum(r["secs"] for r in results)
    out.append(f"{len(results)} 個測試檔，共 {sum(r.get('tests', 0) for r in results)} 個測試，執行時間總和 {secs / 60:.1f} 分鐘。")
    out.append("")
    for r in sorted(bad, key=lambda r: r["name"]):
        label = "卡住" if r["status"] == "hang" else "失敗"
        out += [f"<details open><summary><b>{label}：{r['name']}</b>（{r['secs']:.0f} 秒）{r['note']}</summary>", "",
                "```", tail(r["text"]) or "(沒有輸出)", "```", "</details>", ""]
    if by["known"]:
        out += ["### 已知失敗（tests/known_failing.txt，不算紅燈）", ""]
        out += [f"- `{r['name']}`：{', '.join(dict.fromkeys(r['failed'])) or r['status']} — {r['known']}" for r in sorted(by["known"], key=lambda r: r["name"])]
        out.append("")
    if skipped:
        out += ["### 在 CI 上略過的檔案（tests/ci_skip.txt）", ""]
        out += [f"- `{n}` — {why}" for n, why in sorted(skipped.items())]
        out.append("")
    reasons = {}
    for r in results:
        for _, why in r.get("skipped", []):
            reasons[why] = reasons.get(why, 0) + 1
    if reasons:
        out += ["<details><summary>略過的個別測試（unittest skip）</summary>", ""]
        out += [f"- {n} × {why}" for why, n in sorted(reasons.items(), key=lambda x: -x[1])]
        out += ["", "</details>", ""]
    slow = sorted(results, key=lambda r: -r["secs"])[:10]
    out += ["<details><summary>最慢的 10 個檔案</summary>", ""] + [f"- {r['name']}: {r['secs']:.0f} 秒" for r in slow] + ["", "</details>", ""]
    return "\n".join(out)


def take(argv, flag, has_value=True):
    if flag not in argv:
        return argv, None
    i = argv.index(flag)
    if has_value:
        return argv[:i] + argv[i + 2:], argv[i + 1]
    return argv[:i] + argv[i + 1:], True


def main(argv):
    argv, timeout = take(argv, "-t")
    argv, jobs = take(argv, "-j")
    argv, part = take(argv, "--shard")
    argv, ci = take(argv, "--ci", False)
    argv, json_out = take(argv, "--json")
    argv, summary = take(argv, "--summary")
    argv, durations = take(argv, "--durations", False)
    timeout = int(timeout or 300)
    jobs = int(jobs or 1)
    skipped = {}
    names = [os.path.basename(a)[:-3] if a.endswith(".py") else a for a in argv]
    if not names:
        names = [os.path.basename(f)[:-3] for f in sorted(glob.glob(os.path.join(TESTS, "test_*.py")))]
        if ci:
            skip = read_list(CI_SKIP)
            skipped = {n: skip[n] for n in names if n in skip}
            names = [n for n in names if n not in skip]
    if part:
        k, n = (int(x) for x in part.split("/"))
        names = shard(names, k, n)
        skipped = {}  # (the summary job lists them once)
    known = read_list(KNOWN)

    results = []

    def one(name):
        res = apply_known(run_one(name, timeout), known)
        if res["status"] != "ok":
            extra = f" [known: {res['known']}]" if res["status"] == "known" else ""
            msg = f"{res['status']:9} {name} ({res['secs']:.0f} s) {res['note']}{extra}"
            if res["status"] in BAD:
                msg += "".join(f"\n          failed: {t}" for t in dict.fromkeys(res["failed"]))
                msg += "\n" + "\n".join("          " + ln for ln in tail(res["text"], 20).splitlines())
            print(msg, flush=True)
        else:
            print(f"ok        {name} ({res['secs']:.0f} s)", flush=True)
        return res

    start = time.time()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(one, names))
    bad = [r for r in results if r["status"] in BAD]
    print(f"\n{len(names)} files in {time.time() - start:.0f} s, {len(bad)} failed or hung"
          f", {sum(r['status'] == 'known' for r in results)} known failing")
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump({"results": results, "skipped": skipped, "wall": time.time() - start}, f, ensure_ascii=False)
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(summary_markdown(results, skipped, f"測試結果（第 {part} 份）" if part else "測試結果") + "\n")
    if durations:
        save_durations({r["name"]: round(r["secs"], 1) for r in results})
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
