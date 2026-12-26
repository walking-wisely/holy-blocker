"""LayerNorm that divides by the largest deviation before squaring, so the variance fits in float16.

In float16 a deviation above 255 squares to more than the largest finite value. This model's
activations reach several hundred, and the converter writes LayerNorm as separate operators.
A constant divisor does not work: some rows are so small that their scaled squares turn
subnormal, which many GPUs flush to zero.
"""

import contextlib

import torch
from timm.layers.norm import LayerNorm


def scaled_layer_norm(x, weight, bias, eps: float) -> torch.Tensor:
    centred = x - x.mean(-1, keepdim=True)
    largest = centred.abs().amax(-1, keepdim=True)
    unit = centred / largest
    # eps is divided twice because largest * largest itself can overflow.
    variance = (unit * unit).mean(-1, keepdim=True) + eps / largest / largest
    return unit * torch.rsqrt(variance) * weight + bias


@contextlib.contextmanager
def scaled_norms():
    original = LayerNorm.forward
    LayerNorm.forward = lambda self, x: scaled_layer_norm(x, self.weight, self.bias, self.eps)
    try:
        yield
    finally:
        LayerNorm.forward = original
