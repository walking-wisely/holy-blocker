import json, sys, time, warnings
from pathlib import Path
import numpy as np, torch, torch.nn.functional as F, coremltools as ct
from torch import nn

BENCH = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BENCH))
from nsfwbench.convert import load_torch, synthetic_input
from timm.layers.pos_embed_sincos import apply_rot_embed_cat
HERE = Path(__file__).parent
warnings.filterwarnings("ignore")

model = load_torch(BENCH / ".cache", "fused")
blk = model.blocks[0]; att, mlp = blk.attn, blk.mlp
image = synthetic_input(0)


class Fn(nn.Module):
    def __init__(self, fn, *mods):
        super().__init__()
        self.fn, self.mods = fn, nn.ModuleList(mods)
    def forward(self, *a):
        return self.fn(*a)


def conv1x1(linear):
    c = nn.Conv2d(linear.in_features, linear.out_features, 1, bias=linear.bias is not None)
    c.weight = nn.Parameter(linear.weight.detach()[:, :, None, None].clone())
    if linear.bias is not None:
        c.bias = nn.Parameter(linear.bias.detach().clone())
    return c



from coremltools.models.compute_plan import MLComputePlan
import collections
att.fused_attn = False
STAGES = ["start", "norm1", "qkv", "rope", "q@k", "softmax", "attn@v", "attn out_proj", "mlp fc1 (x, gate)", "mlp gate", "mlp norm", "mlp fc2"]

def total(x):
    return x.sum(dim=list(range(x.dim())))

class Prefix(nn.Module):
    def __init__(self, stop):
        super().__init__(); self.blk = blk; self.stop = stop
    def forward(self, t):
        s = self.stop
        if s == 0: return total(t)
        y = blk.norm1(t)
        if s == 1: return total(y)
        B, N, C = y.shape; H = att.num_heads; npt = att.num_prefix_tokens
        if att.qkv is not None:
            bias = None if att.q_bias is None else torch.cat((att.q_bias, att.k_bias, att.v_bias))
            z = F.linear(y, att.qkv.weight, bias) if bias is not None else att.qkv(y)
            q, k, v = z.reshape(B, N, 3, H, -1).permute(2, 0, 3, 1, 4).unbind(0)
        else:
            q, k, v = (p(y).reshape(B, N, H, -1).transpose(1, 2) for p in (att.q_proj, att.k_proj, att.v_proj))
        q, k = att.q_norm(q), att.k_norm(k)
        if s == 2: return total(q) + total(k) + total(v)
        half = getattr(att, "rotate_half", False)
        q, k = (torch.cat([u[:, :, :npt, :], apply_rot_embed_cat(u[:, :, npt:, :], rope, half=half)], dim=2) for u in (q, k))
        if s == 3: return total(q) + total(k) + total(v)
        a = (q * att.scale) @ k.transpose(-2, -1)
        if s == 4: return total(a) + total(v)
        a = a.softmax(-1)
        if s == 5: return total(a) + total(v)
        x = a @ v
        if s == 6: return total(x)
        x = att.proj(att.norm(x.transpose(1, 2).reshape(B, N, C)))
        x = t + (blk.gamma_1 * x if blk.gamma_1 is not None else x)
        if s == 7: return total(x)
        n = blk.norm2(x)
        g, h = mlp.fc1_g(n), mlp.fc1_x(n)
        if s == 8: return total(x) + total(g) + total(h)
        m = mlp.act(g) * h
        if s == 9: return total(x) + total(m)
        m = mlp.norm(m)
        if s == 10: return total(x) + total(m)
        m = mlp.fc2(m)
        return (x + (blk.gamma_2 * m if blk.gamma_2 is not None else m)).sum()

with torch.no_grad():
    tokens = model.norm_pre(model._pos_embed(model.patch_embed(image))[0])
    _, rope = model._pos_embed(model.patch_embed(image))
    out = []
    for i, name in enumerate(STAGES):
        package = HERE / f"prefix{i:02}.mlpackage"
        if not package.exists():
            traced = torch.jit.trace(Prefix(i).eval(), (tokens,), check_trace=False)
            ct.convert(traced, inputs=[ct.TensorType(name="t", shape=tokens.shape, dtype=np.float16)],
                       convert_to="mlprogram", compute_precision=ct.precision.FLOAT16,
                       minimum_deployment_target=ct.target.macOS15, compute_units=ct.ComputeUnit.CPU_ONLY).save(str(package))
        feed = {"t": tokens.numpy().astype(np.float16)}
        row = {"stage": name}
        for units in ("CPU_AND_NE", "CPU_AND_GPU"):
            m = ct.models.MLModel(str(package), compute_units=getattr(ct.ComputeUnit, units))
            plan = MLComputePlan.load_from_path(m.get_compiled_model_path(), getattr(ct.ComputeUnit, units))
            c = collections.Counter()
            for op in plan.model_structure.program.functions["main"].block.operations:
                d = plan.get_compute_device_usage_for_mlprogram_operation(op)
                if d: c[type(d.preferred_compute_device).__name__[2:-13]] += 1
            for _ in range(5): m.predict(feed)
            runs = []
            for _ in range(3):
                t = []
                for _ in range(15):
                    a = time.perf_counter(); m.predict(feed); t.append((time.perf_counter() - a) * 1000)
                runs.append(float(np.median(t)))
            row[units] = round(float(np.median(runs)), 3); row[units + "_spread"] = round(max(runs) - min(runs), 3); row[units + "_placed"] = dict(c)
        out.append(row)
        print(f"{i:2} {name:18} NE {row['CPU_AND_NE']:7.2f} ±{row['CPU_AND_NE_spread']:.2f} {row['CPU_AND_NE_placed']}  GPU {row['CPU_AND_GPU']:7.2f} ±{row['CPU_AND_GPU_spread']:.2f} {row['CPU_AND_GPU_placed']}", flush=True)
(HERE / "prefix.json").write_text(json.dumps(out, indent=1))
