"""Runs a converted .tflite graph op by op in IEEE float16, beside a float32 reference.

This emulates arithmetic, not a particular GPU driver: the order of sums, fused operations and
the softmax shader of a real delegate are not known.
"""

import dataclasses
import math

import numpy as np
import torch
import torch.nn.functional as F

# IEEE 754 binary16: smallest normal number.
SMALLEST_NORMAL = 2.0**-14
FP16_MAX = 65504.0


@dataclasses.dataclass(frozen=True)
class Mode:
    fp16: bool = True
    flush_subnormals: bool = False
    # Partial sums of matmul, convolution and mean are rounded every `LANES` terms.
    fp16_sums: bool = False
    naive_softmax: bool = False
    min_eps: float = 0.0
    # Operator indices computed and kept in float32.
    wide_ops: frozenset = frozenset()


LANES = 4


def narrow(x: torch.Tensor, mode: Mode) -> torch.Tensor:
    """Rounds to float16. The result stays a float32 tensor holding float16 values."""
    out = x.to(torch.float16).to(torch.float32)
    if mode.flush_subnormals:
        out = torch.where(out.abs() < SMALLEST_NORMAL, torch.zeros_like(out), out)
    return out


def matmul(a: torch.Tensor, b: torch.Tensor, mode: Mode) -> torch.Tensor:
    if not mode.fp16_sums:
        return a @ b
    total = None
    for start in range(0, a.shape[-1], LANES):
        term = narrow(a[..., start : start + LANES] @ b[..., start : start + LANES, :], mode)
        total = term if total is None else narrow(total + term, mode)
    return total


def mean_last(x: torch.Tensor, mode: Mode) -> torch.Tensor:
    if not mode.fp16_sums:
        return x.mean(-1)
    ones = torch.ones(x.shape[-1], 1)
    return matmul(x.unsqueeze(-2), ones, mode)[..., 0, 0] / x.shape[-1]


def stats(x: torch.Tensor) -> dict:
    finite = x[torch.isfinite(x)].abs()
    nonzero = finite[finite > 0]
    return {
        "max_abs": float(finite.max()) if finite.numel() else None,
        "min_nonzero": float(nonzero.min()) if nonzero.numel() else None,
        "inf": int(torch.isinf(x).sum()),
        "nan": int(torch.isnan(x).sum()),
        "subnormal": int((nonzero < SMALLEST_NORMAL).sum()),
    }


def relative_error(value: torch.Tensor, reference: torch.Tensor) -> float:
    norm = float(torch.linalg.vector_norm(reference.double()))
    gap = float(torch.linalg.vector_norm((value - reference).double()))
    if not math.isfinite(gap):
        return math.inf
    return gap / norm if norm else gap


def first(rows: list[dict], predicate) -> dict | None:
    return next((r for r in rows if predicate(r)), None)


@dataclasses.dataclass
class Op:
    index: int
    kind: str
    inputs: list[int]
    output: int
    options: object
    label: str


class Graph:
    def __init__(self, path):
        from ai_edge_litert import schema_py_generated as schema
        from ai_edge_litert.tools import flatbuffer_utils

        model = flatbuffer_utils.read_model(str(path))
        (graph,) = model.subgraphs
        kinds = {v: k for k, v in vars(schema.BuiltinOperator).items() if not k.startswith("_")}
        types = {schema.TensorType.FLOAT32: np.float32, schema.TensorType.INT32: np.int32, schema.TensorType.INT64: np.int64}
        self.constants = {}
        for index, tensor in enumerate(graph.tensors):
            data = model.buffers[tensor.buffer].data
            if data is None:
                continue
            array = np.frombuffer(bytes(data), types[tensor.type]).reshape(list(tensor.shape))
            self.constants[index] = torch.from_numpy(array.copy())
        self.ops = []
        for index, op in enumerate(graph.operators):
            code = model.operatorCodes[op.opcodeIndex]
            output = int(op.outputs[0])
            name = graph.tensors[output].name.decode()
            self.ops.append(
                Op(
                    index,
                    kinds[max(code.builtinCode, code.deprecatedBuiltinCode)],
                    [int(i) for i in op.inputs if i >= 0],
                    output,
                    op.builtinOptions,
                    name.removeprefix("timm.models.eva.Eva/"),
                )
            )
        (self.input,) = (int(i) for i in graph.inputs)
        (self.output,) = (int(i) for i in graph.outputs)


