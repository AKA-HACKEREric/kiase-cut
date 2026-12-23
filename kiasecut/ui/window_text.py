"""The main window's part for text: fonts read, mapped and replaced, text styles, subtitles. One of MainWindow's bases
(main_window.py); it has no state of its own."""
import json
import os

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import edit, fonts, library, mesh, textlayout, userlib, vector
from ..i18n import tr
from . import autosub_dialog
from .font_dialog import FontMapDialog


class TextWindow:
    def on_text_anim(self, ids, action, arg):
        """文字動畫器: 新增 or 刪除 (arg: its number)."""
        if action == "add":
            self.apply_each("新增動畫器", edit.add_animator, ids)
        else:
            self.apply_each("刪除動畫器", edit.remove_animator, ids, arg)

    def on_text_var(self, ids, action, arg):
        """文字變數: 新增 (arg: its kind), 刪除 (its name) or a change (name, {new_name, kind, decimals, fmt, source})."""
        if action == "add":
            self.apply_each("新增變數", edit.add_text_var, ids, arg)
        elif action == "remove":
            self.apply_each("刪除變數", edit.remove_text_var, ids, arg)
        else:
            name, fields = arg
            self.apply_each("變數", lambda lvl, cid: edit.set_text_var(lvl, cid, name, **fields), ids)

    def do_text(self):
        if self.proj:
            self.apply("新增文字", edit.add_text, self.edge_us(), select=lambda c: c["id"])

    def do_auto_subtitles(self):
        """自動字幕…: the selected sound clip's speech written as text clips (autosub.py), on a track of the user's choice."""
        clips = [c for c in self.timeline.selected_clips_primary_first() if edit.has_sound(c) and c.get("media")]
        if not self.proj or not clips:
            self.statusBar().showMessage(tr("先在時間軸上選取有聲音的片段"), 3000)
            return
        self.watch_downloads()
        dlg = autosub_dialog.AutoSubDialog(clips, self.container()["tracks"], self)
        proj, level = self.proj, list(self.path_ids)

        def made(items, tid):
            if self.proj is not proj or list(self.path_ids) != level:     # (在背景下載: the words came after leaving that timeline)
                self.statusBar().showMessage(tr("自動字幕做好了，但已經不在原本的時間線上，沒有放進去"), 10000)
                return
            self.subtitles_made(self.apply("自動字幕", edit.add_subtitles, items, tid))
        dlg.resultReady.connect(made)
        dlg.note.connect(lambda text: self.statusBar().showMessage(text, 8000))
        dlg.exec()

    def subtitles_made(self, clips):
        """自動字幕 is done: the 字幕列表 shows its track."""
        if clips:
            self.panels.show("subtitle_list")
            self.subtitle_list.show_level(self.container()["tracks"], {clips[0]["id"]})

    def pick_subtitle_clip(self, cid):
        """A line clicked in the 字幕列表: its clip is the timeline's selection."""
        self.timeline.selected_id = cid
        self.timeline.selected_ids = {cid}
        self.timeline.update()
        self.refresh_inspector()

    def on_text_edited(self, ids, fields):
        times = self.clip_times(ids) if "content" in fields else {}

        def each(lvl, cid):
            old = dict(edit.find(lvl, cid)[1]["text"])
            edit.set_text(lvl, cid, **fields)
            if "content" in fields:                       # (the words grow away from the side 對齊 holds)
                edit.keep_aligned_edge(lvl, cid, old, times[cid])

        self.apply_each("修改文字", each, ids, merge=("text", tuple(ids), tuple(sorted(fields))))

    def refresh_subtitle_list(self):
        if self.subtitle_list.isVisible():
            self.subtitle_list.show_level(self.container()["tracks"] if self.proj else [], self.timeline.selected_ids)

    # -- text: styles and fonts -------------------------------------------------------------------
    def font_cache_file(self):
        return os.path.join(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation) or
                            os.path.expanduser("~"), fonts.CACHE_FILE)

    def start_font_scan(self):
        """The list saved last time at once; then, in the background, read again when the font
        files are no longer the ones it was made from (a font installed, removed or replaced)."""
        cached = fonts.load_cache(self.font_cache_file())
        if cached:
            self.font_files = cached[1]
            self.set_fonts(cached[0])
        self._read_fonts(cached[1] if cached else None)

    def rescan_fonts(self):
        """重新掃描字體: read them all again, whether or not a change shows."""
        if self.font_reading:
            return
        self.statusBar().showMessage(tr("正在重新掃描字體…"), 3000)
        self._read_fonts(None, tell=True)

    def _read_fonts(self, known, tell=False):
        cache = self.font_cache_file()
        self.font_reading = True

        def done(got):
            self.font_reading = False
            if got is None:                          # (the files are the ones the list was made from)
                return
            found, files = got
            changed = self.font_files is not None and (tell or files != self.font_files)
            self.font_files = files
            self.set_fonts(found)
            if changed:
                self.redraw_fonts()
            if tell:
                self.statusBar().showMessage(tr("找到 {n} 個字體").format(n=len(found)), 4000)

        def failed(message):
            self.font_reading = False
            self.statusBar().showMessage(tr("讀取字體失敗：{message}").format(message=message), 5000)

        self.run_task(lambda _p: fonts.refresh(cache, known, cancelled=lambda: self.closing), done, failed)

    def redraw_fonts(self):
        """The installed fonts changed while texts may already be drawn: with a stand-in for one
        that is here now, or from a file since replaced."""
        fonts.changed()
        textlayout.forget()
        vector.forget_fonts()
        mesh.forget_fonts()
        if self.proj is not None:
            self.player.worker.clear_cache()         # (the RAM preview's frames do not say which fonts drew them)
            self.rebuild()
            self.refresh_inspector()
            self.timeline.update()

    def set_fonts(self, found):
        self.fonts = found
        if getattr(self, "nodes", None) is not None:
            self.nodes.fonts = found                # (a text node's font list)
        self.inspector.set_fonts(found)
        if getattr(self, "rack_panel", None) is not None:
            self.rack_panel.set_fonts(found)
        if getattr(self, "effects", None) is not None:
            self.effects.set_fonts(found)
        self.refresh_inspector()
        if self.font_check is not None:             # a project opened before the list was read
            self.check_fonts(self.font_check)

    # 字體對應: a font the project names that this operating system does not have gets a stand-in,
    # kept per system in project["font_map"] (fonts.py)
    def font_map_here(self):
        """This system's part of the project's font map."""
        m = (self.proj or {}).get("font_map") or {}
        return dict(m.get(fonts.os_key()) or {}) if isinstance(m, dict) else {}

    def remembered_fonts(self):
        """Stand-ins chosen on this computer before (any project), offered first."""
        try:
            v = json.loads(str(self.settings().value("font_map_" + fonts.os_key(), "{}")))
        except ValueError:
            v = {}
        return v if isinstance(v, dict) else {}

    def check_fonts(self, auto=True):
        """Open 字體對應: auto (a project was opened) only when fonts are missing here, without
        waiting for an answer; from the menu also with the stand-ins already chosen. Waits for
        the list of installed fonts when it is still being read."""
        self.font_check = None
        if auto and self.font_dlg is not None:         # (one left open for another project)
            self.font_dlg.close()
        if not self.proj:
            return
        if not self.fonts:
            self.font_check = auto
            if not auto:
                self.statusBar().showMessage(tr("還在讀取這台電腦的字體清單，讀完就會打開字體對應"), 4000)
            return
        mapping = self.font_map_here()
        gone = fonts.missing(self.proj, mapping)
        known = self.remembered_fonts()
        rows = [(p, fonts.guess(p, self.fonts, known), "gone") for p in gone]
        if not auto:                                   # every font the project uses
            used = fonts.used(self.proj)
            rows += [(p, mapping[p], "mapped") for p in sorted(mapping) if p in used and p not in gone]
            rows += [(p, None, "here") for p in sorted(used) if p not in gone and p not in mapping
                     and os.path.exists(p)]
            if not rows:
                self.statusBar().showMessage(tr("專案裡還沒有文字"), 4000)
                return
        if not rows:
            return
        if self.font_dlg is not None:
            self.font_dlg.close()
        dlg = FontMapDialog(self, rows, self.fonts, fonts.usage(self.proj))
        dlg.applied.connect(self.apply_font_map)
        dlg.replaced.connect(self.replace_fonts)
        dlg.destroyed.connect(lambda *_: setattr(self, "font_dlg", None) if self.font_dlg is dlg else None)
        self.font_dlg = dlg
        dlg.show()

    def apply_font_map(self, choices):
        """字體對應 answered: {font file: stand-in, or None to forget its stand-in} for this
        system; the texts are drawn again with them. Not an edit (undo leaves it alone)."""
        if not self.proj:
            return
        mapping = self.font_map_here()
        for p, repl in choices.items():
            if repl:
                mapping[p] = repl
            else:
                mapping.pop(p, None)
        whole = self.proj.setdefault("font_map", {})
        if mapping:
            whole[fonts.os_key()] = mapping
        else:
            whole.pop(fonts.os_key(), None)
        if not whole:
            self.proj.pop("font_map", None)
        known = self.remembered_fonts()
        known.update({p: r for p, r in choices.items() if r})
        self.settings().setValue("font_map_" + fonts.os_key(), json.dumps(known, ensure_ascii=False))
        fonts.use_map(mapping)
        self.dirty = True
        self._update_title()
        self.player.worker.clear_cache()             # (the RAM preview's frames do not say which fonts drew them)
        self.rebuild()
        self.refresh_inspector()
        self.timeline.update()
        n = sum(1 for r in choices.values() if r)
        self.statusBar().showMessage(tr("已設定 {n} 個字體對應（只用在這個系統）").format(n=n), 4000)

    def replace_fonts(self, swaps):
        """字體對應's 換成: {font file: new font file} in every text of the project (an edit)."""
        n = self.apply_root("更換字體", edit.replace_fonts, swaps)
        if n:
            self.statusBar().showMessage(tr("已更換 {n} 個字體（{n2} 個文字）").format(n=len(swaps), n2=n), 4000)

    def apply_text_style(self, path, new_if_none=True, force_new=False):
        try:
            style = userlib.load_style(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("文字樣式"), tr("讀不到樣式：{exc}").format(exc=exc))
            return
        ids = [] if force_new else [c["id"] for c in self.timeline.selected_clips_primary_first() if c["type"] == "text"]
        if ids:
            self.apply("套用文字樣式", lambda lvl: [edit.apply_text_style(lvl, cid, style) for cid in ids])
        elif new_if_none or force_new:
            def make(level):
                c = edit.add_text(level, self.edge_us())
                return edit.apply_text_style(level, c["id"], style)
            self.apply("用樣式新增文字", make, select=lambda c: c["id"])
        else:
            self.statusBar().showMessage(tr("先在時間軸選一個文字片段"), 4000)

    def save_text_style(self, folder):
        clips = [c for c in self.timeline.selected_clips_primary_first() if c["type"] == "text"]
        if not clips:
            self.statusBar().showMessage(tr("先在時間軸選一個文字片段，再把它的樣式存進 Library"), 5000)
            return
        name, ok = QInputDialog.getText(self, tr("存成文字樣式"), tr("樣式名稱"), text=tr("我的樣式"))
        if not ok or not name.strip():
            return
        base = library.folder_dir(self.ulib.proj("textstyles"), self.ulib.mirror("textstyles"), folder)
        userlib.save_style(base, name.strip(), clips[0])
        self.ul_epoch += 1
        self.request_ul_sync(0)
        self.show_library_category("textstyles")
        self.statusBar().showMessage(tr("已存到 Library > 文字樣式：{v}").format(v=name.strip()), 4000)
