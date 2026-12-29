"""VFX Node trees: node groups as data-blocks (Blender's node-group ID and Make Single User). See design/vfx-node-datablock.md.

A VFX Node of the group form is a record of proj["vfx_nodes"]:

    {"id", "name", "group": True, "graph": {nodes, links} (tree-local ids), "sources", "params": {"<local>.<p>": v},
     "inputs": [{name, label, to: [[member, socket]]}], "outputs": [{name, label, from: member, out}],
     "path": whether it was made in a 路徑效果}

A group node of a graph that says node["vfx"] = id is an instance of it. For the evaluator and the editor an instance
stays expanded in its graph, as a group always was (members tagged node["group"], ids "<group>/<local>" when the instance
was made from the tree, params "<member>.<p>" in the effect's params): that expansion is a cache of the tree. This module
reads an instance back (extract), writes the tree into an instance (materialise), keeps every instance of a tree alike after
an edit (sync) and turns the groups of old projects into trees (convert)."""
import copy

from . import fx, nodegraph as ng
from .i18n import tr

PARAM = ng.PARAM


def trees(proj):
    return proj.setdefault("vfx_nodes", {})


def is_tree(m):
    return bool(m) and bool(m.get("group"))


def tree_of(proj, vid):
    m = (proj.get("vfx_nodes") or {}).get(vid)
    return m if is_tree(m) else None


def is_path(m):
    """Whether VFX Node m is one of 路徑效果 (fx.PATHFX): its graph is a path graph, or it is a group made in one."""
    return bool(m) and (bool(m.get("path")) or ng.is_path_graph(m.get("graph")))


def filter_of(m):
    """The filter of the effects that use VFX Node m."""
    return fx.PATHFX if is_path(m) else fx.GRAPH


def works_in(proj, vid, graph):
    """Whether a group node of tree vid can work in graph, a node effect's or a 路徑效果's. Path nodes work in both (in a picture graph
    they draw their outlines); a picture's nodes do not in a path graph, and a group that holds the 輸入 only does where it was made:
    in the other kind the 輸入 gives something else."""
    path = ng.is_path_graph(graph)
    if is_path(tree_of(proj, vid)) == path:
        return True
    exp = expand(proj, vid)
    if exp is None or any(n["type"] == ng.INPUT for n in exp["nodes"].values()):
        return False
    return not path or all(_works_on_paths(n) for n in exp["nodes"].values())


def _works_on_paths(node):
    """Whether a 路徑效果 offers this node (nodemenu.PATH_ROOT)."""
    global _path_refs
    if node["type"] == ng.FILTER:
        if _path_refs is None:
            from . import nodemenu
            _path_refs = frozenset(nodemenu.placed(nodemenu.PATH_ROOT)) | {ng.LOOP_IN, ng.LOOP_OUT}
        return node["ref"] in _path_refs
    if node["type"] == ng.SOURCE:
        return ng.is_vecop(node) or ng.is_text(node) or ng.is_asset(node) or node.get("kind") == "image" and bool(node.get("svg"))
    return True


_path_refs = None                                            # the filters among a 路徑效果's nodes, once asked for


def is_bound(node):
    return node.get("type") == ng.GROUP and bool(node.get("vfx"))


def bound_ids(graph):
    return [i for i, n in graph["nodes"].items() if is_bound(n)]


# -- which nodes belong to a group -------------------------------------------------------------------------------------
def _under(nodes, nid, gid):
    seen = set()
    cur = nodes[nid].get("group")
    while cur and cur not in seen:
        if cur == gid:
            return True
        seen.add(cur)
        cur = (nodes.get(cur) or {}).get("group")
    return False


def descendants(graph, gid):
    """Every node inside group gid, at any depth."""
    nodes = graph["nodes"]
    return [i for i in nodes if i != gid and _under(nodes, i, gid)]


