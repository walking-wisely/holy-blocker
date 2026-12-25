from pathlib import Path

import torch

from .ane_attention import use_ane_attention
from .config import ARCHITECTURE, FILES, INPUT_SHAPE, LABELS, MEAN, STD, WEIGHT_PREFIX
from .fetch import weights_dir
from .hashing import verify_files


def load_torch(cache: Path, attention: str) -> torch.nn.Module:
    import timm
    from safetensors.torch import load_file

    verify_files(weights_dir(cache), FILES)
    state = load_file(weights_dir(cache) / "model.safetensors")
    model = timm.create_model(ARCHITECTURE, num_classes=len(LABELS))
    model.load_state_dict({k.removeprefix(WEIGHT_PREFIX): v.float() for k, v in state.items()}, strict=True)
    for module in model.modules():
        if hasattr(module, "fused_attn"):
            module.fused_attn = attention == "fused"
    if attention == "ane":
        use_ane_attention(model)
    return model.eval()


def synthetic_input(seed: int) -> torch.Tensor:
    pixels = torch.rand(INPUT_SHAPE, generator=torch.Generator().manual_seed(seed))
    mean, std = (torch.tensor(v).reshape(1, 3, 1, 1) for v in (MEAN, STD))
    return (pixels - mean) / std
