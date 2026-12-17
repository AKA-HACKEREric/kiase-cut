"""向量數學 shows only the output its operation gives, as Blender's: 數值 for 點積 / 距離 / 長度, 向量 for every other."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KIASECUT_NODE_GL", "0")

from PySide6.QtWidgets import QApplication  # noqa: E402

from kiasecut import fx, nodegraph as ng  # noqa: E402
from kiasecut.ui.node_editor import NodeEditor  # noqa: E402

APP = QApplication.instance() or QApplication([])
REF = "builtin:nodes/vector_math"
NUMBERS = ("點積", "距離", "長度")


class VectorMathOutputs(unittest.TestCase):
    def test_rule(self):
        d = fx.get(REF)
        self.assertIsNone(d.error)
        op = next(p for p in d.params if p.name == "op")
        for choice in op.items:
            shown = [o for o, _l in d.outputs if fx.shown(d, o, {"op": choice})]
            self.assertEqual(shown, ["value"] if choice in NUMBERS else ["vector"], choice)

    def test_the_box_follows_the_operation(self):
        e = fx.new_effect(fx.GRAPH, "e1")
        nid = ng.add_node(e["graph"], {"type": "filter", "ref": REF})
        e["params"].update({k: v for k, v in ng.default_params(e["graph"]).items() if k not in e["params"]})
        ed = NodeEditor()
        ed.resize(900, 500)
        ed.show()
        clip = {"id": "c1", "type": "image", "effects": [e]}
        ed.show_clip(clip)
        APP.processEvents()
        self.assertEqual([o for o, _l in ed.view.items_by_id[nid].shown_outputs()], ["vector"])
        e["params"][ng.param_key(nid, "op")] = "距離"
        ed.show_clip(clip)
        APP.processEvents()
        self.assertEqual([o for o, _l in ed.view.items_by_id[nid].shown_outputs()], ["value"])


if __name__ == "__main__":
    unittest.main()
