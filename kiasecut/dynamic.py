"""Filters whose sockets and choices come from the node's own data (a filter file saying `// @dynamic name`): Blender's Menu
Switch has as many options as its user gave it, each with a name of its own, which a fixed .glsl header cannot say. The node
keeps node["items"] = [{"sock": socket name, "name": label}]; fx.for_node() asks generate() for the filter text of those.

The first item is always on the socket "src" (the main picture of any filter node); the others are "i<number>", a number
never used again by that node, so a link stays with its item whatever is added, removed or put in another order."""
import re

DEFAULT_NAMES = ("選項 1", "選項 2", "選項 3")
NUMBERED = ("index_switch", "stats", "str_join", "list_make")           # (their inputs are only numbered: two to start with, no names of the user's)
STATS = ("總和", "平均", "最大", "最小", "中位數")
STATS_MAX = 32                                             # (as many inputs as the shader of a 多輸入統計 holds)


def clean(name):
    """A name the filter header can carry: no | (the choices' separator) and no quotes or line breaks."""
    return re.sub(r'[|"\'\\\r\n]', "", str(name)).strip() or "選項"


def default_items(kind):
    names = DEFAULT_NAMES[:2] if kind in NUMBERED else DEFAULT_NAMES
    return [{"sock": "src" if i == 0 else f"i{i + 1}", "name": n} for i, n in enumerate(names)]


def renamable(kind):
    """Whether the user names the items (a Menu Switch's options) or they are only numbered (an Index Switch's)."""
    return kind not in NUMBERED


def items_of(node, kind):
    """The items of a node (the default ones for a node made before it had any)."""
    got = node.get("items")
    return [(it["sock"], it["name"]) for it in got] if got else [(it["sock"], it["name"]) for it in default_items(kind)]


def unique(names):
    out, seen = [], set()
    for n in map(clean, names):
        base, k = n, 1
        while n in seen:
            k += 1
            n = f"{base} {k}"
        seen.add(n)
        out.append(n)
    return out


def generate(kind, items):
    """The text of the filter `kind` for items [(socket, name)]."""
    return GENERATORS[kind](items)


def selected_output(sock):
    """The name of the output of a Menu Switch that says whether the option on socket `sock` is the chosen one."""
    return f"sel_{sock}"


def menu_switch(items):
    names = unique(n for _s, n in items)
    head = ["// @filter 選單切換",
            "// @category 轉換器",
            "// @description 節點用：照 Blender 的「選單切換」節點（Menu Switch）：用選單選一張圖輸出，沒被選到的圖不會被運算；每個選項還有一個輸出，被選到時是 1（白），否則是 0（黑）。選項自己加（把線拉到最下面的空插槽）、改名（在選項上按右鍵）、刪除；選單可以在效果面板做成參數，一次切換整個效果",
            "// @dynamic menu_switch",
            f'// @source "{names[0]}"']
    head += [f'// @input {s} "{n}"' for (s, _), n in zip(items[1:], names[1:])]
    head += ['// @output result "輸出"']                                           # (Blender: the chosen picture, then a boolean for every option)
    head += [f'// @output {selected_output(s)} "{n}"' for (s, _), n in zip(items, names)]
    head += [f'// @param choice menu "{names[0]}" "{"|".join(names)}" "選單"']
    head += [f"// @use {s} choice == {n}" for (s, _), n in zip(items, names)]
    body = ["", "vec4 effect(vec2 uv) {",
            "    if (output_index > 0) return vec4(vec3(choice == output_index - 1 ? 1.0 : 0.0), 1.0);",
            "    switch (choice) {"]
    body += [f"    case {k}: return {'src(uv)' if s == 'src' else f'input_{s}(uv)'};" for k, (s, _) in enumerate(items)]
    body += ["    }", "    return vec4(0.0);", "}", ""]
    return "\n".join(head + body)


