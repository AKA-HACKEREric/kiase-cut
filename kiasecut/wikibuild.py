"""Draws the 說明 Wiki's demo pictures (wikidemo.DIR) with the real filter engine, in a process of its own (python -m kiasecut.wikibuild):
a big filter's first compile can freeze a process for a while (see fxthumbs), so the window must not be the one doing it.

    python -m kiasecut.wikibuild [--force] [filter ref ...]     (no refs: all of them; without --force it does nothing when the pictures are current)
    python -m kiasecut.wikibuild --sheet out.png ...            (also one picture of all that were drawn, to look them over)

The pictures go to a folder beside DIR first and replace it only when all are drawn, so the wiki never sees half of them. One program at
a time draws them (DIR.lock): two had shared that folder, and the set they left named pictures that were not there."""
import json
import os
import shutil
import sys

from . import fx, onlyone, wiki, wikidemo

WAIT_S = 600                       # how long one waits for another that is drawing them


def replace(work, final):
    """The folder work becomes final, whole or not at all: what was there is moved aside first, and back if that is as far as it gets
    (Windows moves no folder with an open file in it)."""
    aside = final + ".old"
    shutil.rmtree(aside, ignore_errors=True)
    there = os.path.isdir(final)
    if there:
        os.replace(final, aside)
    try:
        os.replace(work, final)
    except OSError:
        if there:
            os.replace(aside, final)
        raise
    shutil.rmtree(aside, ignore_errors=True)


def build(refs=None, log=print, unless=lambda: False):
    """Draws the demos of `refs` (all when None) into wikidemo.DIR; returns [(ref, [(caption, picture)])] of what was drawn. While
    another program draws them it waits; unless(): asked then, whether there is nothing left to do."""
    final = wikidemo.DIR.rstrip("/\\")
    os.makedirs(os.path.dirname(os.path.abspath(final)), exist_ok=True)
    lock = onlyone.wait(final + ".lock", WAIT_S)
    if lock is None:
        raise TimeoutError(f"another program has been drawing the wiki's pictures for {WAIT_S} s")
    with lock:
        return [] if unless() else _build(final, refs, log)


def _build(final, refs, log):
    fx.BIG = 1 << 60                                      # (no precompile on a second context: in a program with no window it leaves the next compile failing)
    work = final + ".new"                                 # (one that was ended half way left it)
    shutil.rmtree(work, ignore_errors=True)
    if refs:                                              # (some only: start from what is there)
        if os.path.isdir(final):
            shutil.copytree(final, work)
    os.makedirs(os.path.join(work, "_in"), exist_ok=True)
    stamp = wikidemo.stamp()
    eng = fx.Engine()
    for name, make in wikidemo.SAMPLES.items():
        wikidemo.tile(wikidemo.shown(wikidemo.premultiplied(make()))).save(os.path.join(work, "_in", name + ".png"))
    index_path = os.path.join(work, "index.json")
    try:
        with open(index_path, encoding="utf-8") as fh:
            index = json.load(fh)
    except (OSError, ValueError):
        index = {}
    rows = []
    for ref in refs or sorted(wiki.known_refs()):
        if ref == "builtin:nodes/picture":
            continue
        try:
            tiles = wikidemo.make(eng, ref)
        except Exception as exc:                          # (one filter that does not run must not stop the rest)
            log("!", ref, exc)
            continue
        folder = os.path.join(work, wikidemo.slug(ref))
        shutil.rmtree(folder, ignore_errors=True)
        index.pop(wikidemo.slug(ref), None)
        if not tiles:
            continue
        os.makedirs(folder)
        for i, (_caption, img, _kind) in enumerate(tiles):
            wikidemo.tile(img).save(os.path.join(folder, f"{i}.png"))
        index[wikidemo.slug(ref)] = [[c, k] for c, _img, k in tiles]
        rows.append((ref, [(c, img) for c, img, _k in tiles]))
        log(ref, len(tiles))
    with open(index_path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=0, sort_keys=True)
    with open(os.path.join(work, "stamp.txt"), "w", encoding="utf-8") as fh:
        fh.write(stamp)
    replace(work, final)
    return rows


def sheet(rows, path):
    from PIL import Image, ImageDraw
    tw, th = 100, 56
    img = Image.new("RGB", (8 * (tw + 4) + 6, len(rows) * (th + 18) + 6), (30, 30, 30))
    d = ImageDraw.Draw(img)
    for r, (ref, tiles) in enumerate(rows):
        y = 6 + r * (th + 18)
        d.text((6, y), ref.replace("builtin:", ""), fill=(255, 255, 255))
        for i, (_c, t) in enumerate(tiles[:8]):
            img.paste(t.resize((tw, th)), (6 + i * (tw + 4), y + 14))
    img.save(path)


def main(argv):
    out = None
    if "--sheet" in argv[:-1]:                            # (anywhere: tools/make_wiki_demos.py puts --force first)
        i = argv.index("--sheet")
        out, argv = argv[i + 1], argv[:i] + argv[i + 2:]
    force = "--force" in argv
    refs = [a for a in argv if a != "--force"]
    if not (force or refs or out) and wikidemo.current():
        return 0
    try:
        rows = build(refs or None, lambda *a: print(*a, flush=True), lambda: not (force or refs or out) and wikidemo.current())
    except (fx.FilterError, OSError) as exc:              # (no OpenGL, no room: the wiki has those it had, or none)
        print(exc, file=sys.stderr)
        return 1
    if out and rows:
        sheet(rows, out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