def own(graph, gid):
    """The nodes the tree of group gid holds itself: its members, but not what is inside a bound group among them."""
    nodes = graph["nodes"]
    out = []
    for i in descendants(graph, gid):
        cur, ok = nodes[i].get("group"), True
        while cur and cur != gid:
            if is_bound(nodes[cur]):
                ok = False
                break
            cur = nodes[cur].get("group")
        if ok:
            out.append(i)
    return out


def depth(graph, nid):
    n, cur, seen = 0, graph["nodes"][nid].get("group"), set()
    while cur and cur not in seen:
        seen.add(cur)
        n += 1
        cur = (graph["nodes"].get(cur) or {}).get("group")
    return n


def _locals(ids, pref):
    """{node id: tree-local id}: the group's prefix taken off (an instance made before ids had one: as it is), unique."""
    out, used = {}, set()
    for i in ids:
        l = i[len(pref):] if i.startswith(pref) else i
        while l in used:
            l += "_"
        used.add(l)
        out[i] = l
    return out


def _deep_locals(graph, gid):
    """{id: local id of the tree of gid, with its nested trees' members as "<group>/<local>"} of every node inside gid."""
    ids = own(graph, gid)
    loc = _locals(ids, gid + "/")
    for h in [i for i in ids if is_bound(graph["nodes"][i])]:
        for i, l in _deep_locals(graph, h).items():
            loc[i] = loc[h] + "/" + l
    return loc


def iface_keys(rec):
    """The parameters of members a group input feeds ("<local>.<p>"): each instance keeps its own value of them."""
    out = set()
    for i in rec.get("inputs") or []:
        for m, s in i.get("to") or []:
            if s.startswith(PARAM):
                out.add(f"{m}.{s[len(PARAM):]}")
    return out


def iface_expanded(proj, vid, seen=()):
    rec = tree_of(proj, vid)
    if rec is None or vid in seen:
        return set()
    out = set(iface_keys(rec))
    for h, n in rec["graph"]["nodes"].items():
        if is_bound(n):
            out |= {f"{h}/{k}" for k in iface_expanded(proj, n["vfx"], seen + (vid,))}
    return out


def would_cycle(proj, host, vid, seen=()):
    """Whether tree `vid` contains tree `host` (or is it): putting vid into host would make a tree hold itself."""
    if host == vid:
        return True
    rec = tree_of(proj, vid)
    if rec is None or vid in seen:
        return False
    return any(would_cycle(proj, host, n["vfx"], seen + (vid,)) for n in rec["graph"]["nodes"].values() if is_bound(n))


# -- instance -> tree ---------------------------------------------------------------------------------------------------
def extract(proj, owner, params, gid):
    """Instance gid of owner["graph"] read back as a tree: {"graph", "sources", "params", "inputs", "outputs", "iface"} (params
    without the interface values, which are in "iface"), or None when it holds a PARAMS / VIEWER node."""
    graph = owner["graph"]
    nodes = graph["nodes"]
    node = nodes[gid]
    ids = own(graph, gid)
    if any(nodes[i]["type"] in (ng.PARAMS, ng.VIEWER) for i in ids):
        return None
    loc = _locals(ids, gid + "/")
    tn = {}
    for i in ids:
        n = copy.deepcopy(nodes[i])
        t = n.get("group")
        if t == gid or t not in loc:
            n.pop("group", None)
        else:
            n["group"] = loc[t]
        if n["type"] == ng.GROUP:
            if n.get("vfx"):
                n["inputs"] = [{"name": x["name"], "label": x.get("label", x["name"])} for x in n.get("inputs") or []]
                n["outputs"] = [{"name": x["name"], "label": x.get("label", x["name"])} for x in n.get("outputs") or []]
            else:
                n["inputs"] = [dict(copy.deepcopy(x), to=[[loc[m], s] for m, s in x.get("to") or [] if m in loc]) for x in n.get("inputs") or []]
                n["outputs"] = [dict(copy.deepcopy(o), **{"from": loc[o["from"]]}) for o in n.get("outputs") or [] if o.get("from") in loc]
        tn[loc[i]] = n
    links = [dict(copy.deepcopy(l), **{"from": loc[l["from"]], "to": loc[l["to"]]})
             for l in graph["links"] if l["from"] in loc and l["to"] in loc]
    sources = {loc[i]: copy.deepcopy(s) for i, s in (owner.get("sources") or {}).items() if i in loc}
    prm = {}
    for k, v in params.items():
        n, _, rest = k.partition(".")
        if n in loc:
            prm[f"{loc[n]}.{rest}"] = copy.deepcopy(v)
    inputs = [dict(copy.deepcopy(x), to=[[loc[m], s] for m, s in x.get("to") or [] if m in loc]) for x in node.get("inputs") or []]
    outputs = [dict(copy.deepcopy(o), **{"from": loc[o["from"]]}) for o in node.get("outputs") or [] if o.get("from") in loc]
    ex = {"graph": {"nodes": tn, "links": links}, "sources": sources, "inputs": inputs, "outputs": outputs}
    keys = iface_keys(ex)
    ex["params"] = {k: v for k, v in prm.items() if k not in keys}
    ex["iface"] = {k: v for k, v in prm.items() if k in keys}
    return ex


