"""What the translations (kiasecut/i18n.py) are missing.

    python tools/i18n_check.py [language ...]        (no names: every language but the source)

Says, for each language: texts the code translates that have no translation (they show in
Chinese), translations nothing asks for any more (the Chinese was reworded: move the
translation to the new text), and translations whose {placeholders} are not the text's (or
that have an "&" Qt would hide).
Ends with 1 when there is any. The texts: every tr("...") and N_("...") in kiasecut, and the
tables of names listed in table_texts()."""
import ast
import glob
import os
import re
import symtable
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kiasecut import fx, i18n, soundfx  # noqa: E402

CHINESE = re.compile("[㐀-鿿]")
PLACEHOLDER = re.compile(r"\{[^{}]*\}")
CONTEXT = re.compile(r"^[a-z0-9]+\|")          # a key's context (a text may have a "|" of its own)


def code_texts():
    """{key: where it is first} of the tr("...") and N_("...") in the code."""
    out = {}
    for folder, _dirs, files in os.walk(os.path.join(ROOT, "kiasecut")):
        for name in sorted(files):
            if not name.endswith(".py") or name == "i18n.py":
                continue
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "N_")):
                    continue
                texts = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                if not texts or not isinstance(node.args[0], ast.Constant):
                    continue
                key = f"{texts[1]}|{texts[0]}" if len(texts) > 1 else texts[0]
                out.setdefault(key, f"{os.path.relpath(path, ROOT)}:{node.lineno}")
    return out


# methods that take the name of an undo step, and which argument it is: the name is shown through tr(name, "undo")
UNDO_CALLS = {"apply": 0, "apply_root": 0, "edit": 0, "edit_many": 1, "edit_target": 1, "wire_each": 1, "do": 0,
              "after_edit": 0, "apply_each": 0, "apply_each_timed": 0, "fx_each": 0, "align_or_space": 0, "library_do": 0,
              "paths_changed": 1, "copy_into_media": 1, "ul_paths_changed": 1, "ul_do": 2, "add_effects_to": 2, "add_path_clip": 1}


def undo_texts():
    """{"undo|name": where} of the undo steps' names written in the calls of the interface."""
    out = {}

    def names(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node
        elif isinstance(node, ast.IfExp):
            yield from names(node.body)
            yield from names(node.orelse)
        elif isinstance(node, ast.BoolOp):
            for value in node.values:
                yield from names(value)

    for path in sorted(glob.glob(os.path.join(ROOT, "kiasecut", "ui", "*.py"))):
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in UNDO_CALLS):
                continue
            at = UNDO_CALLS[node.func.attr]
            if len(node.args) > at:
                for name in names(node.args[at]):
                    if CHINESE.search(name.value):
                        out.setdefault(f"undo|{name.value}", f"{os.path.relpath(path, ROOT)}:{name.lineno}")
    from kiasecut.ui.main_window import MainWindow
    out.update({f"undo|{name}": "MainWindow.PARAM_LABELS" for name in [*MainWindow.PARAM_LABELS.values(), "遮罩"]})
    return out


