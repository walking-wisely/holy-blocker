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


with torch.no_grad():
    tokens = model.patch_embed(image)
    tokens, rope = model._pos_embed(tokens)
    tokens = model.norm_pre(tokens)
    B, N, C = tokens.shape
    H = att.num_heads
    npt = att.num_prefix_tokens

    def qkv(x):
        y = blk.norm1(x)
        if att.qkv is not None:
            bias = None if att.q_bias is None else torch.cat((att.q_bias, att.k_bias, att.v_bias))
            z = F.linear(y, att.qkv.weight, bias) if bias is not None else att.qkv(y)
            return z.reshape(B, N, 3, H, -1).permute(2, 0, 3, 1, 4).unbind(0)
        return tuple(p(y).reshape(B, N, H, -1).transpose(1, 2) for p in (att.q_proj, att.k_proj, att.v_proj))

    def rot(q, k):
        half = getattr(att, "rotate_half", False)
        return tuple(torch.cat([t[:, :, :npt, :], apply_rot_embed_cat(t[:, :, npt:, :], rope, half=half)], dim=2)
                     for t in (q, k))

    q, k, v = qkv(tokens)
    q, k = att.q_norm(q), att.k_norm(k)
    qr, kr = rot(q, k)
    mixed = F.scaled_dot_product_attention(qr, kr, v)

    def attn_out(x):
        return att.proj(att.norm(x.transpose(1, 2).reshape(B, N, C)))

    after_attn = blk(tokens, rope=rope)
    normed = blk.norm2(after_attn)
    gate, val = mlp.fc1_g(normed), mlp.fc1_x(normed)
    gated = mlp.act(gate) * val
    hidden = mlp.norm(gated)
    final = after_attn
    for b in model.blocks[1:]:
        final = b(final, rope=rope)

    bchw = normed.transpose(1, 2).unsqueeze(2)
    cg, cx, c2 = conv1x1(mlp.fc1_g), conv1x1(mlp.fc1_x), conv1x1(mlp.fc2)

    class ChannelNorm(nn.Module):
        def __init__(self, ln):
            super().__init__(); self.ln = ln
        def forward(self, x):
            return self.ln(x.permute(0, 2, 3, 1)).permute(0, 3, 1, 2)

    mlp_conv = Fn(lambda x: c2(ChannelNorm(mlp.norm)(mlp.act(cg(x)) * cx(x))), cg, cx, c2, mlp.norm)

    parts = {
        "whole": (model, (image,)),
        "patch_embed": (Fn(lambda x: model.norm_pre(model._pos_embed(model.patch_embed(x))[0]), model), (image,)),
        "block": (Fn(lambda x: blk(x, rope=rope), blk), (tokens,)),
        "attn.qkv": (Fn(qkv, blk), (tokens,)),
        "attn.rope": (Fn(rot, blk), (q, k)),
        "attn.softmax_matmul": (Fn(F.scaled_dot_product_attention), (qr, kr, v)),
        "attn.out_proj": (Fn(attn_out, att), (mixed,)),
        "mlp.fc1": (Fn(lambda x: (mlp.fc1_g(blk.norm2(x)), mlp.fc1_x(blk.norm2(x))), blk), (after_attn,)),
        "mlp.gate_norm": (Fn(lambda g, x: mlp.norm(mlp.act(g) * x), mlp), (gate, val)),
        "mlp.fc2": (Fn(mlp.fc2.forward, mlp), (hidden,)),
        "head": (Fn(lambda x: model.forward_head(model.norm(x)), model), (final,)),
        "test.mlp_linear": (Fn(mlp.forward, mlp), (normed,)),
        "test.mlp_conv": (mlp_conv, (bchw,)),
        "test.copy_only": (Fn(lambda x: x + 0), (tokens,)),
    }
    assert torch.allclose(mlp_conv(bchw).squeeze(2).transpose(1, 2), mlp(normed), atol=1e-4)

    results = {}
    for name, (module, inputs) in parts.items():
        package = HERE / f"{name}.mlpackage"
        if not package.exists():
            traced = torch.jit.trace(module.eval(), inputs, check_trace=False)
            ct.convert(traced, inputs=[ct.TensorType(name=f"i{n}", shape=t.shape, dtype=np.float16) for n, t in enumerate(inputs)],
                       convert_to="mlprogram", compute_precision=ct.precision.FLOAT16,
                       minimum_deployment_target=ct.target.macOS15, compute_units=ct.ComputeUnit.CPU_ONLY).save(str(package))
        feed = {f"i{n}": t.numpy().astype(np.float16) for n, t in enumerate(inputs)}
        results[name] = {"in": [list(t.shape) for t in inputs]}
        for units in ("CPU_AND_NE", "CPU_AND_GPU"):
            m = ct.models.MLModel(str(package), compute_units=getattr(ct.ComputeUnit, units))
            for _ in range(5):
                m.predict(feed)
            t = []
            for _ in range(30):
                a = time.perf_counter(); m.predict(feed); t.append((time.perf_counter() - a) * 1000)
            results[name][units] = round(float(np.median(t)), 3)
        print(f"{name:22} NE {results[name]['CPU_AND_NE']:8.2f}  GPU {results[name]['CPU_AND_GPU']:8.2f}", flush=True)
(HERE / "results.json").write_text(json.dumps(results, indent=1))
