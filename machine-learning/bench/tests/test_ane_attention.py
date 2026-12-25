import pytest
import torch
from timm.models.eva import Eva, EvaAttention

from nsfwbench.ane_attention import use_ane_attention


@pytest.mark.parametrize("rotary", [False, True])
def test_rewrite_matches_timm_attention(rotary):
    torch.manual_seed(0)
    attention = EvaAttention(
        dim=32, num_heads=4, qkv_fused=False, qk_norm=False, scale_norm=False, num_prefix_tokens=1
    ).eval()
    x = torch.randn(2, 10, 32)
    rope = torch.randn(9, 16) if rotary else None
    with torch.inference_mode():
        expected = attention(x, rope=rope)
        assert use_ane_attention(attention) == 1
        actual = attention(x, rope=rope)
    torch.testing.assert_close(actual, expected)


def test_rewrite_reaches_every_block_of_a_model():
    torch.manual_seed(0)
    model = Eva(
        img_size=28, patch_size=14, embed_dim=32, depth=3, num_heads=4, num_classes=4,
        qkv_fused=False, qk_norm=False, use_rot_pos_emb=True, ref_feat_shape=(2, 2),
    ).eval()
    x = torch.randn(1, 3, 28, 28)
    with torch.inference_mode():
        expected = model(x)
        assert use_ane_attention(model) == 3
        torch.testing.assert_close(model(x), expected)


@pytest.mark.parametrize("unsupported", [dict(qkv_fused=True), dict(qk_norm=True)])
def test_rewrite_refuses_attention_it_does_not_reproduce(unsupported):
    options = {"qkv_fused": False, "qk_norm": False, "scale_norm": False, **unsupported}
    attention = EvaAttention(dim=32, num_heads=4, norm_layer=torch.nn.LayerNorm, **options)
    with pytest.raises(ValueError):
        use_ane_attention(attention)