def _shared_params(rec):
    keys = iface_keys(rec)
    return {k: v for k, v in (rec.get("params") or {}).items() if k not in keys}


def same(rec, ex):
    mine = _shared_params(rec)
    return (rec["graph"] == ex["graph"] and (rec.get("sources") or {}) == ex["sources"] and rec.get("inputs") == ex["inputs"]
            and rec.get("outputs") == ex["outputs"] and all(mine[k] == v for k, v in ex["params"].items() if k in mine))


def _write(rec, ex):
    start = {k: v for k, v in (rec.get("params") or {}).items() if k in iface_keys(ex)}
    for k, v in ex["iface"].items():
        start.setdefault(k, v)
    rec["graph"], rec["sources"], rec["inputs"], rec["outputs"] = ex["graph"], ex["sources"], ex["inputs"], ex["outputs"]
    rec["params"] = {**ex["params"], **start}


def _stem(name):
    """name without the ".001" unique_name gives."""
    stem, dot, num = name.rpartition(".")
    return stem if dot and num.isdigit() and len(num) == 3 else name


def _free_name(proj, name):
    """name while no VFX Node has it, else unique_name."""
    return unique_name(proj, name) if any(m.get("name") == name for m in trees(proj).values()) else name


def unique_name(proj, name):
    """name with Blender's ".001" counted up until nobody has it."""
    taken = {m.get("name") for m in (proj.get("vfx_nodes") or {}).values()}
    base, n = _stem(name), 1
    while f"{base}.{n:03d}" in taken:
        n += 1
    return f"{base}.{n:03d}"


def new_id(proj, want=None):
    from . import project
    ids = trees(proj)
    if want and want not in ids:
        return want
    return project.new_vfx_id(proj)


def _new_tree(proj, vid, name, graph):
    """An empty tree vid for a group of graph."""
    rec = trees(proj)[vid] = {"id": vid, "name": name, "group": True, "path": ng.is_path_graph(graph)}
    return rec


def bind(proj, owner, params, gid, name=None, want=None):
    """Group node gid becomes an instance of a new tree made of it (the members stay as they are). Returns the tree's id, or None
    when it cannot (it holds a PARAMS or VIEWER node: it stays a group of its own)."""
    node = owner["graph"]["nodes"][gid]
    ex = extract(proj, owner, params, gid)
    if ex is None:
        return None
    vid = new_id(proj, want)
    rec = _new_tree(proj, vid, name or node.get("label") or tr("群組", "name"), owner["graph"])
    _write(rec, ex)
    node["vfx"] = vid
    return vid


def copy_tree(proj, vid):
    """A deep copy of tree vid as a tree of its own (nested trees stay shared). Returns the new id."""
    rec = tree_of(proj, vid)
    new = new_id(proj)
    trees(proj)[new] = dict(copy.deepcopy(rec), id=new, name=unique_name(proj, rec["name"]))
    if rec.get("folder"):
        trees(proj)[new]["folder"] = rec["folder"]
    return new


