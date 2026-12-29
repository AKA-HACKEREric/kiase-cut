"""The inspector keeps the forms it built last (Inspector._put_form): a click on another kind of layer and back puts the form
back instead of building it. What must hold: the form put back is as a new one would be, and shows the clip's values."""
import ast
import inspect
import os
import re
import sys
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QPlainTextEdit  # noqa: E402

from kiasecut import assets, edit, project, theme  # noqa: E402
from kiasecut.ui import fields_control, inspector, layout_control, text_nodes  # noqa: E402
from kiasecut.ui.inspector import Inspector, SpinBox  # noqa: E402

APP = QApplication.instance() or QApplication([])
S = 1_000_000


def shape(i, key="shape.rect", **transform):
    return {"id": f"s{i}", "type": "image", "media": {"path": f"/x/{i}.svg", "width": 100, "height": 80}, "name": key, "start_us": 0,
            "duration_us": 5 * S, "source_start_us": 0, "asset": dict(assets.make(assets.get(key), "#ff0000", "#000000", 1920, 1080), w=100 + i, h=80),
            "transform": {"x": 0.1 * i, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0, **transform}}


def picture(i, **more):
    c = shape(i)
    del c["asset"]
    return dict(c, media={"path": f"/x/{i}.png", "width": 100, "height": 80}, **more)


def text(words, i=0):
    p = project.new(1920, 1080, 30.0)
    return dict(edit.add_text(p, 0, words, 5 * S), id=f"w{i}")


def looks(panel):
    """What the open form shows: each named widget's value and whether it can be seen or used."""
    out = {}
    for k, w in panel.widgets.items():
        v = w.value() if isinstance(w, SpinBox) else w.toPlainText() if isinstance(w, QPlainTextEdit) else \
            (w.currentText(), [w.itemText(i) for i in range(w.count())]) if isinstance(w, QComboBox) else \
            (w.text(), w.isChecked()) if isinstance(w, QAbstractButton) else w.text() if isinstance(w, QLabel) else type(w).__name__
        out[str(k)] = (v, w.isEnabled(), w.isVisibleTo(panel), w.styleSheet(), w.toolTip())
    return out


