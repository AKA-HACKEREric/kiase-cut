"""The node editor itself (not the rendering) on the real display with a real project, in an isolated HOME.

    python tools/nodeuibench.py PROJECT.kiasecut.json                 this tree, 3 runs
    python tools/nodeuibench.py PROJECT --runs 5 before=/old/tree after=.   two trees, runs taking turns
    python tools/nodeuibench.py PROJECT --profile out.prof            one run under cProfile (--only "edit one node": that operation alone)

The project is opened as tools/uibench.py does (a copy, see tools/benchhome.py); its first clip with a node effect is
shown in the node editor. Timed: drawing the graph at a few zooms, dragging one node and all of them, moving the view,
zooming, the pointer just moving over the nodes. "… paint" is the time inside the nodes' and links' own paint, the
rest of an operation is Qt and the screen.
Run it under the memory cap (see tools/benchhome.py).
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import benchhome  # noqa: E402

ZOOMS = (1.0, 0.5, 0.29, 0.15)
OPS = ["nodes", "links"] + [f"draw at {z}" for z in ZOOMS] + [f"draw at {z} paint" for z in ZOOMS] + \
      ["drag one node", "drag one node paint", "drag every node", "drag every node paint", "draw after dragging all", "press on a node", "let go of a node",
       "move the view", "zoom step", "zoom: one frame", "pointer over nodes", "rebuild", "edit one node"]


def child(argv):
    import json
    import statistics
    benchhome.source_path()
    path = argv[argv.index("--project") + 1]
    prof_out = argv[argv.index("--profile") + 1] if "--profile" in argv else None
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    prof_box = []
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from kiasecut import fx, project
    from kiasecut.ui import node_items
    from kiasecut.ui.main_window import MainWindow

    app = QApplication(["kiasecut"])
    MainWindow.relink = lambda *a, **k: True
    win = MainWindow()
    win.resize(1600, 940)
    win.show()
    res = {}

    def settle():
        for _ in range(3):
            app.processEvents()

    painted = [0.0]
    for cls in (node_items.NodeItem, node_items.Link, node_items.RerouteItem, node_items.FrameItem):
        def wrap(real):
            def paint(self, *a, **k):
                t0 = time.perf_counter()
                real(self, *a, **k)
                painted[0] += (time.perf_counter() - t0) * 1000
            return paint
        cls.paint = wrap(cls.paint)

    def timed(name, fn, n, paint=False):
        ts, ps = [], []
        mine = prof_box and only == name                  # (--only: the profile holds this operation alone)
        if mine:
            prof_box[0].enable()
        for i in range(n):
            painted[0] = 0.0
            t = time.perf_counter()
            fn(i)
            settle()
            ts.append((time.perf_counter() - t) * 1000)
            ps.append(painted[0])
        if mine:
            prof_box[0].disable()
        res[name] = statistics.median(ts)
        if os.environ.get("NODEBENCH_EACH"):
            res[name + " each"] = [round(x, 1) for x in ts]
        res[name + " worst"] = max(ts)
        if paint:
            res[name + " paint"] = statistics.median(ps)

    def run():
        settle()
        win.path = path
        win.set_project(project.load(path))
        for _ in range(20):
            settle()
        ed = win.nodes
        if ed.eid is None:                              # (the project was not left on a node effect: its first clip that has one)
            def clips(tracks):
                for tr_ in tracks:
                    for c in tr_.get("clips") or []:
                        yield c
                        yield from clips(c.get("tracks") or [])
            for kid, comp in [(None, win.proj)] + list((win.proj.get("compounds") or {}).items()):
                clip = next((c for c in clips(comp.get("tracks") or [])
                             if any(e.get("filter") in fx.GRAPHS for e in c.get("effects") or [])), None)
                if clip is not None:
                    if kid is not None:
                        win.open_compound_entry(kid)
                        settle()
                    win.timeline.select(clip)
                    break
            settle()
        win.panels.show("nodes")
        for _ in range(10):
            settle()
        v = ed.view
        if not v.isVisible() or ed.eid is None:
            raise SystemExit("the node editor shows no graph")
        res["nodes"], res["links"] = len(v.items_by_id), len(v.link_items)
        prof = None
        if prof_out:
            import cProfile
            prof = cProfile.Profile()
            prof_box.append(prof)
            if not only:
                prof.enable()
        vp = v.viewport()
        box = v.scene().itemsBoundingRect()

        def look(z):
            v.resetTransform()
            v.scale(z, z)
            v.centerOn(box.center())
            settle()
        for z in ZOOMS:
            look(z)
            timed(f"draw at {z}", lambda i: vp.update(), 30, True)
        look(0.5)
        nodes = [x for x in v.items_by_id.values() if isinstance(x, node_items.NodeItem)]
        it = min(nodes, key=lambda x: (x.sceneBoundingRect().center() - box.center()).manhattanLength())
        v.centerOn(it.sceneBoundingRect().center())
        settle()
        res["view px"] = vp.width() * vp.height()
        at = v.mapFromScene(it.mapToScene(it.w / 2, 8))
        v.scene().clearSelection()
        t = time.perf_counter()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, at)
        settle()
        res["press on a node"] = (time.perf_counter() - t) * 1000
        timed("drag one node", lambda i: QTest.mouseMove(vp, at + QPoint(3 * (i % 40), 2 * (i % 40))), 60, True)
        mine = prof_box and only == "let go of a node"
        if mine:
            prof_box[0].enable()
        t = time.perf_counter()
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, at)
        settle()
        res["let go of a node"] = (time.perf_counter() - t) * 1000
        if mine:
            prof_box[0].disable()
        for x in v.items_by_id.values():
            x.setSelected(True)
        settle()
        QTest.mousePress(vp, Qt.LeftButton, Qt.ShiftModifier, at)
        for x in v.items_by_id.values():
            x.setSelected(True)
        settle()
        timed("drag every node", lambda i: QTest.mouseMove(vp, at + QPoint(3 * (i % 40), 2 * (i % 40))), 60, True)
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, at)
        settle()
        v.scene().clearSelection()
        settle()
        timed("draw after dragging all", lambda i: vp.update(), 30, True)
        h = v.horizontalScrollBar()
        timed("move the view", lambda i: h.setValue(h.value() + (7 if i % 20 < 10 else -7)), 60)
        timed("zoom step", lambda i: v.zoom_by(1.1 if i % 2 else 1 / 1.1, vp.rect().center()), 40)
        ts = []                                         # (one frame of a zoom going on: what is felt; "zoom step" waits till every node is sharp again)
        for i in range(40):
            settle()
            t = time.perf_counter()
            v.zoom_by(1.04, vp.rect().center()) if i < 20 else v.zoom_by(1 / 1.04, vp.rect().center())
            app.processEvents()
            ts.append((time.perf_counter() - t) * 1000)
        res["zoom: one frame"], res["zoom: one frame worst"] = statistics.median(ts), max(ts)
        timed("pointer over nodes", lambda i: QTest.mouseMove(vp, QPoint(100 + (i % 50) * 20, 100 + (i % 7) * 60)), 100)
        timed("rebuild", lambda i: ed.rebuild(False), 10)
        nid = it.nid                                    # (a real edit, all the way through the window: one node turned off and on)
        timed("edit one node", lambda i: win.on_node_mute(ed.eid, [nid], i % 2 == 0), 10)
        if not res["draw at 0.5 paint"]:
            raise SystemExit("nothing was drawn: the window is not on screen (locked, or the display is off)")
        if prof:
            prof.disable() if not only else None
            prof.dump_stats(prof_out)
        print(json.dumps(res))
        sys.stdout.flush()
        os._exit(0)

    def safe():
        try:
            run()
        except BaseException:
            import traceback
            traceback.print_exc()
            sys.stdout.flush()
            os._exit(1)
    QTimer.singleShot(1500, safe)
    app.exec()


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("sources", nargs="*", help="label=path of source trees to time (default: this one)")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--profile")
    ap.add_argument("--only", help="with --profile: profile this operation alone (its name in the table)")
    ap.add_argument("--home", default=benchhome.DEFAULT_ROOT)
    a = ap.parse_args(argv)
    sources = benchhome.parse_sources(a.sources)
    root = benchhome.prepare(a.home)

    def args_for(_label):
        return ["--project", benchhome.copy_project(a.project, root)]     # a fresh copy for every run
    if a.profile:
        src = next(iter(sources.values()))
        print(benchhome.run_child(__file__, args_for(None) + ["--profile", os.path.abspath(a.profile)] + (["--only", a.only] if a.only else []), root, src))
        return
    res = benchhome.interleave(__file__, args_for, sources, a.runs, root)
    keys = []
    for k in OPS:
        keys += [k] if k in ("nodes", "links", "press on a node", "let go of a node") or k.endswith("paint") else [k, k + " worst"]
    benchhome.table(res, keys)


if __name__ == "__main__":
    if "--child" in sys.argv:
        child(sys.argv[1:])
    else:
        main(sys.argv[1:])
