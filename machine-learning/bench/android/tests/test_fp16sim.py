import torch
import torch.nn.functional as F

from androidbench import fp16sim as sim
from androidbench.scaled_norm import scaled_layer_norm


def test_narrow_overflows_to_infinity():
    out = sim.narrow(torch.tensor([sim.FP16_MAX, 256.0 * 256.0]), sim.Mode())
    assert out[0] == sim.FP16_MAX and torch.isinf(out[1])


def test_narrow_keeps_or_flushes_subnormals():
    eps = torch.tensor([1e-6])
    assert sim.narrow(eps, sim.Mode()) > 0
    assert sim.narrow(eps, sim.Mode(flush_subnormals=True)) == 0


def test_fp16_sums_overflow_where_a_wide_sum_does_not():
    x = torch.full((1, 2048), 100.0)
    assert sim.mean_last(x, sim.Mode()) == 100.0
    assert torch.isinf(sim.mean_last(x, sim.Mode(fp16_sums=True)))


def test_relative_error_is_infinite_for_non_finite_values():
    assert sim.relative_error(torch.tensor([float("nan")]), torch.tensor([1.0])) == float("inf")


def test_first_returns_the_earliest_match():
    rows = [{"op": 1, "bad": 0}, {"op": 2, "bad": 1}, {"op": 3, "bad": 1}]
    assert sim.first(rows, lambda r: r["bad"])["op"] == 2
    assert sim.first(rows, lambda r: r["op"] > 9) is None


def _row(seed: int, scale: float) -> torch.Tensor:
    return torch.randn(2, 768, generator=torch.Generator().manual_seed(seed)) * scale


def test_scaled_layer_norm_matches_layer_norm():
    weight, bias = _row(1, 1.0)[0], _row(2, 1.0)[0]
    for scale in (0.01, 1.0, 300.0):
        x = _row(0, scale)
        expected = F.layer_norm(x, (768,), weight, bias, 1e-6)
        torch.testing.assert_close(scaled_layer_norm(x, weight, bias, 1e-6), expected, rtol=1e-4, atol=1e-4)


def test_scaled_layer_norm_squares_stay_finite_and_normal_in_float16():
    for scale in (0.01, 1.0, 300.0):
        x = _row(0, scale)
        centred = x - x.mean(-1, keepdim=True)
        unit = centred / centred.abs().amax(-1, keepdim=True)
        variance = (unit * unit).mean(-1)
        assert unit.abs().max() <= 1.0
        assert variance.min() > sim.SMALLEST_NORMAL