class KeptForms(unittest.TestCase):
    def setUp(self):
        Inspector.cat_memory.clear()
        Inspector.folded_sections.clear()
        self.built = []
        real = Inspector._build
        self.addCleanup(setattr, Inspector, "_build", real)
        built = self.built

        def build(panel, c, *a, **k):
            built.append(c and c["id"])
            return real(panel, c, *a, **k)
        Inspector._build = build

    def show(self, panel, *clips):
        panel.show_clips(list(clips), 0, 30.0)

    def test_a_form_is_put_back_and_is_as_a_new_one(self):
        rounds = [shape(1), shape(2, "shape.circle", rotation=30.0), text("甲"), picture(3), picture(4, mask={"kind": "circle", "cx": 0.2, "cy": 0.0, "w": 0.5, "h": 0.5}),
                  shape(5, x=0.7), text("乙", 1), shape(6, "shape.circle", opacity=0.4), picture(7)]
        for part in ("main", "mask"):
            panel = Inspector(part=part)
            for c in rounds:
                self.show(panel, c)
            for c in rounds + rounds[::-1]:
                with self.subTest(part=part, clip=c["id"]):
                    self.show(panel, c)
                    new = Inspector(part=part)
                    self.show(new, c)
                    self.assertEqual(looks(panel), looks(new))
                    self.assertEqual([k for k in panel.cat_tabs], [k for k in new.cat_tabs])

    def test_going_back_and_forth_builds_nothing(self):
        panel = Inspector()
        a, b, w = shape(1), shape(2, "shape.circle"), text("甲")
        for c in (a, b, w):
            self.show(panel, c)
        del self.built[:]
        for c in (a, b, w, a, b, w):
            self.show(panel, c)
            self.assertTrue(panel.body.isVisibleTo(panel))
            self.assertEqual(sum(not s["body"].isHidden() for s in panel.kept_forms.values()), 0)
        self.assertEqual(self.built, [])

    def test_an_edit_in_a_form_put_back_is_of_the_clip_shown(self):
        panel, got = Inspector(), []
        a, b, a2 = shape(1), shape(2, "shape.circle"), shape(9)
        for c in (a, b, a2):
            self.show(panel, c)
        panel.paramEdited.connect(lambda *x: got.append(x))
        panel._emit_now(panel.paramEdited, "transform", "flip_h", True)
        self.assertEqual(got[0][0], ["s9"])

    def test_only_a_few_are_kept(self):
        panel = Inspector()
        for i, key in enumerate(k for k in ("shape.rect", "shape.circle", "shape.star", "shape.polygon", "shape.line", "shape.arrow", "shape.triangle",
                                            "shape.heart", "shape.ring") if assets.get(k)):
            self.show(panel, shape(i, key))
            self.show(panel, text("甲"))
            self.show(panel, picture(3))
            self.assertLessEqual(len(panel.kept_forms), Inspector.KEEP_FORMS)

    def test_a_list_or_theme_that_changed_builds_anew(self):
        panel = Inspector(part="mask")
        masked = picture(1, mask={"kind": "image", "path": "/x/a.png"})
        for how in (lambda: panel.set_images([("/x/a.png", "a"), ("/x/b.png", "b")]), theme.refresh):
            self.show(panel, masked)
            self.show(panel, text("甲"))
            self.assertTrue(panel.kept_forms)
            how()
            self.assertFalse(panel.kept_forms)
            del self.built[:]
            self.show(panel, masked)
            self.assertEqual(self.built, ["s1"])

    def test_the_paths_to_follow_are_all_but_the_clip_itself(self):
        panel = Inspector()
        panel.set_path_choices([("s1", "一"), ("s2", "二"), ("s3", "三")])
        items = lambda: [panel.widgets["path_id"].itemData(i) for i in range(panel.widgets["path_id"].count())]
        for c, want in ((shape(1), ["s2", "s3"]), (shape(3), ["s1", "s2"]), (shape(2, "shape.circle"), ["s1", "s3"]), (shape(1), ["s2", "s3"])):
            self.show(panel, c)
            self.assertEqual(items(), [None, *want])
        self.assertEqual(len(self.built), 1 + 2)                 # (the empty panel's, one for each kind)
        self.show(panel, shape(1, path_id="gone"))
        self.assertEqual(panel.widgets["path_id"].currentData(), "gone")

    def test_the_masks_switch_is_not_left_on_in_a_form_put_away(self):
        panel = Inspector(part="mask")
        a, b = picture(1, mask={"kind": "circle"}), picture(2, mask={"kind": "line"})
        self.show(panel, a)
        panel.set_mask_edit(True)
        self.show(panel, b)
        self.assertFalse(panel.mask_edit)
        self.show(panel, a)
        self.assertFalse(panel.widgets["mask_edit"].isChecked())

    def test_the_page_and_the_folded_headings_are_those_chosen_last(self):
        panel = Inspector()
        a, b = shape(1), shape(2, "shape.circle")
        self.show(panel, a)
        self.show(panel, b)
        group = next(g for g in panel.cat_form.groups if g["rows"])
        title = group["head"].text()
        panel.cat_form.fold(group)
        panel.set_category("time") if "time" in panel.cats else None
        self.show(panel, a)
        for g in panel.cat_form.groups:
            self.assertEqual(g["head"].folded, g["head"].text() in panel.folded_sections, title)

    def test_all_the_builders_leave_is_kept_with_the_form(self):
        """An attribute a builder sets and FORM_STATE does not name would stay the other form's."""
        cls = ast.parse(inspect.getsource(inspector)).body
        cls = next(n for n in cls if isinstance(n, ast.ClassDef) and n.name == "Inspector")
        for fn in cls.body:
            if isinstance(fn, ast.FunctionDef) and (fn.name.startswith("_build") or fn.name == "_finish_form"):
                inner = {id(x) for d in ast.walk(fn) if isinstance(d, (ast.Lambda, ast.FunctionDef)) and d is not fn for x in ast.walk(d)}
                for n in ast.walk(fn):
                    if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and id(n) not in inner \
                            and isinstance(n.value, ast.Name) and n.value.id == "self":
                        self.assertIn(n.attr, Inspector.FORM_STATE, fn.name)

    def test_who_else_builds_rows_keeps_none_of_them(self):
        """Another object that builds rows into the form (inspector.text_nodes, .layout_control) finds them in inspector.widgets, which
        goes with the form: one it had kept itself was that of a form that was gone, and using it crashed."""
        for cls in (layout_control.LayoutControl, text_nodes.TextNodes, fields_control.FieldsControl):
            tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
            for fn in ast.walk(tree):
                if isinstance(fn, ast.FunctionDef) and (fn.name == "build" or fn.name.startswith("_build")):
                    kept = [n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)
                            and isinstance(n.value, ast.Name) and n.value.id == "self"]
                    kept += [ast.unparse(n) for n in ast.walk(fn) if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store)
                             and ast.unparse(n.value).startswith("self.") and ast.unparse(n.value) != "self.inspector.widgets"]
                    self.assertEqual(kept, [], f"{cls.__name__}.{fn.name}")
        source = inspect.getsource(Inspector)
        self.assertEqual(set(re.findall(r"self\.(\w+)\.build\(", source)), {"text_nodes", "layout_control", "fields_control"}, "a new one: name its class above")


if __name__ == "__main__":
    unittest.main()
