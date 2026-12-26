import torch
from timm.layers import pos_embed_sincos

from androidbench.rank4 import rank4_rope, rot


def test_same_values_as_timm():
    x = torch.randn(1, 2, 3, 8)
    assert torch.equal(rot(x), pos_embed_sincos.rot(x))


def test_patch_is_undone():
    original = pos_embed_sincos.rot
    with rank4_rope():
        assert pos_embed_sincos.rot is rot
    assert pos_embed_sincos.rot is original
