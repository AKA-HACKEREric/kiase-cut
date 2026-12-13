"""KiaseDesign's variants in KiaseCut (components.VARIANT): an instance of a component that is a variant of a set knows its
set's others (c["variant_comps"], linked, never stored); its own "@variant" value - keyframed, held - picks which one it
draws at each moment, its own values of parameters of the same name and kind going with it; ↺ (reset_params) gives back
its own component; the .kdesign importer brings a set's others along."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import components, edit, project  # noqa: E402
from kiasedesign import document  # noqa: E402

V = components.VARIANT


def named(level, name):
    return next(c for c in project.walk_clips(level["tracks"]) if project.clip_name(c) == name)


def setup():
    """(root, artboard, variant a, variant b, the instance) - b's rectangle pink, a 標題 text parameter in both."""
    root, kid = document.demo()
    lvl = root["compounds"][kid]
    edit.ROOTS.append(root)
    try:
        a, inst = document.make_component(root, kid, [named(lvl, "Rectangle")["id"], named(lvl, "Title")["id"]])
        title = named(root["compounds"][a], "Title")
        edit.add_param(root, a, "text", "標題", [[title["id"], "content"]])
        b = document.add_variant(root, a)
        rect = named(root["compounds"][b], "Rectangle")
        edit.set_param(root["compounds"][b], rect["id"], "asset", "color", "#ff00aa")
    finally:
        edit.ROOTS.pop()
    project.link(root)
    return root, kid, a, b, edit.find(lvl, inst["id"])[1]


class VariantKeyTests(unittest.TestCase):
    def test_an_instance_knows_its_sets_others(self):
        root, _kid, a, b, c = setup()
        self.assertEqual([k for _n, k in components.variant_choices(c)], [a, b])
        self.assertEqual([n for n, _k in components.variant_choices(c)], ["預設", "變體 2"])
        stored = json.loads(project.dumps(root))
        self.assertTrue(all("variant_comps" not in k for comp in stored["compounds"].values()
                            for t in comp["tracks"] for k in t["clips"]))

    def test_keyframes_pick_the_variant_drawn_and_carry_the_values(self):
        root, kid, a, b, c = setup()
        lvl = root["compounds"][kid]
        pa = components.params(root["compounds"][a])[0]
        edit.set_param(lvl, c["id"], "params", pa["id"], "Hello")
        edit.set_keys(lvl, c["id"], "params", V, [[0, a, 0, 0, 0, 0], [20_000, b, 0, 0, 0, 0]])
        first, later = components.content(c, 10_000), components.content(c, 30_000)
        rect = lambda comp: next(k for k in project.walk_clips(comp["tracks"]) if project.clip_name(k) == "Rectangle")
        pink = [1.0, 0.0, round(0xaa / 255, 4), 1.0]
        colour = lambda k: [round(x, 4) for x in k["asset"]["color"]]
        self.assertNotEqual(colour(rect(first)), pink)
        self.assertEqual(colour(rect(later)), pink)
        title = lambda comp: next(k for k in project.walk_clips(comp["tracks"]) if project.clip_name(k) == "Title")
        self.assertEqual(title(first)["text"]["content"], "Hello")
        self.assertEqual(title(later)["text"]["content"], "Hello")          # (標題 is 標題 in the other one too)
        edit.reset_params(lvl, c["id"], [V])
        self.assertNotEqual(colour(rect(components.content(c, 30_000))), pink)

    def test_only_an_instance_of_a_variant_takes_it(self):
        root, kid, a, _b, c = setup()
        lvl = root["compounds"][kid]
        plain = named(lvl, "Ellipse")
        with self.assertRaises(edit.EditError):
            edit.set_keys(lvl, plain["id"], "params", V, [[0, a, 0, 0, 0, 0]])
        edit.set_param(lvl, c["id"], "params", V, a)

    def test_both_halves_of_a_split_instance_pick_from_the_set(self):
        root, kid, a, b, c = setup()
        lvl = root["compounds"][kid]
        edit.set_keys(lvl, c["id"], "params", V, [[0, a, 0, 0, 0, 0], [c["duration_us"] - 1000, b, 0, 0, 0, 0]])
        edit.ROOTS.append(root)
        try:
            right = edit.split(lvl, c["id"], c["start_us"] + c["duration_us"] // 2)
        finally:
            edit.ROOTS.pop()
        self.assertEqual([k for _n, k in components.variant_choices(right)], [a, b])
        self.assertIs(components._variant(right, right["duration_us"] - 1)["compound"], root["compounds"][b])   # (its key)

    def test_a_variant_holding_the_instance_s_own_component_is_refused(self):
        root, kid, a, b, c = setup()
        comps = root["compounds"]
        edit.ROOTS.append(root)
        try:                                                           # (an instance of a, inside b; then it is keyed to b)
            edit.place_compound(root, comps[b], a, None, 0)
            edit.flatten_static(comps[b], root["fps"])
            project.link(root)
            k = next(x for x in project.walk_clips(comps[b]["tracks"]) if x.get("compound_id") == a)
            with self.assertRaises(edit.EditError):
                edit.set_param(comps[b], k["id"], "params", V, b)     # (b would draw itself)
            edit.set_param(comps[kid], c["id"], "params", V, b)       # (on the artboard: fine)
        finally:
            edit.ROOTS.pop()

    def test_an_instance_is_outlined_as_big_as_the_variant_it_shows(self):
        from kiasecut import canvasgeo
        root, kid, a, b, c = setup()
        lvl = root["compounds"][kid]
        edit.ROOTS.append(root)
        try:
            edit.resize_compound(root, b, (root["compounds"][a]["width"] * 2, root["compounds"][a]["height"]), scale=1.0)
        finally:
            edit.ROOTS.pop()
        project.link(root)
        c = edit.find(lvl, c["id"])[1]
        before = canvasgeo.base_size(c, lvl["width"], lvl["height"], 0)
        edit.set_param(lvl, c["id"], "params", V, b)
        after = canvasgeo.base_size(c, lvl["width"], lvl["height"], 0)
        drawn = components.content(c, 0)
        self.assertEqual((drawn["width"], drawn["height"]), (root["compounds"][b]["width"], root["compounds"][b]["height"]))
        self.assertAlmostEqual(after[0] / after[1], drawn["width"] / drawn["height"], 3)
        self.assertNotAlmostEqual(after[0] / after[1], before[0] / before[1], 2)

    def test_the_importer_brings_the_others_along(self):
        from kiasecut.importers import kdesign as importer
        root, kid, a, b, _c = setup()
        deps = importer._deps(root["compounds"], kid)
        self.assertIn(a, deps)
        self.assertIn(b, deps)

    def test_the_inspector_has_a_variant_row_with_its_key(self):
        from kiasecut.ui.inspector import Inspector
        root, kid, a, b, c = setup()
        lvl = root["compounds"][kid]
        edit.set_keys(lvl, c["id"], "params", V, [[0, a, 0, 0, 0, 0], [20_000, b, 0, 0, 0, 0]])
        ins = Inspector()
        self.addCleanup(ins.deleteLater)
        got = []
        ins.paramEdited.connect(lambda *a: got.append(a))
        ins.show_clip(c, 30_000, root["fps"])
        box = ins.widgets[("params", V)]
        self.assertEqual([box.itemData(i) for i in range(box.count())], [a, b])
        self.assertEqual(box.currentData(), b)                             # (what it shows there)
        self.assertTrue(ins.widgets[("reset", V)].isEnabled())
        box.activated.emit(0)
        self.assertEqual(got[-1][-3:], ("params", V, a))


if __name__ == "__main__":
    unittest.main()
