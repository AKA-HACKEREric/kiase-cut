"""Makes the BiRefNet_lite model AI 去背 downloads (birefnet-lite-512-deform.onnx) out of the export it was first taken from
(shozebDev/birefnet-lite-512-onnx, model_fp16.onnx). The network is the same, its answer the same (to 1e-6 after the sigmoid):
only the way it is written down changes, so onnxruntime runs it about 2.6 times faster on the CPU.

- The export spelled each of its 20 deformable convolutions (the decoder's ASPP) out in small steps: offsets, four GatherNDs
  (bilinear corners), weights, a 6-d transpose into a k·H × k·W picture and a k×k convolution of stride k. The transposes and
  sums alone were more than half the time. Each becomes one DeformConv (ONNX opset 19), which onnxruntime runs on the CPU
  since 1.25.
- fp16 tensors and casts become fp32 (the CPU has no fp16 kernels; it was casting back and forth), the graph is simplified
  (onnxslim: 17 490 nodes → 1 466), and the weights are stored as fp16 again with a Cast in front (folded when the session is
  made), the two copies of the backbone sharing one set: 98 → 92 MB.

Needs onnx and onnxslim (not KiaseCut's own dependencies): run it in a venv of its own:
    python -m venv /tmp/bv && /tmp/bv/bin/pip install onnx onnxslim onnxruntime numpy
    /tmp/bv/bin/python tools/birefnet_fast.py model_fp16.onnx birefnet-lite-512-deform.onnx
"""
import hashlib
import sys

import numpy as np
import onnx
import onnxslim
from onnx import TensorProto as T, helper as h, numpy_helper


def to_fp32(m):
    def tensor(t):
        if t.data_type == T.FLOAT16:
            t.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(t).astype(np.float32), t.name))

    def walk(g):
        for t in g.initializer:
            tensor(t)
        for n in g.node:
            for a in n.attribute:
                if a.type == onnx.AttributeProto.TENSOR:
                    tensor(a.t)
                elif a.type == onnx.AttributeProto.GRAPH:
                    walk(a.g)
                if n.op_type == "Cast" and a.name == "to" and a.i == T.FLOAT16:
                    a.i = T.FLOAT
        for v in [*g.value_info, *g.input, *g.output]:
            if v.type.tensor_type.elem_type == T.FLOAT16:
                v.type.tensor_type.elem_type = T.FLOAT
    walk(m.graph)


def deform_convs(m):
    """Each spelled-out deformable convolution → one DeformConv: its input and offsets are the offset conv's, its mask the
    2·sigmoid of the modulator conv (the Mul at the start of the block), its weight and bias the last conv's (BatchNorm folded)."""
    g = m.graph
    byname = {n.name: n for n in g.node}
    blocks = sorted({n.name[:-len("offset_conv/Conv")] for n in g.node if n.name.endswith("atrous_conv/offset_conv/Conv")})
    for p in blocks:
        off, mask = byname[p + "offset_conv/Conv"], byname[p + "Mul"].output[0]
        last = [n for n in g.node if n.op_type == "Conv" and n.name.startswith(p) and "offset_conv" not in n.name
                and "modulator_conv" not in n.name]
        assert len(last) == 1, (p, [n.name for n in last])
        last = last[0]
        a = {x.name: list(x.ints) for x in off.attribute if x.ints}
        node = h.make_node("DeformConv", [off.input[0], last.input[1], off.output[0], last.input[2], mask], list(last.output),
                           name=p + "DeformConv", kernel_shape=a["kernel_shape"], pads=a["pads"], strides=a["strides"],
                           dilations=a["dilations"], group=1, offset_group=1)
        i = list(g.node).index(last)
        g.node.remove(last)
        g.node.insert(i, node)
    for o in m.opset_import:
        if o.domain in ("", "ai.onnx"):
            o.version = max(o.version, 19)
    return len(blocks)


def half_weights(m):
    """Weights stored as fp16 with a Cast to fp32 in front; identical ones (the backbone's two copies) share one."""
    g = m.graph
    seen, same = {}, {}
    for t in list(g.initializer):
        if t.data_type != T.FLOAT or np.prod(t.dims) < 1024:
            continue
        a = numpy_helper.to_array(t).astype(np.float16)
        key = (tuple(t.dims), hashlib.sha1(a.tobytes()).hexdigest())
        if key in seen:
            same[t.name] = seen[key]
            g.initializer.remove(t)
            continue
        seen[key] = t.name
        name = t.name
        t.CopyFrom(numpy_helper.from_array(a, name + "__h"))
        g.node.insert(0, h.make_node("Cast", [name + "__h"], [name], to=T.FLOAT, name=name + "__cast"))
    for n in g.node:
        for i, x in enumerate(n.input):
            if x in same:
                n.input[i] = same[x]
    return len(seen), len(same)


def main(src, dst):
    m = onnx.load(src)
    to_fp32(m)
    m = onnxslim.slim(m)
    print(deform_convs(m), "deformable convolutions → DeformConv")
    m = onnxslim.slim(m)
    print("%d weights as fp16, %d shared" % half_weights(m))
    onnx.save(m, dst)
    data = open(dst, "rb").read()
    print(dst, len(data), "bytes, sha256", hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main(*sys.argv[1:3])