def evaluate(op: Op, args: list[torch.Tensor], mode: Mode) -> torch.Tensor:
    kind, o = op.kind, op.options
    if kind in ("ADD", "SUB", "MUL"):
        if getattr(o, "fusedActivationFunction", 0):
            raise NotImplementedError("fused activation")
        a, b = args
        if kind == "ADD" and mode.min_eps and b.numel() == 1 and 0 < float(b) < mode.min_eps:
            b = torch.full_like(b, mode.min_eps)
        return a + b if kind == "ADD" else a - b if kind == "SUB" else a * b
    if kind == "DIV":
        return args[0] / args[1]
    if kind == "ABS":
        return args[0].abs()
    if kind == "REDUCE_MAX":
        x, axes = args
        return x.amax(tuple(axes.reshape(-1).tolist()), keepdim=o.keepDims)
    if kind == "RSQRT":
        return 1.0 / torch.sqrt(args[0])
    if kind == "LOGISTIC":
        return torch.sigmoid(args[0])
    if kind == "SOFTMAX":
        logits = args[0] * o.beta
        if mode.naive_softmax:
            exp = narrow(torch.exp(logits), mode)
            return exp / narrow(mean_last(exp, mode) * exp.shape[-1], mode).unsqueeze(-1)
        return torch.softmax(logits, -1)
    if kind == "FULLY_CONNECTED":
        x, weight = args[0], args[1]
        out = matmul(x.reshape(-1, weight.shape[1]), weight.T, mode)
        if len(args) > 2:
            out = out + args[2]
        return out.reshape(*x.shape[:-1], weight.shape[0])
    if kind == "BATCH_MATMUL":
        a, b = args
        return matmul(a.mT if o.adjX else a, b.mT if o.adjY else b, mode)
    if kind == "CONV_2D":
        x, weight, bias = args
        patch = weight.shape[1]
        # Only the patch embedding: kernel equals stride, so the padding of 1 adds no output.
        if o.strideH != patch or o.strideW != patch or o.fusedActivationFunction:
            raise NotImplementedError("general convolution")
        batch, height, width, channels = x.shape
        rows, columns = height // patch, width // patch
        patches = x[:, : rows * patch, : columns * patch].reshape(batch, rows, patch, columns, patch, channels)
        patches = patches.permute(0, 1, 3, 2, 4, 5).reshape(batch * rows * columns, -1)
        out = matmul(patches, weight.reshape(weight.shape[0], -1).T, mode) + bias
        return out.reshape(batch, rows, columns, -1)
    if kind == "MEAN":
        x, axes = args
        axes = sorted(a % x.ndim for a in axes.reshape(-1).tolist())
        kept = [d for d in range(x.ndim) if d not in axes]
        flat = x.permute(*kept, *axes).reshape(*[x.shape[d] for d in kept], -1)
        out = mean_last(flat, mode)
        if o.keepDims:
            out = out.reshape([1 if d in axes else x.shape[d] for d in range(x.ndim)])
        return out
    if kind == "RESHAPE":
        return args[0]
    if kind == "TRANSPOSE":
        return args[0].permute(*args[1].tolist())
    if kind == "CONCATENATION":
        return torch.cat(args, dim=o.axis)
    if kind == "SLICE":
        x, begin, size = args
        for axis, (start, length) in enumerate(zip(begin.tolist(), size.tolist())):
            x = x.narrow(axis, start, x.shape[axis] - start if length == -1 else length)
        return x
    raise NotImplementedError(kind)


def run(graph: Graph, x: torch.Tensor, mode: Mode, shapes: dict, keep=frozenset()) -> tuple[torch.Tensor, list[dict], dict]:
    """Returns the output in `mode`, one row per computing operator compared with float32, and the
    float32 results of the operators in `keep`."""
    reference_mode = Mode(fp16=False)
    last_use = {}
    for op in graph.ops:
        for i in op.inputs:
            last_use[i] = op.index
    constants = dict(graph.constants)
    if mode.fp16:
        constants = {
            i: narrow(c, mode) if c.dtype == torch.float32 else c for i, c in constants.items()
        }
    reference = {graph.input: x}
    values = {graph.input: narrow(x, mode) if mode.fp16 else x}
    rows, kept = [], {}
    for op in graph.ops:
        ref_args = [reference[i] if i in reference else graph.constants[i] for i in op.inputs]
        wide = not mode.fp16 or op.index in mode.wide_ops
        args = [values[i] if i in values else constants[i] for i in op.inputs]
        if op.index in mode.wide_ops:
            args = [graph.constants.get(i, a) for i, a in zip(op.inputs, args)]
        ref_out = evaluate(op, ref_args, reference_mode).reshape(shapes[op.output])
        out = evaluate(op, args, reference_mode if wide else mode).reshape(shapes[op.output])
        if not wide:
            out = narrow(out, mode)
        if op.index in keep:
            kept[op.index] = ref_out.clone()
        reference[op.output] = ref_out
        values[op.output] = out
        if op.kind not in ("RESHAPE", "TRANSPOSE", "CONCATENATION", "SLICE"):
            rows.append(
                {
                    "op": op.index,
                    "kind": op.kind,
                    "label": op.label,
                    "relative_error": relative_error(out, ref_out),
                    "reference": stats(ref_out),
                    "value": stats(out),
                }
            )
        for i in op.inputs:
            if last_use[i] == op.index:
                reference.pop(i, None)
                values.pop(i, None)
    return values[graph.output], rows, kept


def truncate(path, op_index: int, target) -> None:
    """Writes the model cut after `op_index`, with that operator's result as the only output."""
    from ai_edge_litert.tools import flatbuffer_utils

    model = flatbuffer_utils.read_model(str(path))
    (graph,) = model.subgraphs
    graph.operators = graph.operators[: op_index + 1]
    output = int(graph.operators[-1].outputs[0])
    graph.outputs = [output]
    for signature in model.signatureDefs:
        (entry,) = signature.outputs
        entry.tensorIndex = output
    flatbuffer_utils.write_model(model, str(target))


def tensor_shapes(path) -> dict:
    from ai_edge_litert.tools import flatbuffer_utils

    model = flatbuffer_utils.read_model(str(path))
    return {i: tuple(int(d) for d in t.shape) for i, t in enumerate(model.subgraphs[0].tensors)}
