import pytest

from nsfwbench.opsum import model_part, summarize_plan


@pytest.mark.parametrize(
    "types, part",
    [
        (["PatchEmbed", "Conv2d"], "patch_embed"),
        (["EvaBlock", "EvaAttention", "mul"], "attention"),
        (["EvaBlock", "SwiGLU", "LayerNorm"], "mlp"),
        (["EvaBlock", "LayerNorm"], "other"),
        ([], "other"),
    ],
)
def test_model_part(types, part):
    assert model_part(types) == part


def op(name, kind, preferred, supported, weight):
    return {"outputs": [name], "op": kind, "preferred": preferred, "supported": supported, "cost_weight": weight}


PLAN = [
    op("c", "const", None, None, None),
    op("a", "ios18.linear", "ne", ["cpu", "ne"], 0.5),
    op("b", "ios18.softmax", "cpu", ["cpu", "ne"], 0.3),
    op("d", "ios18.gelu", "cpu", ["cpu"], 0.2),
    op("e", "ios18.mul", None, None, None),
]
MIL = [
    {"outputs": ["a"], "type_scope": ["EvaBlock", "SwiGLU"]},
    {"outputs": ["b"], "type_scope": ["EvaBlock", "EvaAttention"]},
]


def test_const_is_excluded_and_missing_prediction_is_its_own_bucket():
    s = summarize_plan(PLAN, MIL, target="ne")
    assert s["operations"] == 4
    assert s["on_target"] == {"count": 1, "cost_weight": 0.5}
    assert s["off_target_supported"] == {"count": 1, "cost_weight": 0.3}
    assert s["off_target_unsupported"] == {"count": 1, "cost_weight": 0.2}
    assert s["no_prediction"] == {"count": 1, "cost_weight": 0.0}


def test_off_target_grouped_by_type_and_part():
    s = summarize_plan(PLAN, MIL, target="ne")
    assert s["off_target_by_type_and_part"] == [
        {"op": "ios18.softmax", "part": "attention", "status": "supported", "count": 1, "cost_weight": 0.3},
        {"op": "ios18.gelu", "part": "other", "status": "unsupported", "count": 1, "cost_weight": 0.2},
    ]


def test_counts_operations_with_no_matching_mil_op():
    assert summarize_plan(PLAN, MIL, target="ne")["unattributed"] == 2