# -- tree -> instance ---------------------------------------------------------------------------------------------------
def _put(nodes, links, sources, paramsets, exp, pref, gid, olds=None, keep=()):
    """exp (an expansion, see expand) written under prefix pref into the containers; returns (inputs, outputs) of the group
    node. olds: for each of the paramsets the instance's own values of the keys in keep, which stay."""
    for l, n in exp["nodes"].items():
        n = copy.deepcopy(n)
        n["group"] = pref + n["group"] if n.get("group") else gid
        if n["type"] == ng.GROUP:
            n["inputs"] = [dict(x, to=[[pref + m, s] for m, s in x.get("to") or []]) for x in n.get("inputs") or []]
            n["outputs"] = [dict(o, **{"from": pref + o["from"]}) for o in n.get("outputs") or [] if "from" in o]
        nodes[pref + l] = n
    for l in exp["links"]:
        links.append(dict(copy.deepcopy(l), **{"from": pref + l["from"], "to": pref + l["to"]}))
    for l, s in exp["sources"].items():
        sources[pref + l] = copy.deepcopy(s)
    for j, ps in enumerate(paramsets):
        old = olds[j] if olds else {}
        for k, v in exp["params"].items():
            n, _, rest = k.partition(".")
            ps[f"{pref}{n}.{rest}"] = copy.deepcopy(old[k] if k in keep and k in old else v)
    return ([dict(x, to=[[pref + m, s] for m, s in x.get("to") or []]) for x in copy.deepcopy(exp["inputs"])],
            [dict(o, **{"from": pref + o["from"]}) for o in copy.deepcopy(exp["outputs"])])


def expand(proj, vid, seen=()):
    """Tree vid with its nested trees written into it ("<group>/<local>"): {"nodes", "links", "sources", "params", "inputs",
    "outputs"} - what an instance holds (None for a tree that is not there). A tree inside itself is cut."""
    rec = tree_of(proj, vid)
    if rec is None:
        return None
    nodes = copy.deepcopy(rec["graph"]["nodes"])
    links = copy.deepcopy(rec["graph"]["links"])
    sources = copy.deepcopy(rec.get("sources") or {})
    prm = copy.deepcopy(rec.get("params") or {})
    for h, n in list(nodes.items()):
        if not is_bound(n):
            continue
        sub = None if n["vfx"] in seen + (vid,) else expand(proj, n["vfx"], seen + (vid,))
        if sub is None:
            n.pop("vfx")                                     # (missing, or the tree would hold itself)
            n["inputs"], n["outputs"] = [], []
            continue
        n["inputs"], n["outputs"] = _put(nodes, links, sources, [prm], sub, h + "/", h)
    return {"nodes": nodes, "links": links, "sources": sources, "params": prm,
            "inputs": copy.deepcopy(rec.get("inputs") or []), "outputs": copy.deepcopy(rec.get("outputs") or [])}


def _remove(owner, paramsets, ids):
    graph = owner["graph"]
    gone = set(ids)
    for i in gone:
        graph["nodes"].pop(i, None)
        (owner.get("sources") or {}).pop(i, None)
    graph["links"] = [l for l in graph["links"] if l["from"] not in gone and l["to"] not in gone]
    for ps in paramsets:
        for k in [k for k in ps if k.partition(".")[0] in gone]:
            del ps[k]