def table_texts():
    """{key: the table} of the names that are translated where they are drawn. Those without
    Chinese (Q, Bus, 12 dB/oct) read the same everywhere."""
    texts = [soundfx.GRAPH_TITLE, *soundfx.EQ_TYPES, *(title for title, _kinds in soundfx.CATEGORIES)]
    for spec in soundfx.EFFECTS.values():
        texts.append(spec["title"])
        for p in spec["params"]:
            texts += [p["label"], *p.get("choices", ())]
    out = {text: "soundfx.py" for text in texts if CHINESE.search(text)}
    out.update(filter_texts())
    out.update(panel_tables())
    out.update(node_texts())
    out.update(sound_and_asset_texts())
    out.update(inspector_tables())
    out.update(wiki_texts())
    from kiasecut import assets, mesh, textpresets, userlib
    names = [a.name for a in assets.ASSETS if a.cat != "path"] + [title for _cat, title in assets.CATEGORIES]
    names += [name for _k, name, _f in textpresets.PRESETS] + [spec[0] for spec in mesh.PRIMITIVES.values()]
    out.update({f"asset|{name}": "the built-in assets' names" for name in names if CHINESE.search(name)})
    out.update({f"library|{title}": "userlib.CATEGORIES" for _key, title in userlib.CATEGORIES})
    from kiasecut import components, lfo, mapping, rack, racklinks
    for table in (mapping.MODES, lfo.WAVES, lfo.LOOPS, lfo.UNITS):
        out.update({name: "a table (mapping.py, lfo.py)" for _k, name in table if CHINESE.search(name)})
    out.update({name: "mapping.BEZIER_PRESETS" for name, _v in mapping.BEZIER_PRESETS})
    from kiasecut.ui.rack_panel import EASINGS
    out.update({f"inspector|{r[0]}": "components.NUMBERS" for r in components.NUMBERS.values() if CHINESE.search(r[0])})
    out.update({f"prop|{r[1]}": "components.PROPS" for r in components.PROPS.values()})
    out.update({f"rack|{name}": "rack.KINDS" for name in rack.KINDS.values()})
    out.update({name: "a table" for name in [*components.KINDS.values(), *racklinks.TEXT_COLORS.values(), *(n for n, _k in EASINGS)]})
    from kiasecut import edit
    out.update({f"channel|{name}": "soundfx.CHANNEL_MODES" for _k, name in soundfx.CHANNEL_MODES if CHINESE.search(name)})
    out.update({f"color|{name}": "edit.MARKER_COLORS" for name, _hex in edit.MARKER_COLORS})
    from kiasecut.ui.docks import SIDE, TITLES
    out.update({f"tab|{TITLES[key]}": "the panels' tabs (docks.py)" for key in SIDE})
    from kiasecut import transitions
    for key, (name, _make) in transitions.BUILTINS.items():                 # the built-in transitions and their parameters
        out[f"transition|{name}"] = "transitions.BUILTINS"
        out.update({f"transition|{p['name']}": "transitions.BUILTINS" for p in transitions.builtin(key, lambda: "x")["params"]})
    return out


def wiki_texts():
    """{"demo|caption" or "diagram|word": where} of the offline wiki's demo pictures and drawn diagrams. (The long words are
    wikidata_en.py's, held to wikidata.py by tests/test_wiki.py.)"""
    from kiasecut import wikidata, wikidemo
    captions = [*wikidemo.CAPTIONS.values(), *(t[0] for demo in wikidemo.DEMOS.values() for t in demo.get("tiles", []))]
    out = {f"demo|{c}": "wikidemo.py" for c in captions if CHINESE.search(c)}
    for _w, _h, nodes, _links in wikidata.DIAGRAMS.values():
        words = [text for node in nodes.values() for text in [node[2], *(x for row in node[5] for x in row[1:3])]]
        out.update({f"diagram|{t}": "wikidata.DIAGRAMS" for t in words if CHINESE.search(t)})
    return out


