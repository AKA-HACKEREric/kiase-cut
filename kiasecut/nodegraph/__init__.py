"""Node graphs: an effect (filter "nodes:graph", fx.GRAPH) whose picture is worked out by a graph of
nodes, as in Blender's compositor. The graph is e["graph"]:

    {"nodes": {id: {"type", "x", "y", "mute"?, ...}}, "links": [{"from": id, "to": id, "socket": s}]}

A filter node's parameters are in the effect's own e["params"] as "<node id>.<parameter>" (so they are
keyframed, edited and copied as an ordinary effect's are).

A third kind of link carries a sound: from a 聲音來源 node ("soundsrc") to the "sound" socket of an analysis node
("soundlevel", or a source node of kind "waveform" / "spectrum" / "spectrumdata", whose picture soundpictures.py draws of it),
through reroutes if need be. A 聲音來源 node's "pick" socket takes an effect parameter of type
"sound" ("<level id>/<channel id>", sound_value) instead of its own choice. Nothing is drawn along it: the sound is measured beforehand
(soundmeter.py), and while a frame is worked out a 電平 → 數值 node is a 數值 node holding that moment's number.

Node types: "params" (參數輸入, Blender's group input: the effect's own parameters, graph["exposed"], one output
socket each - a link from one into a parameter socket of a node (any kind of parameter) binds that parameter
to it; the value is e["params"]["expose.<name>"], shown in the 效果 panel as the effect's own), "input" (the picture the effect was given), "output" (the graph's result; one), "source"
(a picture, video, compound or track: "kind" says which, and where it sits on the clip is
e["sources"][node id], placed as a mask is) and "filter" ("ref": a filter, built-in or the user's -
every filter is a node; "builtin:nodes/..." are the ones made for graphs). A link goes into a socket
of the node it ends at: "src" (the main picture), an @input name of the filter, or "param:<name>" (a
colour or number parameter fed from the picture, as the effect's sources do: fx.py). Every socket
carries a picture (premultiplied RGBA, the size of the layer): colours, numbers and masks are
pictures too (one pixel big where a number is the same everywhere: single_pixels). Each filter node is drawn once (Engine.run_tex) into a texture of its own; the costly ones that do not read the
picture the effect was given keep it from one evaluation to the next (Cache), so a frame that changes nothing they depend on draws none of them.
"""
from . import evaluate, graph, kinds, nodetypes, timenodes, validate, valuenodes, values, zones

for _m in (graph, zones, evaluate):
    globals().update({k: v for k, v in vars(_m).items() if not k.startswith("__")})
del _m