def materialise(proj, owner, paramsets, gid, ivals=None):
    """Write tree node["vfx"] into instance gid of owner["graph"]: its members are replaced (each use keeps the values of the
    interface parameters it had; ivals: those a saved project kept on the node)."""
    graph = owner["graph"]
    node = graph["nodes"][gid]
    exp = expand(proj, node["vfx"])
    if exp is None:
        node.pop("vfx", None)
        return False
    loc = _deep_locals(graph, gid)
    olds = []
    for ps in paramsets:                                     # (what each use had)
        old = dict(ivals or {})
        for k, v in ps.items():
            n, _, rest = k.partition(".")
            if n in loc:
                old[f"{loc[n]}.{rest}"] = v
        olds.append(old)
    _remove(owner, paramsets, descendants(graph, gid))
    sources = owner.setdefault("sources", {})
    node["inputs"], node["outputs"] = _put(graph["nodes"], graph["links"], sources, paramsets, exp, gid + "/", gid, olds,
                                           iface_expanded(proj, node["vfx"]))
    if not sources:
        owner.pop("sources")
    names = {x["name"] for x in node["inputs"]}, {o["name"] for o in node["outputs"]}
    graph["links"] = [l for l in graph["links"] if not ((l["to"] == gid and l["socket"] not in names[0]) or
                                                        (l["from"] == gid and (l.get("out") or "") not in names[1]))]
    pref = gid + "/"
    for ps in paramsets:                                    # (what the tree has no value for starts at the default)
        for k, v in ng.default_params({"nodes": {i: n for i, n in graph["nodes"].items() if i.startswith(pref)}}).items():
            ps.setdefault(k, v)
    return True


def _holders(proj):
    """[(owner, [params of each use])] of every graph an instance can be in: node effects of clips, and VFX Nodes of the effect form."""
    from . import project
    out = []
    uses = project.vfx_uses(proj)
    for vid, m in (proj.get("vfx_nodes") or {}).items():
        if not is_tree(m) and m.get("graph"):
            out.append((m, [e["params"] for _c, e in uses.get(vid, ())] or [m.setdefault("params", {})]))
    for c in project.all_clips(proj):
        for e in c.get("effects") or ():
            if e.get("graph") and not e.get("vfx"):
                out.append((e, [e.setdefault("params", {})]))
    return out


def _tops(graph):
    return [i for i in bound_ids(graph) if not any(is_bound(graph["nodes"][g]) for g in _ancestors(graph, i))]


def _ancestors(graph, nid):
    out, cur = [], graph["nodes"][nid].get("group")
    while cur and cur in graph["nodes"] and cur not in out:
        out.append(cur)
        cur = graph["nodes"][cur].get("group")
    return out


def sync(proj, touched):
    """After an edit: the tree behind every instance in the effects touched is brought up to date, and every other instance of it."""
    if not any(e.get("graph") and bound_ids(e["graph"]) for e in touched):
        return
    changed, protect = set(), set()
    seen = set()
    for e in touched:
        if not e.get("graph") or id(e["graph"]) in seen:
            continue
        seen.add(id(e["graph"]))
        graph = e["graph"]
        owner, paramsets = e, [e["params"]]
        m = (proj.get("vfx_nodes") or {}).get(e.get("vfx"))
        if m is not None:
            owner = m
            from . import project
            paramsets = [u["params"] for _c, u in project.vfx_uses(proj).get(e["vfx"], ())] or [e["params"]]
            paramsets.sort(key=lambda p: p is not e["params"])
        by = {}
        for gid in sorted(bound_ids(graph), key=lambda i: -depth(graph, i)):         # (the deepest first)
            by.setdefault(graph["nodes"][gid]["vfx"], []).append(gid)
        for vid, gids in by.items():
            rec = tree_of(proj, vid)
            if rec is None:
                continue
            best = None
            for gid in gids:
                ex = extract(proj, owner, paramsets[0], gid)
                if ex is not None and not same(rec, ex):
                    best = (gid, ex)
                    break
            if best is None:
                continue
            _write(rec, best[1])
            changed.add(vid)
            protect.add((id(graph), best[0]))
            protect |= {(id(graph), a) for a in _ancestors(graph, best[0])}
    if changed:
        refresh(proj, changed, protect)


def refresh(proj, vids, protect=()):
    """Every instance of the trees vids, in every holder (but those protected: the ones just edited), written from the trees again."""
    for owner, paramsets in _holders(proj):
        graph = owner["graph"]
        for gid in sorted(bound_ids(graph), key=lambda i: depth(graph, i)):
            if gid in graph["nodes"] and graph["nodes"][gid].get("vfx") in vids and (id(graph), gid) not in protect:
                materialise(proj, owner, paramsets, gid)