def sound_and_asset_texts():
    """{text or "node|text": where} of the sound nodes' tables and of the built-in shapes and particle settings."""
    from kiasecut import assets, nodegraph as ng, soundnodes, soundnumbers
    texts = list(soundnodes.TITLES.values())
    for kind in soundnumbers.TYPES:
        for p in soundnumbers.SPECS.get(kind, []):
            texts += [p["label"], *p.get("choices", ())]
        texts += soundnumbers.OUTPUTS.get(kind, ())
    for node in [{"type": kind} for kind in ("in", "out", "merge", "ms_merge", "level")] + [{"type": "fx", "effect": "compressor"}]:
        texts += [label for label, _kind in soundnodes.inputs(node)]
    for kind in soundnodes.TITLES:                                          # (every node's outputs)
        if kind not in ("params", "frame") and kind not in soundnumbers.TYPES:
            texts += [label for label, _kind in soundnodes.outputs({"type": kind})]
    texts = [t for t in texts if t not in soundnumbers.MENU_NAMES]          # (numbered by "選項 {n}")
    texts += [a.name for a in assets.ASSETS if a.cat in ("shape", "particle")]
    out = {t: "sound nodes and assets" for t in texts if CHINESE.search(t)}
    out["sound|放大"] = "the sound node editor's button (放大 is a filter's zoom too)"
    for a in assets.ASSETS:
        if a.cat == "shape":
            d = ng.node_def({"type": ng.SOURCE, "kind": "shape", "asset": {"key": a.key}})
            words = [d.name, d.category, *(n for n, _closed in d.panels)]
            for p in d.params:
                words += [p.label, *p.items]
            out.update({f"node|{t}": a.key for t in words if t and CHINESE.search(t)})
    return out


def node_texts():
    """{"node|text" or "filter|text": where} of the picture nodes: the node filters, the nodes
    nodegraph.py makes itself (their definitions, titles and sockets) and the add menu."""
    from kiasecut import menugroups, nodegraph as ng, nodemenu
    out = {}

    def add(context, where, *texts):
        for text in texts:
            if text and CHINESE.search(text):
                out.setdefault(f"{context}|{text}", where)

    def definition(d, context):
        add(context, d.ref, d.name, d.category, d.description, d.src_label, d.out_label, *(name for name, _closed in d.panels),
            *(label for _n, label in d.inputs), *(label for _n, label in d.outputs),
            *(said for rows in getattr(d, "labels", {}).values() for _c, said in rows))       # (@label: what a socket is called in a mode)
        for p in d.params:
            add(context, d.ref, p.label, *p.items)
        menus = [p.items for p in d.params if p.items]
        add(context, d.ref, *(title for items in menus for title, _group in menugroups.of(items) or ()))

    files = glob.glob(os.path.join(fx.PKG, "nodes", "*.glsl"))
    refs = set(fx.builtin_refs(nodes=True)) | {fx.BUILTIN + "nodes/" + os.path.basename(f)[:-5] for f in files}
    for ref in sorted(refs - set(fx.builtin_refs())):
        definition(fx.get(ref), "nodes")
    made = [{"type": ng.SOURCE, "kind": "text"}] + [{"type": ng.SOURCE, "kind": "vector", "op": op} for op, _n in ng.VECOPS]
    made += [{"type": ng.SOURCE, "kind": kind} for kind in ng.SOUND_PICTURES]
    for node in made:
        definition(ng.node_def(node), "node")
        for p in ng.node_place_params(node):
            add("node", "a node's placement", p.label, *p.items)
        add("node", "nodegraph.title", ng.title(node))
    plain = [{"type": t} for t in (ng.OUTPUT, ng.VIEWER, ng.REROUTE, ng.SOUND_LEVEL, ng.SOUND_SOURCE, ng.PARAMS, ng.INPUT,
                                   ng.STRING, ng.FONT, ng.FRAME, "groupin", "groupout")]
    plain += [{"type": ng.SOURCE, "kind": kind} for kind in ("image", "video", "compound", "shape", "track")]
    for node in plain + made:
        add("node", "nodegraph.title", ng.title(node))
        if node in plain:
            add("node", "a node's sockets", *(label for _s, label in ng.sockets(node)), *(label for _o, label in ng.outputs(node)))
    add("node", "a text node's sockets", *(label for _s, label in ng.sockets(made[0])[:2]))
    add("node", "a node's paints", *(label for _p, _s, label in ng.ASSET_PAINTS), "群組")

    def menu(items):
        for item in items:
            if isinstance(item, tuple):
                add("node", "nodemenu.py", item[1])
                if item[0] == "menu":
                    menu(item[2])

    menu(nodemenu.ROOT + nodemenu.AFTER + nodemenu.PATH_ROOT + nodemenu.TEXT_ROOT)
    add("node", "nodegraph.MANUAL_TYPES", *(row[0] for row in ng.MANUAL_TYPES.values()))
    return out


