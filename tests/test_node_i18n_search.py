"""Every node of every add menu (the node effect's, the 路徑效果's, the sound node effect's) in English: a name, no Chinese left in it or
in its menu path, no two nodes named alike in English that are not in Chinese, and nothing on a node (its title, sockets, parameters,
choices) left in Chinese. The add menu's search finds each node by its English name - whole, a word of it, in capitals or not - and by
the name Blender gives it; in the Chinese interface by its Chinese name and by its English name too. A new node without a translation
or a search word fails here."""
import json
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QSettings  # noqa: E402
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp())
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from kiasecut import dsp, dynamic, fx, i18n, nodegraph as ng, nodemenu, soundedit, soundfx, soundnumbers  # noqa: E402
from kiasecut.ui import searchbox, sound_library  # noqa: E402
from kiasecut.ui.effects_panel import EffectsPanel  # noqa: E402
from kiasecut.ui.vfx_panel import ROLE_REF, VfxPanel  # noqa: E402
from kiasecut.ui import sound_node_editor as sne  # noqa: E402
from kiasecut.ui.main_window import MainWindow  # noqa: E402
from kiasecut.ui.node_editor import NodeEditor  # noqa: E402
from test_soundedit import make  # noqa: E402

APP = QApplication.instance() or QApplication([])
HOME = tempfile.mkdtemp()                       # (never the user's own Library and root folder)
MainWindow.app_root = lambda self: HOME
MainWindow.default_library_root = lambda self: os.path.join(HOME, "Library")
CHINESE = re.compile("[㐀-鿿]")
TOP = 5                                         # a node's whole name puts it this high in the list, at least

# Blender's names (its compositor, its Geometry Nodes for the 路徑 nodes) and After Effects' -> the node they find among the first three:
# a filter's name in the layout ("nodes/math") or a node that is no filter as nodemenu.node_key names it ("@params").
BLENDER = {
    "Alpha Over": "nodes/alpha_over", "Blackbody": "nodes/blackbody", "Bokeh Blur": "lens_blur", "Blur": "blur",
    "Brightness/Contrast": "nodes/bright_contrast", "Bright/Contrast": "nodes/bright_contrast", "Clamp": "nodes/clamp",
    "Color Ramp": "blender_color_ramp", "ColorRamp": "blender_color_ramp", "Combine Color": "nodes/combine", "Combine XYZ": "nodes/combine_xyz",
    "Compare": "nodes/compare", "Crop": "nodes/crop", "Float Curve": "nodes/float_curve", "Defocus": "lens_blur",
    "Dilate/Erode": "nodes/dilate_erode", "Directional Blur": "motion_blur", "Box Mask": "nodes/rounded_square_mask",
    "Exposure": "nodes/exposure", "Filter": "nodes/filter", "Flip": "nodes/flip", "Gamma": "nodes/gamma", "Glare": "blender_glare",
    "Hue/Saturation/Value": "nodes/hue_sat_value", "Hue Saturation Value": "nodes/hue_sat_value", "Image Info": "nodes/image_info",
    "Image Coordinates": "nodes/coordinate", "Index Switch": "nodes/index_switch", "Integer": "nodes/integer", "Invert Color": "invert",
    "Kuwahara": "oil_paint", "Lens Distortion": "blender_lens_distortion", "Luminance Key": "value_key", "Map Range": "nodes/map_range",
    "Map UV": "nodes/map_uv", "Math": "nodes/math", "Menu Switch": "nodes/menu_switch", "Mix": "nodes/mix", "Mix Color": "nodes/mix",
    "Normalize": "nodes/normalize", "Pixelate": "pixelate", "Posterize": "posterize", "Rotate": "nodes/rotate", "RGB": "nodes/rgb",
    "RGB Curves": "nodes/rgb_curves", "RGB to BW": "nodes/rgb_to_bw", "Scale": "scale", "Separate Color": "nodes/separate_color",
    "Separate XYZ": "nodes/separate_xyz", "Set Alpha": "nodes/set_alpha", "Split": "nodes/split", "Switch": "nodes/switch",
    "Transform": "nodes/transform", "Translate": "translate", "Value": "nodes/value", "Vector": "nodes/vector",
    "Vector Curves": "nodes/vector_curves", "Vector Math": "nodes/vector_math", "Vector Rotate": "nodes/vector_rotate", "Viewer": "@viewer",
    "Brick Texture": "nodes/tex_brick", "Checker Texture": "nodes/tex_checker", "Gabor Texture": "nodes/tex_gabor",
    "Gradient Texture": "nodes/tex_gradient", "Magic Texture": "nodes/tex_magic", "Noise Texture": "nodes/tex_noise",
    "Voronoi Texture": "nodes/tex_voronoi", "Wave Texture": "nodes/tex_wave", "White Noise Texture": "nodes/tex_white_noise",
    "Random Value": "nodes/random_value", "Integer Math": "nodes/integer_math", "Boolean Math": "nodes/boolean_math", "Boolean": "nodes/boolean",
    "Chroma Key": "chroma_key", "Group Input": "@params", "Frame": "@frame", "Reroute": "@reroute", "Image": "@source/image",
    "Movie Clip": "@source/video", "Scene Time": "nodes/time", "Repeat Zone": "nodes/loop_input", "Index": "nodes/index",
    "String": "@string", "Font": "@font", "Menu": "nodes/menu", "Join Strings": "nodes/str_join", "String Length": "nodes/str_length",
    "Slice String": "nodes/str_slice", "Replace String": "nodes/str_replace", "Find in String": "nodes/str_find",
    "Match String": "nodes/str_match", "Value to String": "nodes/str_number", "Lowercase": "nodes/str_case", "Bloom": "blender_glare",
    "Fog Glow": "blender_glare", "Lens Flare": "lens_flare", "Film Grain": "blender_sensor_noise", "Sensor Noise": "blender_sensor_noise",
    "Instance on Points": "@vector/instance", "Distribute Points": "@vector/scatter", "Curve to Points": "@vector/points",
    "Trim Curve": "@vector/trim", "Fillet Curve": "@vector/round", "Reverse Curve": "@vector/reverse", "Set Position": "@vector/movepoints",
    "Join Geometry": "@vector/add", "Mesh Boolean": "@vector/boolean", "Curve Length": "@vector/measure", "Sample Curve": "@vector/pick_point",
    "Trim Paths": "@vector/trim", "Merge Paths": "@vector/boolean", "Offset Path": "@vector/offset", "Round Corners": "@vector/round",
    "Pucker & Bloat": "@vector/bulge", "Zig Zag": "@vector/zigzag", "Roughen": "@vector/noise", "Repeater": "@vector/array",
    "Add Anchor Points": "@vector/subdivide", "Subdivide Curve": "@vector/subdivide", "Free Distort": "@vector/freedistort",
    "Scribble": "@vector/scribble", "Arrowheads": "@vector/arrow", "Pathfinder": "@vector/pathfinder", "Spiral": "@vector/spiral",
    "Audio Spectrum": "@source/spectrum", "Audio Waveform": "@source/waveform", "Cell Pattern": "nodes/tex_cells",
    "Turbulent Noise": "nodes/tex_ae_fractal", "Fractal Noise": "nodes/tex_fractal_noise",
}


