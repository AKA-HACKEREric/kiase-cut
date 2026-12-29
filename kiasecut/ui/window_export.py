"""The main window's part for export: the video, stills and a node's picture. One of MainWindow's bases (main_window.py); it
has no state of its own."""
import json
import os
import re
import tempfile
import threading
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from .. import build, gpu, pathfollow, project, relink, renderexport, soundmeter, sysmem, unread, workspace
from ..client import EngineClient
from ..i18n import tr
from ..session import OPEN_PREFIX
from . import closedwindows
from .export_dialog import ExportDialog, ExportProgress, InputLock, QUALITY
from .still_dialog import StillDialog
from .timeline import clock_code, US
from .unread_dialog import SHOWN, UnreadFiles, UnreadStills
from .window_common import BLANK_PREFIX, EXPORT_PICTURE_S


class ExportWindow:
    def begin_export(self, panel):
        """A video export starts, shown by panel (ExportProgress): the RAM preview is off and emptied and no preview
        picture is computed (the export has the memory and the card), and nothing but the panel can be worked."""
        if self.fullscreen:
            self.fullscreen.close()
        self.export_panel = panel
        panel.set_locked(self.preview_lock.on)
        panel.show()
        panel.raise_()
        panel.setFocus()
        self.player.worker.set_exporting(True)

        def allowed():
            bar = getattr(self, "android_bar", None)             # (預覽鎖定 stays at hand)
            return [panel] + ([bar.buttons["lock"]] if bar else [])

        self._input_lock = InputLock(self, allowed, panel.cancel)
        # (the desktop's global menu bar sends no events here: its menus are greyed out)
        self._menus_off = [a for a in self.menuBar().actions() if a.isEnabled()]
        for a in self._menus_off:
            a.setEnabled(False)
        self.status.task("export", tr("匯出中"), 0.0)

    def end_export(self):
        """The export is over (done, failed or stopped): everything is as it was."""
        panel = self.export_panel
        if panel is None:
            return
        panel.finish()
        self.export_panel = None
        self._input_lock.remove()
        self._input_lock = None
        for a in self._menus_off:
            a.setEnabled(True)
        self.player.worker.set_exporting(False)
        self.status.task_done("export")

    def export_host(self):
        """What the export's progress covers: the preview, or the whole window when that does not show."""
        pv = self.preview
        return pv if pv.isVisible() and not self.audio_page_open() else self

    def export_despite_missing(self):
        """Before an export: with clips whose files are not there, whether to go on without them."""
        self.recheck_missing()
        n, names = len(relink.broken(self.proj, self.gone)[0]), sorted(self.gone)
        if not n:
            return True
        box = QMessageBox(QMessageBox.Warning, tr("素材找不到"),
                          tr("有 {n} 個片段的素材找不到。照樣匯出的話，片段自己的圖片和影片會是「找不到素材」的圖，聲音會缺少；遮罩、效果、填充或元件用的會讓片段變成空的。").format(n=n)
                          + "\n\n" + "\n".join(names[:SHOWN]) + ("\n…" if len(names) > SHOWN else ""), parent=self)
        find = box.addButton(tr("重新連結素材…"), QMessageBox.AcceptRole)
        anyway = box.addButton(tr("照樣匯出"), QMessageBox.DestructiveRole)
        box.addButton(tr("取消"), QMessageBox.RejectRole)
        box.setDefaultButton(find)
        box.exec()
        if box.clickedButton() is find:
            self.relink_media()
        return box.clickedButton() is anyway

    def export(self):
        if not self.proj or self.export_panel is not None:
            return
        tab = self.current_tab()                         # 匯出 the tab shown: the root, or a compound open in a tab of its own
        if tab.startswith(BLANK_PREFIX):
            return
        kid = tab[len(OPEN_PREFIX):] if tab.startswith(OPEN_PREFIX) else None
        comp = self.proj["compounds"].get(kid) if kid else None
        if comp is not None and comp.get("static"):      # (a picture: the root instead)
            comp = kid = None
        if comp is None:
            while self.path_ids:
                self.leave_compound()
        else:
            self.page_rules.leaving()
            self.path_ids = [tab]
            self._switch_level(self.pos)
        level = comp or self.proj
        width, height = (comp.get("width") or self.proj["width"], comp.get("height") or self.proj["height"]) if comp else \
            (self.proj["width"], self.proj["height"])
        if not self.export_despite_missing():
            return
        out_tracks = [t for t in level["tracks"] if project.present(t)]     # (參考 tracks are not exported)
        total = max(round(project.end_us(out_tracks or level["tracks"]) / US * self.fps), 1)
        default = (os.path.join(self.default_export_dir() or workspace.exports_dir(self.root), workspace.project_name(self.path) + ".mp4")
                   if self.root else os.path.join(os.path.expanduser("~"), "Videos", "KiaseCut.mp4"))
        if comp is not None or len(project.timelines(self.proj)) > 1:      # one file per compound
            default = default[:-4] + f" - {(comp or project.timeline(self.proj)).get('name') or '複合片段'}.mp4"
        try:
            last_spec = json.loads(self.settings().value("export_spec", "") or "{}")
        except (TypeError, ValueError):
            last_spec = {}
        dlg = ExportDialog(self, default, self.fps, total, self.timeline.mark_in, self.timeline.mark_out,
                           width, height, out_fps=self.proj["fps"], spec=last_spec)
        if dlg.exec() != QDialog.Accepted:
            return
        out, t0, t1, fmt, opts = dlg.result_options()
        spec = dlg.spec()
        self.settings().setValue("export_spec", json.dumps(spec))
        fps = fmt["fps"]
        first, last = dlg.frames()                      # frames of the export's own rate
        if not out:
            return
        f = dlg.format()
        sequence = f.kind == "sequence"                  # (a folder of pictures: each of them is a file it writes)
        where, names = ((renderexport.sequence_dir(out), renderexport.sequence_names(out, last - first + 1)) if sequence
                        else (os.path.dirname(out), [os.path.basename(out)]))
        same, writes = os.path.normcase(os.path.abspath(where)), set(map(os.path.normcase, names))
        for p in relink.paths(self.proj):
            folder, name = os.path.split(os.path.abspath(p))
            if os.path.normcase(folder) == same and os.path.normcase(name) in writes:
                QMessageBox.warning(self, tr("匯出"), tr("「{name}」是這個專案用到的檔案，不能匯出成它。").format(name=name))
                return
        text = None
        if sequence:
            there = [n for n in os.listdir(where) if renderexport.is_sequence_name(out, n)] if os.path.isdir(where) else []
            n = sum(os.path.normcase(name) in writes for name in there)
            if n:
                text = tr("資料夾裡已經有 {n} 個同名的檔案，要覆寫嗎？").format(n=n)
                if len(there) > n:                       # (a longer one made before: its end would follow the new one's)
                    text += "\n" + tr("這次的格數比較少，另外 {n} 張舊的圖會留在資料夾裡。").format(n=len(there) - n)
        elif os.path.exists(out):
            text = tr("「{name}」已經存在，要覆蓋嗎？").format(name=os.path.basename(out))
        if text and QMessageBox.question(self, tr("匯出"), text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.player.worker.set_playing(False)
        snapshot = json.loads(json.dumps(self.proj))
        if self.gone:
            snapshot["missing"] = sorted(self.gone)      # (drawn as missing, as in the preview)
        if kid:                                          # a compound of its own: its tracks at its size are the picture
            snapshot["tracks"] = snapshot["compounds"][kid]["tracks"]
            snapshot["buses"] = snapshot["compounds"][kid].get("buses") or []
            snapshot["master"] = snapshot["compounds"][kid].get("master") or {}
            snapshot["width"], snapshot["height"] = width, height
            snapshot["duration_us"] = project.end_us(snapshot["tracks"])
        follows = pathfollow.has_followers(snapshot)
        heard = soundmeter.wanted(snapshot)
        if not heard:
            pathfollow.resolve(snapshot)
        cache = self.cache_dir()
        # whether KiaseCut's renderer makes it; None: its videos say, which are looked at on the export's thread (export_to)
        own = True if follows or not renderexport.uses_mlt(spec) or renderexport.beyond_mlt(snapshot) else None
        desc = [tr(f.label)]
        if f.has_video:
            desc += [f"{fmt['width']}×{fmt['height']}", f"{fps:g} fps"]
        if f.quality:
            desc.append(tr(QUALITY[dlg.quality.currentIndex()][0]))
        # (the last of the dialog: it may be gone before the export ends - closedwindows.py -, so nothing below uses it)
        what = " · ".join(desc)
        by = lambda own: f'{what} · {tr("KiaseCut 渲染器") if own else "MLT"}'
        cancel = threading.Event()
        running = {"engine": None, "why": None}   # the MLT engine process now exporting, killed on 取消;
                                                  # why it was stopped for the user (memory), None: by them
        def stop(reason=None):
            if reason and not cancel.is_set():
                running["why"] = reason
            cancel.set()
            eng = running["engine"]
            if eng is not None:
                eng.proc.kill()                   # MLT has no way to stop between frames: end its process

        count = last - first + 1
        prog = ExportProgress(self.export_host(), out, by(own) if own else what, count if f.has_video else 0, stop)

        def show_progress(p):
            prog.set_progress(p)
            if self.export_panel is prog:
                self.status.task("export", tr("匯出中"), prog.p)

        def send_picture(_frame, img):
            self.taskCall.emit(prog.set_picture, img)

        pictured = [0.0]                          # when the last picture was sent

        def on_picture(i, img):                   # (an export drawn here: on its thread)
            now = time.monotonic()
            if self.preview_lock.on or (now - pictured[0] < EXPORT_PICTURE_S and i + 1 < count):
                return
            pictured[0] = now
            send_picture(i, img.scaledToWidth(min(renderexport.PICTURE_W, img.width()), Qt.SmoothTransformation))

        def stage(text):
            self.taskCall.emit(prog.set_stage, text)

        def check():
            if cancelled():
                raise RuntimeError(tr("已取消"))

        def cancelled():
            """Asked between frames: also stops at once when the system's memory runs low (the
            window looks too, but only every 250 ms, and an MLT export is stopped from there)."""
            low = None if cancel.is_set() else prog.guard.low()
            if low:
                stop(prog.low_memory_reason(*low))
                self.taskCall.emit(prog.cancel, running["why"])        # (the window shows it)
            return cancel.is_set()

        def written(r):
            """r, when the export left its file (or its folder of pictures) - an encoder that could not open the file says
            nothing, and 匯出完成 was shown with no file made."""
            made = r.get("done", target[0])
            if not (os.path.isdir(made) or (os.path.isfile(made) and os.path.getsize(made) > 0)):
                raise RuntimeError(tr("沒有寫出檔案：{out}").format(out=out))
            return placed(r)

        def placed(r):
            """r, the whole file (a sequence: every picture) moved from where it was written to out (and its stem files to
            out's stems folder)."""
            if sequence:
                os.makedirs(where, exist_ok=True)
                for name in os.listdir(r["done"]):
                    os.replace(os.path.join(r["done"], name), os.path.join(where, name))
            else:
                os.replace(target[0], out)
            stems = renderexport.stems_dir(target[0])
            if os.path.isdir(stems):
                os.makedirs(renderexport.stems_dir(out), exist_ok=True)
                for name in os.listdir(stems):
                    os.replace(os.path.join(stems, name), os.path.join(renderexport.stems_dir(out), name))
                r = dict(r, stems=[os.path.join(renderexport.stems_dir(out), os.path.basename(s)) for s in r.get("stems") or []])
            return dict(r, done=where if sequence else out)

        target = [out]                                    # where the export is written

        def work(progress):
            os.makedirs(cache, exist_ok=True)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            new = not os.path.exists(where if sequence else out)
            if sequence:                                  # the file can be written (not open in a player, not a folder, a name the
                os.makedirs(where, exist_ok=True)         # system takes): said now, not after the whole film was drawn
            else:
                open(out, "ab").close()
            if new:
                (os.rmdir if sequence else os.remove)(where if sequence else out)
            # written beside out, under its name in a folder of its own, and put in out's place when whole: a file that was
            # there is not lost to an export that stops, fails or is ended half way (as cli.py does)
            folder = tempfile.mkdtemp(prefix=".kiasecut-render-", dir=os.path.dirname(out))
            target[0] = os.path.join(folder, os.path.basename(out))
            try:
                return export_to(progress)
            finally:
                renderexport.remove_stage(folder)

        def export_to(progress):
            asks, ours = UnreadFiles(self, fps, first, last, cancelled, stop), own

            def attempt(files):
                nonlocal ours
                if ours is None:
                    ours = renderexport.searched(files, asks.tick(stage))
                    self.taskCall.emit(prog.set_what, by(ours))
                # filters, blend modes, the other formats, transparency, .ts and .mpg videos: our own renderer
                return own_export(progress, files, asks) if ours else mlt_export(progress, files)

            # (the files the user does without are left out of snapshot, which the stem files are made from too)
            r = written(asks.run(snapshot, attempt, lambda view, found: (unread.do_without if ours else unread.leave_out)(view, found),
                                 (*renderexport.has(snapshot, spec), (fmt["width"], fmt["height"]) if f.has_video else None)))
            if spec.get("stems") and not ours:
                stage(tr("分軌音檔"))
                errors = list(r.get("errors") or [])
                r = dict(r, stems=renderexport.stems(snapshot, out, fps, first, last, spec["stems"], cache,
                                                     cancelled, errors), errors=errors)
            return r

        def measure():
            if heard:
                stage(tr("分析聲音"))
                soundmeter.require(snapshot, cache, cancelled)
                pathfollow.resolve(snapshot)

        def own_export(progress, files, asks):
            asks.look(files, stage)
            measure()                                     # (after it: a sound that cannot be read is asked about, not a failure)
            return renderexport.export(snapshot, target[0], (fmt["width"], fmt["height"]), fps, first, last, opts,
                                       progress, cache, cancelled, spec, stage, on_picture)

        def mlt_export(progress, files):
            measure()
            stage(tr("建立 MLT 文件"))
            smaller = {}
            xml = build.build(snapshot, cache, os.path.join(cache, "export.mlt"),   # originals, no proxies
                              size=(fmt["width"], fmt["height"]), fps=fps, files=files, smaller=smaller)
            enc = gpu.mlt_video_opts(opts, (fmt["width"], fmt["height"]))
            reached = [0.0]

            def encoded(p):
                reached[0] = p
                progress(p)

            # MLT hands no pictures over: the frame it has reached is drawn again beside it
            side = renderexport.SidePicture(snapshot, (fmt["width"], fmt["height"]), fps,
                                            lambda: first + min(count - 1, int(reached[0] * count)),
                                            lambda: not self.preview_lock.on, send_picture, cache)
            try:
                return dict(mlt_encode(xml, enc, encoded), smaller=smaller)
            finally:
                side.stop()

        def mlt_encode(xml, enc, progress):
            def encode(on_card):
                stage(tr("編碼（NVENC / GPU）") if on_card else tr("編碼（x264 / CPU）"))
                eng = EngineClient(16, 16)        # its own process; the preview stays usable
                running["engine"] = eng
                try:
                    check()                       # (取消 while the engine was starting)
                    return eng.export(xml, target[0], progress, threads=os.cpu_count() or 4,
                                      **{"in": first, "out": last}, **dict(opts, **(enc if on_card else {})))
                finally:
                    running["engine"] = None
                    eng.close()

            # (x264 reads no more files than NVENC; a killed engine is a 取消, not a reason to try x264: check)
            r, on_card = gpu.card_first(enc, encode, lambda exc: not isinstance(exc, unread.Unread), check,
                                        lambda: os.path.exists(target[0]) and os.path.getsize(target[0]) > 1024)
            return dict(r, encoder="NVENC (GPU)" if on_card else "x264 (CPU)")

        def failed(m):
            self.end_export()
            if not cancel.is_set():
                QMessageBox.critical(self, tr("匯出失敗"), m)
                return
            if running["why"]:
                peak = tr("，KiaseCut 記憶體最高 {v}").format(v=sysmem.gb(prog.peak)) if prog.peak else ""
                QMessageBox.warning(self, tr("已自動取消匯出"),
                                    tr("{why}\n\n已完成 {v} 幀{peak}。").format(why=running['why'], v=prog.count_text(), peak=peak))
            else:
                self.statusBar().showMessage(tr("已取消匯出（{v} 幀）").format(v=prog.count_text()), 6000)

        def done(r):
            self.end_export()
            extra = ("\n\n" + "\n".join(r["errors"])) if r.get("errors") else ""
            if r.get("smaller"):
                extra += "\n\n" + tr("這些圖片太大，縮小後才匯出：") + "".join(
                    f"\n{path}\n    {w}×{h} → {to_w}×{to_h}" for path, ((w, h), (to_w, to_h)) in r["smaller"].items())
            enc = tr("，{encoder}").format(encoder=r['encoder']) if r.get("encoder") else ""
            what = (tr("{width}×{height}，{fps:g} fps{enc}").format(width=fmt['width'], height=fmt['height'], fps=fps, enc=enc) if f.has_video
                    else enc.lstrip(tr("，", "list")))
            stems = (tr("\n分軌音檔 {n} 個：{v}").format(n=len(r['stems']), v=renderexport.stems_dir(out)) if r.get("stems")
                     else tr("\n沒有可分軌的聲音") if spec.get("stems") else "")
            made = r.get("done", out)
            size = (sum(e.stat().st_size for e in os.scandir(made) if e.is_file()) if os.path.isdir(made)
                    else os.path.getsize(made) if os.path.isfile(made) else None)
            n = last - first + 1
            facts = [tr("耗時 {elapsed:.0f} 秒").format(elapsed=r['elapsed'])]
            if f.has_video and r["elapsed"] > 0:
                facts.append(tr("平均 {v:.1f} 幀/秒（{n:,} 幀）").format(v=n / r['elapsed'], n=n))
            if size is not None:
                facts.append(tr("檔案 {v}").format(v=sysmem.gb(size)))
            if prog.peak:
                facts.append(tr("記憶體最高 {v}").format(v=sysmem.gb(prog.peak)))
            QMessageBox.information(self, tr("匯出完成"), f"{made}\n{what}{stems}\n" + tr("，", "list").join(facts) + extra)

        self.begin_export(prog)
        self.run_task(tr("匯出"), work, done, failed, show_progress)

    def export_compound_stills(self, picks):
        """匯出圖片 in the compound list. picks: [(compound id, the clip showing it, or None: the compound itself)]."""
        comps = self.proj.get("compounds", {}) if self.proj else {}
        self.export_stills([((c or {}).get("name") or comps[k].get("name"), comps[k], c) for k, c in picks if k in comps])

    def export_stills(self, items):
        """批量匯出靜態片段: a picture file for each of items [(name, static compound, the clip showing it or None)],
        named after it, in a folder picked in the dialog."""
        if not self.proj or not items:
            return
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.join(os.path.expanduser("~"), "Pictures")
        try:
            last = json.loads(self.settings().value("still_spec", "") or "{}")
        except (TypeError, ValueError):
            last = {}
        names = renderexport.still_names([name for name, _comp, _clip in items])
        sizes = {(comp["width"], comp["height"]) for _name, comp, _clip in items}
        dlg = StillDialog(self, folder, *(next(iter(sizes)) if len(sizes) == 1 else (0, 0)), last, batch=names)
        got = closedwindows.answer(dlg, lambda d: (d.title, *d.options()))
        if got is None:
            return
        title, out, _size, alpha, bg, quality, st = got
        if not out:
            return
        outs = [os.path.join(out, name + st["format"]) for name in names]
        there = sum(map(os.path.exists, outs))
        if there and QMessageBox.question(self, title, tr("資料夾裡已經有 {n} 個同名的檔案，要覆寫嗎？").format(n=there),
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.settings().setValue("still_spec", json.dumps(st))
        k = st["scale"]
        jobs = [(name, path, (max(1, round(comp["width"] * k)), max(1, round(comp["height"] * k))),
                 renderexport.static_view(self.proj, comp, clip))
                for name, path, (_n, comp, clip) in zip(names, outs, items)]
        cache = self.cache_dir()
        pictures = []                                     # (SVG: [(the still's name, the layer's, why)] of what is a picture in it)

        def work(progress):
            told = UnreadStills(self).before([(name if len(jobs) > 1 else "", view, t, size) for name, _path, size, (view, t) in jobs])
            if told is None:
                return None
            os.makedirs(out, exist_ok=True)
            made, problems = 0, []
            for i, (name, path, size, (view, t)) in enumerate(jobs):
                progress(i + 1)
                try:                                      # (one that fails does not stop the rest)
                    soundmeter.require(view, cache)
                    if st["format"] == renderexport.SVG:
                        errors, notes = renderexport.svg_still(view, t, path, k, st["outlines"], None if alpha else bg, cache, strict=True)
                        pictures.extend((name, *n) for n in notes)
                    else:
                        errors = renderexport.still(view, t, size, path, alpha, bg, quality, cache, strict=True)
                    made += 1
                    if errors:
                        problems.append(tr("{name}：{n} 個片段畫不出來").format(name=name, n=len(errors)))
                except Exception as exc:
                    problems.append(f"{name}：{exc}")
            return made, problems[:20] + told

        def show_progress(i):
            self.statusBar().showMessage(tr("匯出靜態片段圖片 {i} / {n}…").format(i=int(i), n=len(jobs)))

        def done(result):
            if result is None:
                self.statusBar().showMessage(tr("已取消"), 6000)
                return
            made, problems = result
            said = tr("已匯出 {n} 張圖片：{out}").format(n=made, out=out)
            self.statusBar().showMessage(said, 6000)
            if problems:
                QMessageBox.warning(self, title, said + "\n\n" + "\n".join(problems))
            self.tell_pictures(title, said, pictures if len(jobs) > 1 else [p[1:] for p in pictures])

        self.run_task(tr("匯出圖片"), work, done, lambda m: QMessageBox.warning(self, title, m), show_progress)

    def tell_pictures(self, title, said, pictures):
        """After an SVG export (said: what was written): the layers that are pictures in it - [(names..., why)], the layer's own
        name last but one - when there are any."""
        if not pictures:
            return
        lines = [tr("：").join(names) + tr("（{why}）").format(why=why) for *names, why in pictures]
        more = "\n…" if len(lines) > 20 else ""
        QMessageBox.information(self, title, said + "\n\n" + tr("這些圖層 SVG 畫不出來，變成圖片嵌在裡面：") + "\n"
                                + "\n".join("・" + x for x in lines[:20]) + more)

    def export_node_graph(self):
        """匯出節點圖: the graph open in the node editor as an SVG or PNG file (node_export.py), drawn in tiles."""
        from . import node_export
        from .node_export_dialog import NodeExportDialog
        ed = self.nodes
        if not ed.eid or not ed.view.items_by_id:
            self.statusBar().showMessage(tr("節點編輯器沒有打開的節點圖"), 4000)
            return
        name = (ed.tab_names.get(ed.tab_key) if ed.tab_key is not None else "") or tr("節點圖")
        name = re.sub(r'[\\/:*?"<>|\n]+', "_", name).strip() or "nodes"
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.join(os.path.expanduser("~"), "Pictures")
        try:
            last = json.loads(self.settings().value("node_export_spec", "") or "{}")
        except (TypeError, ValueError):
            last = {}
        dlg = NodeExportDialog(self, ed, os.path.join(folder, name), last)
        got = closedwindows.answer(dlg, lambda d: (d.title, d.options(), d.remembered()))
        if got is None:
            return
        title, opts, spec = got
        out = opts.pop("path")
        if not out:
            return
        if os.path.exists(out) and QMessageBox.question(self, title, tr("「{name}」已經存在，要覆蓋嗎？").format(name=os.path.basename(out)),
                                                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.settings().setValue("node_export_spec", json.dumps(spec))
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            done = node_export.export(ed, out, opts, title=name)
        except Exception as exc:                          # (a full disk, a folder it may not write in...)
            self.statusBar().showMessage(tr("匯出節點圖失敗：{exc}").format(exc=exc), 8000)
            return
        finally:
            QApplication.restoreOverrideCursor()
        if done is None:
            self.statusBar().showMessage(tr("節點編輯器沒有打開的節點圖"), 4000)
            return
        self.statusBar().showMessage(tr("已匯出節點圖：{out}").format(out=out), 8000)

    def export_still(self):
        """截取並匯出當下幀: the frame at the playhead (of the open level) as a picture file."""
        if not self.proj:
            return
        view = json.loads(json.dumps(self.view()))
        view["fps"] = self.proj["fps"]
        name = workspace.project_name(self.path) if self.path else "KiaseCut"
        stamp = clock_code(self.playhead_us(), self.fps).replace(":", "-")
        folder = (self.default_export_dir() or workspace.exports_dir(self.root)) if self.root else os.path.join(os.path.expanduser("~"), "Pictures")
        try:
            last = json.loads(self.settings().value("still_spec", "") or "{}")
        except (TypeError, ValueError):
            last = {}
        dlg = StillDialog(self, os.path.join(folder, f"{name} {stamp}.png"), view["width"], view["height"], last)
        got = closedwindows.answer(dlg, lambda d: (d.title, *d.options()))
        if got is None:
            return
        title, out, size, alpha, bg, quality, st = got
        if not out:
            return
        self.settings().setValue("still_spec", json.dumps(st))
        t = self.playhead_us()
        cache = self.cache_dir()

        def work(_progress):
            told = UnreadStills(self).before([("", view, t, size)])
            if told is None:
                return None
            os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
            soundmeter.require(view, cache)
            pathfollow.resolve(view)
            if st["format"] == renderexport.SVG:
                return *renderexport.svg_still(view, t, out, st["scale"], st["outlines"], None if alpha else bg, cache, strict=True), told
            return renderexport.still(view, t, size, out, alpha, bg, quality, cache, strict=True), [], told

        def done(result):
            if result is None:
                self.statusBar().showMessage(tr("已取消"), 6000)
                return
            errors, pictures, told = result
            said = tr("已匯出目前畫面：{out}").format(out=out) + (tr("（{n} 個片段畫不出來）").format(n=len(errors)) if errors else "")
            self.statusBar().showMessage(said, 6000)
            if told:
                QMessageBox.information(self, title, said + "\n\n" + "\n".join(told))
            self.tell_pictures(title, said, pictures)

        self.run_task(tr("匯出目前畫面"), work, done, lambda m: QMessageBox.warning(self, tr("匯出目前畫面"), m))