# -- conversion, adoption, load and save ------------------------------------------------------------------------------
def convert(proj):
    """Every group of a graph that is none of a tree yet (saved before groups were VFX Nodes) becomes one, the deepest first."""
    done = 0
    for owner, paramsets in _holders(proj):
        graph = owner["graph"]
        for gid in sorted([i for i, n in graph["nodes"].items() if n.get("type") == ng.GROUP and not n.get("vfx")],
                          key=lambda i: -depth(graph, i)):
            if bind(proj, owner, paramsets[0], gid) is not None:
                done += 1
    return done


def adopt(proj, owner, paramsets, gid):
    """Instance gid, which came with its members (a preset, a pasted clip), meets this project's trees: the tree it points at is
    there and the same (nothing to do), is not there (made, with that id when free), or is another one (the tree made of another
    such instance before, else one of its own). A tree that is there but without members: written into the instance."""
    graph = owner["graph"]
    node = graph["nodes"][gid]
    rec = tree_of(proj, node["vfx"])
    if not descendants(graph, gid):
        if rec is None:
            node.pop("vfx", None)
        else:
            materialise(proj, owner, paramsets, gid, node.pop("ivals", None))
        return
    for h in own(graph, gid):                                # (those inside first: the tree made of this one says which they are here)
        if is_bound(graph["nodes"][h]) and descendants(graph, h):
            adopt(proj, owner, paramsets, h)
    ex = extract(proj, owner, paramsets[0], gid)
    if ex is None:
        node.pop("vfx", None)
    elif rec is None or not same(rec, ex):
        name = node.get("label") or (rec["name"] if rec else tr("群組", "name"))
        vid = next((v for v, m in trees(proj).items() if is_tree(m) and same(m, ex) and _stem(m["name"]) == _stem(name)), None)
        if vid is None:
            vid = new_id(proj, node["vfx"])                  # (the id when it is free)
            _write(_new_tree(proj, vid, _free_name(proj, name), graph), ex)
        node["vfx"] = vid


def settle(proj):
    """After loading: old groups become trees, every instance meets its tree (outermost first: nested ones come with it)."""
    convert(proj)
    for owner, paramsets in _holders(proj):
        graph = owner["graph"]
        for gid in sorted(bound_ids(graph), key=lambda i: depth(graph, i)):
            if gid in graph["nodes"] and is_bound(graph["nodes"][gid]):
                adopt(proj, owner, paramsets, gid)


def mark_path_trees(proj):
    """Loading a project: a tree that does not say which kind it is (made by a program from before they did) and is used in 路徑效果
    alone was made in one."""
    untold = {vid for vid, m in trees(proj).items() if is_tree(m) and "path" not in m}
    if not untold:
        return
    inside = {True: set(), False: set()}
    for owner, _ps in _holders(proj):
        nodes = owner["graph"]["nodes"]
        inside[ng.is_path_graph(owner["graph"])] |= {nodes[i]["vfx"] for i in bound_ids(owner["graph"])}
    for vid in untold:
        trees(proj)[vid]["path"] = vid in inside[True] - inside[False]


def stripped(proj, e):
    """Effect e as stored: the members of its instances left out (the tree has them), the interface values on the node."""
    graph = e.get("graph")
    if not graph or e.get("vfx") or not any(is_bound(n) for n in graph["nodes"].values()):
        return e
    nodes = {i: dict(n) for i, n in graph["nodes"].items()}
    g2 = {**graph, "nodes": nodes}
    params, sources = dict(e.get("params") or {}), dict(e.get("sources") or {})
    gone = set()
    for gid in _tops(graph):
        node = nodes[gid]
        loc = _deep_locals(graph, gid)
        keys = iface_expanded(proj, node["vfx"])
        vals = {}
        for k in [k for k in params if k.partition(".")[0] in loc]:
            n, _, rest = k.partition(".")
            if f"{loc[n]}.{rest}" in keys:
                vals[f"{loc[n]}.{rest}"] = params[k]
        node.pop("inputs", None)
        node["inputs"] = [{"name": x["name"], "label": x.get("label", x["name"])} for x in graph["nodes"][gid].get("inputs") or []]
        node["outputs"] = [{"name": x["name"], "label": x.get("label", x["name"])} for x in graph["nodes"][gid].get("outputs") or []]
        if vals:
            node["ivals"] = vals
        gone |= set(descendants(graph, gid))
    for i in gone:
        nodes.pop(i, None)
        sources.pop(i, None)
    for k in [k for k in params if k.partition(".")[0] in gone]:
        del params[k]
    g2["links"] = [l for l in graph["links"] if l["from"] not in gone and l["to"] not in gone]
    out = dict(e, graph=g2, params=params)
    if sources:
        out["sources"] = sources
    else:
        out.pop("sources", None)
    return out