def inspector_tables():
    """{"inspector|text" or "node|text": where} of the names the properties panel draws from tables."""
    from kiasecut import assets, lights, menugroups, textvars, viz
    from kiasecut.ui import inspector as ins
    texts = [r[1] for rows in ins.PARAMS.values() for r in rows] + [r[1] for r in ins.PLACE_ROWS]
    for table in (ins.ALIGN_NAMES, ins.VALIGN_NAMES, ins.STROKE_ALIGN_NAMES, ins.DASH_NAMES, ins.CASE_NAMES, ins.SCRIPT_NAMES, ins.BASED_NAMES, ins.SHAPE_NAMES, ins.CAP_NAMES, ins.JOIN_NAMES, ins.EASING_NAMES, ins.BLEND_NAMES,
                  (ins.PASS_THROUGH,), ins.MATTE_NAMES):
        texts += [name for name, _v in table]
    texts += [t for name, _k, tip in ins.BOX_NAMES for t in (name, tip)]
    texts += [tip for _k, tip in ins.Inspector.ALIGN_TIPS] + [r[0] for r in ins.Inspector.VIZ_ROWS.values()]
    texts += list(ins.Inspector.VIZ_TOGGLES.values()) + list(ins.ANCHOR_POINTS.values()) + ["位置"]   # (a pair of rows: Position)
    texts += [name for _k, name in viz.CHANNELS] + list(viz.PALETTES) + list(textvars.KINDS.values()) + list(lights.KINDS.values())
    out = {f"inspector|{t}": "a table (inspector.py)" for t in texts if CHINESE.search(t)}
    blend = [name for name, _v in ins.BLEND_NAMES]
    out.update({title: "the blend modes' groups" for title, _group in menugroups.of(blend) or () if CHINESE.search(title)})
    texts = [info[0] for info in assets.FIELD_INFO.values()] + list(assets.SECTIONS.values())
    texts += [name for info in assets.FIELD_INFO.values() if info[1] == "choice" for name, _v in info[2]]
    out.update({f"node|{t}": "assets.FIELD_INFO" for t in texts if CHINESE.search(t)})
    return out


def panel_tables():
    """Names kept in tables of the interface and of nodegraph that the effects panel shows."""
    from kiasecut import lfo, menugroups, nodegraph
    from kiasecut.ui.curve_editor import PRESETS
    from kiasecut.ui.inspector import MASK_NAMES, PARAMS
    from kiasecut.ui.timeline import ALL_SWITCHES, TRACK_SWITCHES
    masks = [name for name, _kind in MASK_NAMES] + [r[1] for r in PARAMS["mask"]]
    out = {f"mask|{t}": "a mask's rows (inspector)" for t in masks if CHINESE.search(t)}
    texts = [label for _id, label in nodegraph.SHAPES] + list(nodegraph.SOUND_PICTURE_NAMES.values())
    texts += [name for name, _curve in PRESETS]                          # (a curve parameter's buttons)
    texts += [name for _k, name in lfo.WAVES]                            # (an LFO's description)
    texts += [t for row in TRACK_SWITCHES for t in row[1:]]              # (a track header's menu)
    texts += [t for pair in ALL_SWITCHES.values() for t in pair if t]
    # (the groups of the filters' long menus; those of the nodes' come with the nodes)
    menus = [p.items for ref in fx.builtin_refs() for p in fx.get(ref).params if p.items]
    texts += [title for items in menus for title, _group in menugroups.of(items) or ()]
    out.update({text: "a table" for text in texts if CHINESE.search(text)})
    return out


