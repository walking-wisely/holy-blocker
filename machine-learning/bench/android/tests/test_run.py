import struct

from androidbench.run import compare_outputs


def raw(*values):
    return struct.pack(f"<{len(values)}f", *values)


def test_same_logits_give_no_difference():
    found = compare_outputs(raw(2.0, 0.0), [0.880797, 0.119203])
    assert found["logits"] == [2.0, 0.0]
    assert found["max_abs_prob_diff"] < 1e-5


def test_non_finite_output_is_an_error():
    assert "non-finite" in compare_outputs(raw(float("nan"), 0.0), [0.5, 0.5])["error"]


def test_wrong_size_is_an_error():
    assert "bytes" in compare_outputs(raw(1.0), [0.5, 0.5])["error"]
