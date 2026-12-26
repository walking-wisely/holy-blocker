"""RoPE's pairwise rotation without the rank-5 stack in timm's version, which GPU delegates refuse."""

import contextlib

import torch
import torch.nn.functional as F
from timm.layers import pos_embed_sincos


def rot(x: torch.Tensor) -> torch.Tensor:
    """A constant matrix product: index-based reorders convert to ops the GPU delegate also refuses."""
    # Built from a Python list: torch.eye and kron export as ops the interpreter cannot load.
    width = x.shape[-1]
    swap = torch.tensor(
        [[(-1.0 if c == r + 1 else 0.0) if r % 2 == 0 else float(c == r - 1) for c in range(width)] for r in range(width)],
        dtype=x.dtype,
    )
    return F.linear(x, swap)


@contextlib.contextmanager
def rank4_rope():
    original = pos_embed_sincos.rot
    pos_embed_sincos.rot = rot
    try:
        yield
    finally:
        pos_embed_sincos.rot = original