def filter_texts():
    """{"filter|text" (or "fxname|text", a filter's name): the filter} of the built-in filters (the plain translation will do)."""
    out = {}
    for ref in [fx.GRAPH, *fx.builtin_refs()]:
        d = fx.get(ref)
        texts = [d.name, d.category, d.description, *(name for name, _closed in d.panels), d.src_label, d.out_label,
                 *(label for _n, label in d.inputs), *(label for _n, label in d.outputs)]
        for p in d.params:
            texts += [p.label, *p.items]
        for text in texts:
            if text and CHINESE.search(text):
                out.setdefault(f"filter|{text}", ref)
        if CHINESE.search(d.name) or any(f"fxname|{d.name}" in i18n.catalog(c) for c in i18n.LANGUAGES):     # (an English name renamed in English)
            out.setdefault(f"fxname|{d.name}", ref)       # (fx.words: a name's own translation, when its word means another thing elsewhere)
    return out


def wanted():
    return {**undo_texts(), **table_texts(), **code_texts()}


def problems(code):
    """(missing, unused, wrong placeholders) of a language, each a sorted list of keys."""
    need, have = wanted(), i18n.catalog(code)
    # (a "context|text" with no translation of its own may use the plain text's)
    def found(key):
        """The key of have that answers a wanted key, or None."""
        mark = CONTEXT.match(key)
        context, text = (mark.group()[:-1], key[mark.end():]) if mark else ("", key)
        tries = [key] + ([f"filter|{text}"] if context == "nodes" else []) + [text]
        return next((k for k in tries if k in have), None)

    used = {found(k) for k in need}
    missing = [k for k in need if found(k) is None]
    unused = [k for k in have if k not in used]
    wrong = [k for k, v in have.items()
             if sorted(PLACEHOLDER.findall(CONTEXT.sub("", k))) != sorted(PLACEHOLDER.findall(v))]
    # (a lone & - Qt's menus, buttons and ticks take it for a letter key's mark and do not show it; write "and")
    wrong += [k for k, v in have.items() if "& " in v and "&" not in k]
    return sorted(missing), sorted(unused), sorted(wrong)


def repeated(code):
    """Keys written twice in a language's files (the later one wins without a word)."""
    seen, out = set(), []
    for path in sorted(glob.glob(os.path.join(ROOT, "kiasecut", f"i18n_{code}*.py"))):
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for key in node.keys:
                    if key.value in seen:
                        out.append(key.value)
                    seen.add(key.value)
    return sorted(out)


def hidden_tr():
    """Functions that call tr() and also have a variable of that name (a track is often tr):
    in them the call would not reach the translation. -> ["file:line function"]."""
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, "kiasecut", "**", "*.py"), recursive=True)):
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        if "i18n import" not in source:
            continue
        stack = [symtable.symtable(source, path, "exec")]
        while stack:
            table = stack.pop()
            stack += table.get_children()
            if table.get_type() == "function" and "tr" in table.get_identifiers():
                name = table.lookup("tr")
                if (name.is_local() or name.is_free()) and any(
                        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "tr"
                        for f in ast.walk(ast.parse(source))
                        if isinstance(f, (ast.FunctionDef, ast.Lambda)) and f.lineno == table.get_lineno()
                        for n in ast.walk(f)):
                    out.append(f"{os.path.relpath(path, ROOT)}:{table.get_lineno()} {table.get_name()}")
    return out


def main(argv):
    bad = False
    where = wanted()
    for code in argv or [c for c in i18n.LANGUAGES if c != i18n.SOURCE]:
        missing, unused, wrong = problems(code)
        print(f"{code}: {len(where) - len(missing)} of {len(where)} translated")
        for title, keys in (("missing", missing), ("unused", unused), ("wrong placeholders or a bare &", wrong), ("written twice", repeated(code))):
            for key in keys:
                print(f"  {title}: {key!r}" + (f"  ({where[key]})" if key in where else ""))
            bad = bad or bool(keys)
    for where_hidden in hidden_tr():
        print(f"a variable named tr hides tr(): {where_hidden}")
        bad = True
    return 1 if bad else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