def key(payload):
    return json.dumps(payload, sort_keys=True, default=str)


def what(payload):
    """A payload as BLENDER names it."""
    if isinstance(payload, dict) and payload.get("ref") and "set" not in payload:
        return str(payload["ref"])[len("builtin:"):]
    return "@" + nodemenu.node_key(payload) if isinstance(payload, dict) else str(payload)


def found(box, typed):
    """The payloads a search finds, best first."""
    box.search.setText(typed)
    return [p for _it, p in box.found if p is not None]


def nodes_of(box, sound=False):
    """[(path, name, payload)] a box has a node by, each node once: not the menus' choices listed one by one (數學 ▸ 向下取整)."""
    out, seen = [], set()
    for path, name, payload, words in box.entries:
        if (words is None or sound) and key(payload) not in seen:
            seen.add(key(payload))
            out.append((path, name, payload))
    return out


class Boxes:
    """The search boxes of the add menus, in a language (made once each: a menu holds hundreds of entries)."""
    made = {}

    @classmethod
    def vfx(cls, code, path=False):
        if (code, path) not in cls.made:
            i18n.set_language(code)
            effect = fx.new_effect(fx.GRAPH, "e1")
            if path:
                effect["graph"]["path"] = True
            ed = NodeEditor()
            ed.show_clip({"id": "c1", "type": "image", "effects": [effect]})
            got = []
            ed.popup = lambda menu, _pos: got.append(menu)
            boxes = []
            real = searchbox.SearchBox.__init__

            def keep(self, *a, **kw):
                real(self, *a, **kw)
                boxes.append(self)
            with mock.patch.object(searchbox.SearchBox, "__init__", keep):
                ed.add_menu(ed.view.mapToScene(ed.view.rect().center()), ed.mapToGlobal(ed.rect().center()))
            cls.made[code, path] = (ed, got[0], boxes[0])
            i18n.set_language(i18n.SOURCE)
        return cls.made[code, path][2]

    @classmethod
    def sound(cls, code):
        if (code, "sound") not in cls.made:
            i18n.set_language(code)
            win = MainWindow()
            win.relink = lambda pr: True
            win.set_project(make())
            win.set_audio_page(True)
            page = win.audio_page
            page.select(("clip", "c1"))
            page.add_effect(soundfx.GRAPH)
            page.open_graph(soundedit.chain(page.level(), ("clip", "c1"))[0]["id"])
            boxes = []
            real = searchbox.SearchBox.__init__

            def keep(self, *a, **kw):
                real(self, *a, **kw)
                boxes.append(self)

            class Shown(QMenu):
                def exec(self, *_):
                    pass
            with mock.patch.object(searchbox.SearchBox, "__init__", keep), mock.patch.object(sne, "Menu", Shown):
                page.nodes.add_menu(QPoint(0, 0), QPointF(0, 0))
            cls.made[code, "sound"] = (win, page, boxes[0])
            i18n.set_language(i18n.SOURCE)
        return cls.made[code, "sound"][2]