def index_switch(items):
    """Blender's Index Switch: the index (a whole number) says which input comes out, the inputs are numbered 0, 1, 2 ...;
    an index with no input gives nothing."""
    head = ["// @filter 索引切換",
            "// @category 轉換器",
            "// @description 節點用：照 Blender 的「索引切換」節點（Index Switch）：用索引（整數）選第幾張圖輸出，從 0 開始；索引超出範圍就什麼都不輸出。沒被選到的圖不會被運算。輸入自己加（把線拉到最下面的空插槽）、刪除（在輸入上按右鍵）。索引可以接一個數字，也可以在效果面板做成參數",
            "// @dynamic index_switch",
            '// @source "0"']
    head += [f'// @input {s} "{k}"' for k, (s, _) in enumerate(items) if k]
    head += ['// @socket out - image "輸出"']                                    # (it hands on whatever is linked in: not only a picture)
    head += ['// @param index int 0 0 1000 "索引"']
    head += [f"// @use {s} index == {k}" for k, (s, _) in enumerate(items)]
    body = ["", "vec4 effect(vec2 uv) {", "    switch (index) {"]
    body += [f"    case {k}: return {'src(uv)' if s == 'src' else f'input_{s}(uv)'};" for k, (s, _) in enumerate(items)]
    body += ["    }", "    return vec4(0.0);", "}", ""]
    return "\n".join(head + body)


def stats(items):
    """多輸入統計: the sum, average, largest, smallest or median of the inputs that have something linked in, at every pixel."""
    items = items[:STATS_MAX]
    head = ["// @filter 多輸入統計",
            "// @category 轉換器",
            "// @description 節點用：把接進來的幾個數值算出總和、平均、最大、最小或中位數；沒接線的輸入不算。接圖的話每個像素各算各的（讀明度）。輸入自己加（把線拉到最下面的空插槽）、刪除（在輸入上按右鍵）",
            "// @dynamic stats",
            '// @source "數值 1"']
    head += [f'// @input {s} "數值 {k + 1}"' for k, (s, _) in enumerate(items) if k]
    head += [f'// @param how menu {STATS[0]} "{"|".join(STATS)}" "方式"', "// @socket in - float"]
    head += [f"// @socket in {s} float" for k, (s, _) in enumerate(items) if k]
    head += ["// @socket out - float"]
    n = len(items)
    body = ["", "// KiaseCut's own. values.py has the same on the CPU (stats): keep the two alike.", "// SPDX-License-Identifier: GPL-3.0-or-later", "",
            "float bright(vec4 c) { return dot(c.rgb, vec3(0.2126, 0.7152, 0.0722)); }", "",
            "vec4 effect(vec2 uv) {", f"    float v[{n}];", "    int n = 0;"]
    for s, _ in items:
        has, read = ("has_src()", "src(uv)") if s == "src" else (f"has_input_{s}()", f"input_{s}(uv)")
        body.append(f"    if ({has}) {{ v[n] = bright({read}); n++; }}")
    body += ["    if (n == 0) return vec4(0.0, 0.0, 0.0, 1.0);",
             "    float r = v[0];",
             "    if (how == 0 || how == 1) { for (int i = 1; i < n; i++) r += v[i]; if (how == 1) r /= float(n); }",
             "    else if (how == 2) { for (int i = 1; i < n; i++) r = max(r, v[i]); }",
             "    else if (how == 3) { for (int i = 1; i < n; i++) r = min(r, v[i]); }",
             "    else {                                                           // the median: sorted, the middle one (of two: between them)",
             "        for (int i = 1; i < n; i++) {",
             "            float x = v[i];",
             "            int j = i - 1;",
             f"            for (int k = 0; k < {n} && j >= 0 && v[j] > x; k++) {{ v[j + 1] = v[j]; j--; }}",
             "            v[j + 1] = x;",
             "        }",
             "        int m = n / 2;",
             "        r = (n - m * 2 == 1) ? v[m] : (v[m - 1] + v[m]) * 0.5;",
             "    }",
             "    return vec4(vec3(r), 1.0);", "}", ""]
    return "\n".join(head + body)


GENERATORS = {"menu_switch": menu_switch, "index_switch": index_switch, "stats": stats}