def load_all(proj):
    """link(): materialise every instance whose members a saved project left out (and meet the trees of those that came with them)."""
    settle(proj)


def users(proj):
    """{tree id: how many group nodes point at it} (a group node in a VFX Node of the effect form counts once per use of it)."""
    from . import project
    out = {}
    uses = project.vfx_uses(proj)
    for vid, m in (proj.get("vfx_nodes") or {}).items():
        if m.get("graph") and not is_tree(m):
            k = max(1, len(uses.get(vid, ())))
        elif is_tree(m):
            k = 1
        else:
            continue
        for i in _tops(m["graph"]):
            v = m["graph"]["nodes"][i]["vfx"]
            out[v] = out.get(v, 0) + k
    for c in project.all_clips(proj):
        for e in c.get("effects") or ():
            if e.get("graph") and not e.get("vfx"):
                for i in _tops(e["graph"]):
                    v = e["graph"]["nodes"][i]["vfx"]
                    out[v] = out.get(v, 0) + 1
    return out


# -- copying -------------------------------------------------------------------------------------------------------------
def instance_values(proj, e, gid):
    """What instance gid (a group node of a VFX Node) has as its own: the values of its interface parameters, by tree-local key."""
    node = e["graph"]["nodes"].get(gid)
    if node is None or not is_bound(node):
        return None
    keys = iface_expanded(proj, node["vfx"])
    loc = _deep_locals(e["graph"], gid)
    vals = {}
    for k, v in e["params"].items():
        n, _, rest = k.partition(".")
        if n in loc and f"{loc[n]}.{rest}" in keys:
            vals[f"{loc[n]}.{rest}"] = copy.deepcopy(v)
    return vals


def pack(proj, e, ids):
    """nodegraph.pack of ids of effect e's graph, with the trees the group nodes among them point at (all they hold too) and the
    values of their own the instances have."""
    g = e["graph"]
    data = ng.pack(g, ids, e["params"], e.get("sources"))
    todo = [n["vfx"] for n in data["nodes"].values() if is_bound(n)]
    if todo:
        data["trees"], data["values"] = {}, {}
        while todo:
            vid = todo.pop()
            rec = tree_of(proj, vid)
            if rec is not None and vid not in data["trees"]:
                data["trees"][vid] = copy.deepcopy(rec)
                todo += [n["vfx"] for n in rec["graph"]["nodes"].values() if is_bound(n)]
        for i in data["nodes"]:
            vals = instance_values(proj, e, i)
            if vals:
                data["values"][i] = vals
    return data


# -- to another project ----------------------------------------------------------------------------------------------------
# Ids are counted up in each project (vn1 ...) and say nothing across two. What is copied therefore takes the VFX Nodes it uses along
# (used), and where it is pasted each is found by what it is, not by its id (Bringer).
def _ids_in(graph):
    return [n["vfx"] for n in graph["nodes"].values() if is_bound(n)]


def _clips_on(tracks):
    """The clips of stored tracks (their compounds not in them), those of groups that are none yet too."""
    from . import project
    return [c for t in project.all_tracks(tracks) for c in t["clips"]]