def all_boxes(code):
    out = [("node effect", Boxes.vfx(code), False), ("路徑效果", Boxes.vfx(code, True), False)]
    if not dsp.error():
        out.append(("sound node effect", Boxes.sound(code), True))
    return out


class NamesTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language(i18n.SOURCE)

    def test_every_node_and_menu_has_an_english_name(self):
        for label, box, sound in all_boxes("en"):
            bad = [f"{path} ▸ {name}" for path, name, _p, _w in box.entries if CHINESE.search(path + name) or not name.strip()]
            self.assertEqual(bad, [], label)

    def test_no_two_nodes_share_an_english_name_they_do_not_share_in_chinese(self):
        """(布林運算 was once two nodes' word, the one translation written over the other)"""
        for (label, english, sound), (_l, chinese, _s) in zip(all_boxes("en"), all_boxes("zh_TW")):
            zh = {key(p): name for _path, name, p in nodes_of(chinese, sound)}
            named = {}
            for _path, name, p in nodes_of(english, sound):
                named.setdefault(name.lower(), set()).add(zh.get(key(p), name))
            self.assertEqual({n: sorted(z) for n, z in named.items() if len(z) > 1}, {}, label)

    def test_the_english_search_finds_every_node_by_its_name(self):
        for label, box, sound in all_boxes("en"):
            missed = []
            for path, name, p in nodes_of(box, sound):
                for typed in (name, name.upper(), name.lower()):
                    at = [key(q) for q in found(box, typed)]
                    if key(p) not in at[:TOP]:
                        missed.append((typed, path))
                for word in set(re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", name)):
                    if key(p) not in [key(q) for q in found(box, word)]:
                        missed.append((word, name))
            self.assertEqual(missed, [], label)

    def test_the_chinese_interface_finds_every_node_by_its_chinese_and_english_names(self):
        for (label, english, sound), (_l, chinese, _s) in zip(all_boxes("en"), all_boxes("zh_TW")):
            said = {key(p): name for _path, name, p in nodes_of(english, sound)}
            missed = []
            for path, name, p in nodes_of(chinese, sound):
                if key(p) not in [key(q) for q in found(chinese, name)][:TOP]:
                    missed.append((name, path))
                if key(p) in said and key(p) not in [key(q) for q in found(chinese, said[key(p)])]:
                    missed.append((said[key(p)], path))
            self.assertEqual(missed, [], label)

    def test_blenders_names_find_the_node(self):
        for code in ("en", "zh_TW"):
            box = Boxes.vfx(code)
            missed = {}
            for name, node in BLENDER.items():
                first = [what(p) for p in found(box, name)][:3]
                if node not in first:
                    missed[name] = (node, first)
            self.assertEqual(missed, {}, code)

    def test_every_search_word_is_of_a_node_in_a_menu(self):
        """(a node renamed or taken out leaves its words behind)"""
        layout = nodemenu.ROOT + nodemenu.AFTER + nodemenu.PATH_ROOT
        refs = {r[len("builtin:"):] for r in nodemenu.placed(layout)}
        keys = set()

        def walk(items):
            for it in items:
                if isinstance(it, tuple) and it[0] == "menu":
                    walk(it[2])
                elif isinstance(it, tuple) and it[0] == "node" and not it[2].get("ref"):
                    keys.add(nodemenu.node_key(it[2]))
        walk(layout)
        self.assertEqual(sorted(set(nodemenu.ALIASES) - refs), [])
        self.assertEqual(sorted(keys - set(nodemenu.NODE_ALIASES)), [])
        self.assertEqual(sorted(set(nodemenu.NODE_ALIASES) - keys), [])
        self.assertEqual(sorted(k for k in nodemenu.PRESETS if k not in refs), [])


class NodeTextTests(unittest.TestCase):
    """What is written on each node of the add menus, in English."""
    def tearDown(self):
        i18n.set_language(i18n.SOURCE)

    def texts(self, path):
        i18n.set_language("en")
        box = Boxes.vfx("en", path)
        effect = fx.new_effect(fx.GRAPH, "e1")
        graph = effect["graph"]
        graph["path"] = path
        for i, (_where, _name, p) in enumerate(nodes_of(box)):
            if isinstance(p, dict) and p.get("type") not in (ng.FRAME,):
                ng.add_node(graph, dict(p), (i % 10) * 400, (i // 10) * 900)
        ed = NodeEditor()
        self.addCleanup(ed.deleteLater)
        ed.show_clip({"id": "c1", "type": "image", "effects": [effect]})
        for item in list(ed.view.items_by_id.values()):
            for panel in [r for r in getattr(item, "rows", ()) if r["kind"] == "panel"]:
                ed.set_panel_opened(item.nid, panel["label"], True)
        ed.rebuild()
        APP.processEvents()
        out = []
        for item in ed.view.items_by_id.values():
            if not hasattr(item, "rows"):
                continue
            out.append((item.title, item.title))
            for r in item.rows:
                out.append((item.title, r["shown"]))
                q = r["p"] if r["kind"] == "param" else None
                if q is not None and getattr(q, "type", None) == "menu":
                    out += [(item.title, item.say_choice(q, c)) for c in q.items]
        return out

    def test_nothing_on_a_node_is_left_in_chinese(self):
        theirs = set(dynamic.DEFAULT_NAMES)            # (a new Menu Switch's options: saved in the node, the user's to rename)
        for path in (False, True):
            left = sorted({(title, t) for title, t in self.texts(path) if t and CHINESE.search(t) and t not in theirs})
            self.assertEqual(left, [], "路徑效果" if path else "node effect")


class OtherSearchTests(unittest.TestCase):
    """The other searches of the Chinese interface find the effects by their English names too."""
    def setUp(self):
        i18n.set_language(i18n.SOURCE)

    def test_the_effects_panels_add_menu(self):
        panel = EffectsPanel()
        self.addCleanup(panel.deleteLater)
        panel._fill_menu()
        box = panel.add_btn.menu()._search_box
        for typed, ref in (("Bokeh blur", "builtin:lens_blur"), ("swirl", "builtin:swirl"), ("Vignette (soft)", "builtin:vignette"), ("漩渦", "builtin:swirl")):
            self.assertEqual(found(box, typed)[:1], [ref], typed)

    def test_the_vfx_list(self):
        panel = VfxPanel()
        self.addCleanup(panel.deleteLater)
        panel.rebuild()
        for typed, ref in (("bokeh blur", "builtin:lens_blur"), ("Swirl", "builtin:swirl"), ("漩渦", "builtin:swirl")):
            panel.search.setText(typed)
            shown = [lst.item(i).data(ROLE_REF) for _head, lst in panel.cats for i in range(lst.count()) if not lst.item(i).isHidden()]
            self.assertEqual(shown, [ref], typed)

    @unittest.skipIf(dsp.error(), "the sound effects library is not here")
    def test_the_sound_library(self):
        page = types.SimpleNamespace(save_preset_here=lambda: None, library_root=lambda: HOME)
        lib = sound_library.SoundLibrary(page)
        self.addCleanup(lib.deleteLater)
        missed = []
        for _category, kinds in soundfx.CATEGORIES:
            for kind in kinds:
                typed = i18n.english(soundfx.EFFECTS[kind]["title"])
                lib.search.setText(typed)
                shown = []

                def walk(item):
                    if item.data(0, sound_library.KIND) is not None and not item.isHidden():
                        shown.append(item.data(0, sound_library.DATA))
                    for i in range(item.childCount()):
                        walk(item.child(i))
                for i in range(lib.tree.topLevelItemCount()):
                    walk(lib.tree.topLevelItem(i))
                if kind not in shown:
                    missed.append(typed)
        self.assertEqual(missed, [])


if __name__ == "__main__":
    unittest.main()
