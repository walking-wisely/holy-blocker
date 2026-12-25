"""Attention one head at a time, with channels on axis 1 and tokens on the last axis.

Layout from Apple, "Deploying Transformers on the Apple Neural Engine":
https://machinelearning.apple.com/research/neural-engine-transformers
"""

import types

import torch
from timm.layers import apply_rot_embed_cat
from timm.models.eva import EvaAttention


def _forward(self, x, rope=None, attn_mask=None, is_causal=False):
    if attn_mask is not None or is_causal:
        raise ValueError("masked attention is not implemented")
    batch, tokens, width = x.shape
    q, k, v = (
        proj(x).reshape(batch, tokens, self.num_heads, -1).transpose(1, 2)
        for proj in (self.q_proj, self.k_proj, self.v_proj)
    )
    if rope is not None:
        prefix = self.num_prefix_tokens
        half = self.rotate_half
        q = torch.cat([q[:, :, :prefix], apply_rot_embed_cat(q[:, :, prefix:], rope, half=half)], dim=2)
        k = torch.cat([k[:, :, :prefix], apply_rot_embed_cat(k[:, :, prefix:], rope, half=half)], dim=2)

    heads = []
    for head in range(self.num_heads):
        query = (q[:, head] * self.scale).transpose(1, 2).unsqueeze(2)  # batch, channels, 1, tokens
        key = k[:, head].unsqueeze(2)  # batch, tokens, 1, channels
        value = v[:, head].transpose(1, 2).unsqueeze(2)  # batch, channels, 1, tokens
        weights = torch.einsum("bchq,bkhc->bkhq", query, key).softmax(dim=1)
        heads.append(torch.einsum("bkhq,bchk->bchq", weights, value))
    out = torch.cat(heads, dim=1).squeeze(2).transpose(1, 2)
    return self.proj_drop(self.proj(self.norm(out)))


def use_ane_attention(model: torch.nn.Module) -> int:
    modules = [m for m in model.modules() if isinstance(m, EvaAttention)]
    if not modules:
        raise ValueError("no EvaAttention module to rewrite")
    for module in modules:
        plain = all(isinstance(n, torch.nn.Identity) for n in (module.q_norm, module.k_norm))
        if module.qkv is not None or module.gate is not None or not plain:
            raise ValueError("only separate q, k, v projections without q/k norm or gate are implemented")
        module.forward = types.MethodType(_forward, module)
    return len(modules)
