"""KiaseDesign's variants (變體) and instance swap (替換): 加入變體 copies a component into a set (its layers with ids of their
own, its parameters bound to the copies), 合併成變體 puts components in one; an instance picks a variant of its set, or any
other component, keeping its own values of parameters of the same name and kind, its middle and how much bigger than its
component it is drawn; the lists call a variant "set / variant"; all of it comes back from the file."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import components, edit, project  # noqa: E402
from kiasedesign import document, kdesign, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if project.clip_name(c) == name)


class Base(unittest.TestCase):
    def setUp(self):
        self.w = w = DesignWindow(*document.demo())
        w.resize(1400, 900)
        w.show()
        shots.settle(5)
        self.addCleanup(self.close)
        s = w.session
        lvl = s.level()
        ids = {named(lvl, "Rectangle")["id"], named(lvl, "Title")["id"]}
        s.select(ids, next(iter(ids)))
        self.kid = w.create_component()
        self.inst = s.selected_clips()[0]["id"]
        title = named(s.root["compounds"][self.kid], "Title")
        s.root_edit("p", lambda root: edit.add_param(root, self.kid, "text", "標題", [[title["id"], "content"]]) and True)
        shots.settle()

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    @property
    def s(self):
        return self.w.session

    def inst_clip(self):
        return edit.find(self.s.level(), self.inst)[1]


class VariantTests(Base):
    def test_a_variant_is_a_copy_in_a_set_with_its_parameters(self):
        s, root = self.s, self.s.root
        new = self.w.add_variant(self.kid)
        self.assertEqual(s.editing(), new)                                  # (opened, to be made different)
        sid = document.set_of(root, self.kid)
        self.assertEqual(document.variants(root, sid), [self.kid, new])
        self.assertEqual([document.variant_name(root, k) for k in (self.kid, new)], ["預設", "變體 2"])
        a, b = root["compounds"][self.kid], root["compounds"][new]
        ids_a = {c["id"] for c in project.walk_clips(a["tracks"])}
        ids_b = {c["id"] for c in project.walk_clips(b["tracks"])}
        self.assertFalse(ids_a & ids_b)                                     # (layers of its own)
        pb = components.params(b)[0]
        self.assertEqual(pb["name"], "標題")
        self.assertTrue(all(cid in ids_b for cid, _ in pb["binds"]))
        self.assertEqual(document.label_of(root, new), "{} / 變體 2".format(root["component_sets"][sid]["name"]))
        self.assertNotIn(new, [p[0] for p in s.pages()])
        s.leave_component()
        self.w.undo()
        self.assertIsNone(document.set_of(s.root, self.kid))

    def test_combine_puts_components_in_one_set(self):
        s = self.s
        lvl = s.level()
        s.select({named(lvl, "Ellipse")["id"]}, named(lvl, "Ellipse")["id"])
        other = self.w.create_component()
        sid = self.w.combine_variants([self.kid, other])
        self.assertEqual(document.variants(s.root, sid), [self.kid, other])

    def test_an_instance_picks_a_variant_keeping_its_values_and_size(self):
        s = self.s
        new = self.w.add_variant(self.kid)
        rect = named(s.level(), "Rectangle")
        s.apply("顏色", lambda lvl: edit.set_param(lvl, rect["id"], "asset", "color", "#ff00aa"))
        s.leave_component()
        s.select({self.inst}, self.inst)
        pid = components.params(s.root["compounds"][self.kid])[0]["id"]
        self.w.set_instance_param(pid, "Hello")
        before = document.extents([b for b in document.boxes(s.level()) if b.clip["id"] == self.inst])
        shots.settle()
        box = self.w.design.fields["inst_variant"]
        self.assertEqual([box.itemText(i) for i in range(box.count())], ["預設", "變體 2"])
        box.activated.emit(box.findData(new))
        c = self.inst_clip()
        self.assertEqual(c["compound_id"], new)
        p2 = components.params(s.root["compounds"][new])[0]
        self.assertEqual(components.value(c, p2, 0), "Hello")             # (the same name and kind: kept)
        after = document.extents([b for b in document.boxes(s.level()) if b.clip["id"] == self.inst])
        for x, y in zip(before, after):
            self.assertAlmostEqual(x, y, delta=1.0)
        self.w.undo()
        self.assertEqual(self.inst_clip()["compound_id"], self.kid)

    def test_swap_for_another_component_drops_values_it_has_no_parameter_for(self):
        s = self.s
        lvl = s.level()
        s.select({named(lvl, "Ellipse")["id"]}, named(lvl, "Ellipse")["id"])
        other = self.w.create_component()
        s.select({self.inst}, self.inst)
        pid = components.params(s.root["compounds"][self.kid])[0]["id"]
        self.w.set_instance_param(pid, "Hello")
        self.w.swap_instance(other)
        c = self.inst_clip()
        self.assertEqual(c["compound_id"], other)
        self.assertNotIn("params", c)
        e = document.extents([b for b in document.boxes(s.level()) if b.clip["id"] == self.inst])
        comp = s.root["compounds"][other]
        self.assertAlmostEqual(e[2] - e[0], comp["width"], delta=1.0)     # (at the new one's own size)

    def test_a_component_cannot_be_swapped_into_itself(self):
        s = self.s
        new = self.w.add_variant(self.kid)                                   # (editing the new variant)
        made = self.w.place_component(self.kid)
        s.select({made["id"]}, made["id"])
        self.w.swap_instance(new)
        self.assertEqual(edit.find(s.level(), made["id"])[1]["compound_id"], self.kid)

    def test_it_comes_back_from_the_file(self):
        d = tempfile.mkdtemp(prefix="kdesign-var-", dir=os.environ.get("TMPDIR") or None)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        new = self.w.add_variant(self.kid)
        path = os.path.join(d, "v.kdesign")
        kdesign.write(path, self.s.root)
        root, _kept = kdesign.read(path)
        sid = document.set_of(root, new)
        self.assertEqual(document.variants(root, sid), [self.kid, new])


if __name__ == "__main__":
    unittest.main()
