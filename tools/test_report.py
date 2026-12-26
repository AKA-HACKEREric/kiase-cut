"""Put the JSON results of several tools/run_tests.py runs (the CI shards) together into one summary.

    python tools/test_report.py results-*.json [--expect N] [--summary FILE]
    python tools/test_report.py --durations RESULTS.json ...

Exit code 1 when a file failed or hung (and is not in tests/known_failing.txt), or when fewer than N results came
(a shard that was cancelled or timed out wrote none).

--durations makes no summary but brings tests/test_durations.json (what shares the files out over the shards) up to date: each
file's time is the median over the results given, so give it those of a few CI runs (one machine can be a third slower than the
next). `gh run download RUN -p "test-results-*" -D DIR` gets a run's. A failed or hung file's time says nothing and is not used."""
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_tests  # noqa: E402


def durations(paths):
    """{test file: seconds}, the median over the results in paths."""
    secs = {}
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for r in json.load(f)["results"]:
                if r["status"] in ("ok", "ok-crash", "known"):
                    secs.setdefault(r["name"], []).append(r["secs"])
    return {name: round(statistics.median(s), 1) for name, s in secs.items()}


def main(argv):
    argv, update = run_tests.take(argv, "--durations", False)
    if update:
        times = durations(argv)
        run_tests.save_durations(times)
        print(f"{len(times)} files' times from {len(argv)} results")
        return 0
    argv, expect = run_tests.take(argv, "--expect")
    argv, summary = run_tests.take(argv, "--summary")
    results, walls = [], []
    for path in argv:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        results += data["results"]
        walls.append(data.get("wall", 0))
    import glob
    names = [os.path.basename(f)[:-3] for f in glob.glob(os.path.join(run_tests.TESTS, "test_*.py"))]
    skip = run_tests.read_list(run_tests.CI_SKIP)
    skipped = {n: skip[n] for n in names if n in skip}
    missing = sorted(set(names) - set(skipped) - {r["name"] for r in results})
    text = run_tests.summary_markdown(results, skipped)
    if walls:
        text += f"\n最慢的一份花了 {max(walls) / 60:.1f} 分鐘（{len(walls)} 份同時跑）。\n"
    if expect and len(argv) < int(expect):
        text += f"\n## ❌ 只收到 {len(argv)} / {expect} 份結果：有一份被取消或逾時了，請看那一份的紀錄。\n"
    if missing:
        text += "\n## ❌ 沒有結果的測試檔\n\n" + "\n".join(f"- `{n}`" for n in missing) + "\n"
    print(text)
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    bad = [r for r in results if r["status"] in run_tests.BAD]
    return 1 if bad or missing or (expect and len(argv) < int(expect)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