def used(proj, clips, compounds=()):
    """{id: a copy} of the VFX Nodes the effects of these clips and stored compounds use, those inside them too."""
    nodes = proj.get("vfx_nodes") or {}
    clips = _clips_on([{"clips": clips}, *(t for comp in compounds for t in comp["tracks"])])
    todo = [v for c in clips for e in c.get("effects") or () for v in [e.get("vfx"), *_ids_in(e.get("graph") or {"nodes": {}})]]
    out = {}
    while todo:
        vid = todo.pop()
        if vid in nodes and vid not in out:
            out[vid] = copy.deepcopy(nodes[vid])
            todo += _ids_in(nodes[vid]["graph"])
    return out


def _content(m):
    """What makes VFX Node m what it is, apart from its id, its name and the folder it is in."""
    return [bool(m.get("group")), is_path(m), m["graph"], m.get("sources") or {}, m.get("params") or {}, m.get("inputs") or [], m.get("outputs") or []]


class Bringer:
    """The VFX Nodes copied clips came with (carried: used), in project proj where they are pasted. From this very project (same) a clip
    goes on using the one it did, changed since or not. From another one it uses the one here that is just like its own - the same content
    and name: brought before, say -, else its own is added, under an id that is free."""

    def __init__(self, proj, carried, same):
        self.proj, self.carried, self.same = proj, carried or {}, same
        self.ids = {}                                        # id where it was copied -> id here

    def id_here(self, vid):
        if vid in self.ids or vid not in self.carried:
            return self.ids.get(vid, vid)
        self.ids[vid] = vid
        mine, there = self.carried[vid], trees(self.proj)
        have = there.get(vid)
        if self.same and have is not None and (is_tree(have), is_path(have)) == (is_tree(mine), is_path(mine)):
            return vid
        m = copy.deepcopy(mine)
        self._graph(m["graph"])
        m.pop("folder", None)
        content = _content(m)
        found = next((v for v, x in there.items() if _stem(x["name"]) == _stem(m["name"]) and _content(x) == content), None)
        if found is None:
            found = new_id(self.proj, vid)
            there[found] = dict(m, id=found, name=_free_name(self.proj, m["name"]))
        self.ids[vid] = found
        return found

    def _graph(self, graph):
        for n in graph["nodes"].values():
            if is_bound(n):
                n["vfx"] = self.id_here(n["vfx"])

    def effects(self, effects):
        """These effects (copies: they are changed) use the VFX Nodes here."""
        for e in effects or ():
            if e.get("graph"):
                self._graph(e["graph"])
            if e.get("vfx"):
                e["vfx"] = self.id_here(e["vfx"])

    def tracks(self, tracks):
        """The clips on these tracks (stored, copies) too."""
        for c in _clips_on(tracks):
            self.effects(c.get("effects"))


def adopt_effect(proj, e):
    """Effect e (from a preset, another project, a copy) meets this project's VFX Nodes: see adopt."""
    graph = e.get("graph")
    if not graph or e.get("vfx"):
        return
    paramsets = [e.setdefault("params", {})]
    for gid in sorted([i for i, n in graph["nodes"].items() if n.get("type") == ng.GROUP and not n.get("vfx")], key=lambda i: -depth(graph, i)):
        bind(proj, e, paramsets[0], gid)                      # (a preset saved before groups were VFX Nodes)
    if not bound_ids(graph):
        return
    for gid in sorted(bound_ids(graph), key=lambda i: depth(graph, i)):
        if gid in graph["nodes"] and is_bound(graph["nodes"][gid]):
            adopt(proj, e, paramsets, gid)


def restore(proj, e):
    """Effect e as stored (without the members of its instances), complete again: to put in a file that must hold everything
    (a compound of the Library)."""
    graph = e.get("graph")
    if not graph or e.get("vfx") or not bound_ids(graph):
        return
    for gid in sorted(bound_ids(graph), key=lambda i: depth(graph, i)):
        node = graph["nodes"].get(gid)
        if node is not None and is_bound(node) and not descendants(graph, gid):
            materialise(proj, e, [e.setdefault("params", {})], gid, node.pop("ivals", None))
