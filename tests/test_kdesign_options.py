"""KiaseDesign's own 偏好設定 (options.py): its four pages come first in the settings dialog (KiaseCut's dialog keeps none of
them); 確定 / 套用 keeps what they hold in KiaseDesign's settings and puts it to use on every tab's canvas: the arrow keys'
step, 吸附到物件 / 像素 / 參考線 / 格線, the snap distance, the snap lines shown or not, the grid; a new document takes its
artboard size and fill from 新文件."""
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasedesign import document, options, prefs, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        st = prefs.own()
        for k in options.DEFAULTS:
            st.remove(options.PREFIX + k)
        self.addCleanup(lambda: [prefs.own().remove(options.PREFIX + k) for k in options.DEFAULTS])
        self.w = w = DesignWindow(*document.demo())
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()


class OptionTests(Base):
    def test_defaults_are_used_on_the_canvas(self):
        pv = self.w.preview
        self.assertEqual(pv.nudge_steps, (1.0, 10.0))
        self.assertTrue(pv.snap_objects and pv.whole_px and pv.show_snap_lines)
        self.assertEqual(pv.grid_size, options.DEFAULTS["grid_size"])

    def test_the_dialog_shows_kiasedesigns_pages_first_and_applies_them(self):
        dlg = prefs.dialog(self.w)
        self.addCleanup(dlg.deleteLater)
        shown = [dlg.keys[i] for i in range(dlg.categories.count()) if not dlg.categories.item(i).isHidden()]
        self.assertEqual(shown, [k for k, _ in options.PAGES] + ["shortcuts", "mouse"])    # (KiaseCut's timeline habits: not shown)
        self.assertEqual(dlg.categories.currentRow(), dlg.keys.index("design_snap"))
        dlg._build_all()
        f = dlg.design_fields
        f["nudge"].setValue(2)
        f["nudge_big"].setValue(25)
        f["snap_objects"].setChecked(False)
        f["smart_guides"].setChecked(False)
        f["grid_size"].setValue(16)
        f["new_width"].setValue(400)
        f["new_height"].setValue(300)
        f["new_fill"].set("")
        self.assertTrue(dlg.changed())
        dlg.applied.connect(lambda v: prefs.applied(self.w, dlg, v))
        dlg.apply()
        pv = self.w.preview
        self.assertEqual(pv.nudge_steps, (2.0, 25.0))
        self.assertFalse(pv.snap_objects)
        self.assertFalse(pv.show_snap_lines)
        self.assertEqual(pv.grid_size, 16)
        self.assertEqual(options.get("nudge_big"), 25.0)
        doc = self.w.new_document()                                          # (no artboard: 新增畫板 makes one of the size set)
        self.assertEqual(doc.session.boards(), [])
        kid = self.w.new_artboard(self.w.design.new_size)
        lvl = doc.session.root["compounds"][kid]
        self.assertEqual((lvl["width"], lvl["height"]), (400, 300))
        self.assertFalse(lvl.get("design_fill_on", True))
        self.assertEqual(self.w.preview.nudge_steps, (2.0, 25.0))            # (a new tab's canvas too)

    def test_snap_to_objects_off_settles_only_on_lines(self):
        pv = self.w.preview
        other = [(100.0, 200.0, 100.0, 200.0)]
        dx, _dy, _g = pv._snap((0.0, 50.0, 0.0, 50.0), 52.0, 0.0, other, 7.0)
        self.assertEqual(dx, 50.0)                                            # (its right edge onto the other's left)
        pv.snap_objects = False
        dx, _dy, _g = pv._snap((0.0, 50.0, 0.0, 50.0), 52.0, 0.0, other, 7.0)
        self.assertEqual(dx, 52.0)

    def test_the_habits_page_holds_only_what_counts_here_and_is_shared_with_kiasecut(self):
        from kiasecut.ui import habits
        was = dict(habits.state)
        self.addCleanup(lambda: habits.state.update(was))
        dlg = prefs.dialog(self.w)
        self.addCleanup(dlg.deleteLater)
        dlg._build_all()
        self.assertEqual(set(dlg.design_habits), set(options.HABITS))
        dlg.design_habits["drag_px"].setValue(9)
        dlg.design_habits["undo_limit"].setValue(33)
        dlg.applied.connect(lambda v: prefs.applied(self.w, dlg, v))
        with unittest.mock.patch.object(habits, "save"):                      # (KiaseCut's settings stay as they are)
            dlg.apply()
        self.assertEqual((habits.state["drag_px"], habits.state["undo_limit"]), (9, 33))
        self.assertEqual(self.w.session.history.limit, 33)
        self.assertEqual(habits.state["delete"], was["delete"])               # (the timeline's: untouched)

    def test_the_mouse_page_shows_the_set_in_use_here_and_only_this_programs_areas(self):
        from PySide6.QtCore import QSettings

        from kiasecut import mousemap
        st = QSettings(*prefs.SETTINGS)
        was = st.value(mousemap.SETTING)
        st.remove(mousemap.SETTING)
        self.addCleanup(lambda: st.setValue(mousemap.SETTING, was) if was is not None else st.remove(mousemap.SETTING))
        dlg = prefs.dialog(self.w)
        self.addCleanup(dlg.deleteLater)
        dlg._build(dlg.keys.index("mouse"))
        ed = dlg.mouse_editor
        self.assertEqual(ed.active, mousemap.preset_key("lunacy"))            # (not KiaseCut 預設: Lunacy's is what is in use)
        ed.fill_all()
        rows = ed.rows()
        self.assertTrue(ed.shown)
        self.assertTrue(all(rows[i].area in prefs.MOUSE_AREAS for i in ed.shown))
        self.assertTrue(any(b.area == "timeline" for b in rows))              # (the set keeps them: KiaseCut's)
        self.assertEqual([ed.test_area.itemData(i) for i in range(ed.test_area.count())], list(prefs.MOUSE_AREAS))
        ed.commit()
        self.assertIsNone(QSettings(*prefs.SETTINGS).value(mousemap.SETTING))  # (nothing chosen: KiaseCut keeps its own default)
        ed.use(mousemap.preset_key("blender"))
        ed.commit()
        self.assertEqual(QSettings(*prefs.SETTINGS).value(mousemap.SETTING), mousemap.preset_key("blender"))

    def test_a_colour_can_be_emptied_again_and_a_page_goes_back_to_its_defaults(self):
        options.put("workspace_color", "#112233")
        options.put("grid_size", 32)
        dlg = prefs.dialog(self.w)
        self.addCleanup(dlg.deleteLater)
        dlg._build_all()
        f = dlg.design_fields
        self.assertFalse(f["workspace_color"].clear.isHidden())
        self.assertTrue(f["grid_color"].clear.isHidden())                     # (a colour that cannot be empty: nothing to clear)
        f["workspace_color"].clear.click()
        self.assertEqual(f["workspace_color"].colour, "")
        self.assertTrue(f["workspace_color"].clear.isHidden())
        f["snap_color"].set("#00ff00")
        f["nudge"].setValue(3)
        dlg.design_resets["design_grid"].click()                              # (this page's only)
        self.assertEqual((f["grid_size"].value(), f["snap_color"].colour), (10, options.DEFAULTS["snap_color"]))
        self.assertEqual(f["nudge"].value(), 3)
        self.assertTrue(dlg.changed())
        dlg.applied.connect(lambda v: prefs.applied(self.w, dlg, v))
        dlg.apply()
        self.assertEqual((options.get("grid_size"), options.get("workspace_color")), (10, ""))
        self.assertFalse(self.w.workspace_custom())                           # (跟著主題 again)

    def test_a_changed_language_or_scale_offers_to_start_again(self):
        from PySide6.QtWidgets import QDialog, QMessageBox

        from kiasecut import winjob
        from kiasecut.ui.settings_dialog import SettingsDialog

        def change(key, value):
            def run(dlg):
                dlg._build_all()
                options.show(dlg.design_fields[key], value)
                prefs.applied(self.w, dlg, dlg.values())
                return QDialog.Accepted
            return run
        with unittest.mock.patch.object(SettingsDialog, "exec", change("grid_size", 20)), \
                unittest.mock.patch.object(QMessageBox, "question") as asked:
            prefs.run_dialog(self.w)
        asked.assert_not_called()                                             # (nothing that needs a new start)
        with unittest.mock.patch.object(SettingsDialog, "exec", change("ui_scale", 150)), \
                unittest.mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No) as asked, \
                unittest.mock.patch.object(winjob, "start_detached") as started:
            prefs.run_dialog(self.w)
        asked.assert_called_once()
        started.assert_not_called()
        self.assertTrue(self.w.isVisible())
        with unittest.mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                unittest.mock.patch.object(winjob, "start_detached") as started:
            self.assertTrue(self.w.offer_restart())
        self.assertEqual(started.call_args[0][1][:2], ["-m", "kiasedesign"])
        self.assertFalse(self.w.isVisible())

    def test_autosave_is_set_here_and_follows_kiasecut_until_then(self):
        import tempfile

        from PySide6.QtCore import QSettings
        st = QSettings(*prefs.SETTINGS)
        was = st.value("autosave_min")
        st.setValue("autosave_min", 7)
        self.addCleanup(lambda: st.setValue("autosave_min", was) if was is not None else st.remove("autosave_min"))
        self.assertEqual(options.get("autosave_min"), 7)                      # (never set here: KiaseCut's)
        self.w.start_autosave(tempfile.mkdtemp())
        timer = self.w._autosave_timer
        self.assertTrue(timer.isActive())
        self.assertEqual(timer.interval(), 7 * 60 * 1000)
        options.put("autosave_min", 2)
        options.put("autosave_on", False)
        self.w.use_options()
        self.assertFalse(timer.isActive())
        self.assertEqual(timer.interval(), 2 * 60 * 1000)
        options.put("autosave_on", True)
        self.w.use_options()
        self.assertTrue(timer.isActive())

    def test_new_shapes_paths_and_texts_look_as_set(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor

        from kiasecut import textlayout
        w = self.w
        c = w.add_shape("shape.rect", QRectF(100, 100, 80, 60))
        def hexes(col):
            return QColor.fromRgbF(*col).name() if isinstance(col, (list, tuple)) else col
        self.assertEqual((hexes(c["asset"]["color"]), c["asset"]["stroke_on"]), ("#7a7aff", False))     # (never set: as before)
        options.put("shape_fill", "#ff8800")
        options.put("shape_stroke_on", True)
        options.put("shape_stroke_color", "#003366")
        options.put("shape_stroke", 3)
        options.put("text_color", "#ff0000")
        options.put("text_size", 24.0)
        c = w.add_shape("shape.rect", QRectF(100, 100, 80, 60))
        a = c["asset"]
        self.assertEqual((hexes(a["color"]), a["stroke_on"], hexes(a["stroke_color"]), a["stroke"]), ("#ff8800", True, "#003366", 3))
        tri = [{"nodes": [[10, 10, 0, 0, 0, 0], [90, 10, 0, 0, 0, 0], [50, 80, 0, 0, 0, 0]], "closed": True}]
        a = w.on_pen_finished(tri)["asset"]
        self.assertEqual((hexes(a["color"]), a["stroke_on"], hexes(a["stroke_color"]), a["stroke"]), ("#ff8800", True, "#003366", 3))
        t = w.add_text((200, 200))
        H = w.session.level()["height"]
        self.assertEqual(t["text"]["color"], [1.0, 0.0, 0.0])
        self.assertAlmostEqual(t["text"]["size"] * textlayout.PX_PER_FONT_UNIT * H / 1080, 24.0, places=2)

    def test_duplicate_moves_by_the_offset_set_and_paste_goes_where_set(self):
        from PySide6.QtCore import QRectF
        w, s = self.w, self.w.session

        def middle(c):
            x0, y0, x1, y1 = document.extents(document.boxes(s.level(), s.frame_us, only={c["id"]}))
            ox, oy = s.origin()
            return ox + (x0 + x1) / 2, oy + (y0 + y1) / 2

        def near(got, want, delta=0.01):
            self.assertAlmostEqual(got[0], want[0], delta=delta)
            self.assertAlmostEqual(got[1], want[1], delta=delta)
        c = w.add_shape("shape.rect", QRectF(100, 100, 80, 60))
        at = middle(c)
        (d,) = w.duplicate_layers([c["id"]])
        near(middle(d), at)                                                   # (0, 0: in place, as before)
        options.put("dup_dx", 20)
        options.put("dup_dy", -10)
        (d,) = w.duplicate_layers([c["id"]])
        near(middle(d), (at[0] + 20, at[1] - 10))
        (e,) = w.duplicate_layers([d["id"]])                                  # (again: one step further)
        near(middle(e), (at[0] + 40, at[1] - 20))
        s.select({c["id"]}, c["id"])
        w.copy_layers()
        (p,) = w.paste_layers()
        near(middle(p), at)                                                   # (原本的位置)
        options.put("paste_at", "view")
        (p,) = w.paste_layers()
        seen = w.canvas.to_page(w.visible_rect().center())
        near(middle(p), seen, 1.0)

    def test_export_begins_with_the_format_size_and_folder_set(self):
        import tempfile
        self.assertEqual(self.w.design.export_rows, [{"scale": 1.0, "suffix": "", "format": "PNG"}])
        there, last = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(lambda: prefs.own().remove(options.LAST_EXPORT))
        dlg = prefs.dialog(self.w)
        self.addCleanup(dlg.deleteLater)
        dlg._build_all()
        f = dlg.design_fields
        options.show(f["export_format"], "SVG")
        options.show(f["export_scale"], 2.0)
        self.assertTrue(dlg.changed())
        dlg.applied.connect(lambda v: prefs.applied(self.w, dlg, v))
        dlg.apply()
        self.assertEqual((options.get("export_format"), options.get("export_scale")), ("SVG", 2.0))
        w2 = DesignWindow(*document.demo())
        self.addCleanup(lambda: (w2.shutdown(), w2.close(), w2.deleteLater()))
        self.assertEqual(w2.design.export_rows, [{"scale": 2.0, "suffix": "", "format": "SVG"}])
        options.exported_to(last)
        self.assertEqual(options.export_folder(), last)                       # (none set: the one last exported to)
        options.put("export_dir", there)
        self.assertEqual(options.export_folder(), there)


if __name__ == "__main__":
    unittest.main()
