import json

from nsfwbench.report import render

MANIFEST = {
    "run_id": "r", "git": {"commit": "abc", "dirty": True}, "chip": "Apple M5",
    "memory_bytes": 1, "macos": {"version": "27", "build": "B"}, "xcode": "Xcode 27",
    "power": {"source": "AC Power", "low_power_mode": False}, "packages": {"torch": "2.7.0", "coremltools": "9.0", "numpy": "2.5.5"},
    "python": "3.13.15", "uv": "0.12.5", "source_sha256": "abc",
    "model": {"id": "m", "revision": "rev", "files": {}}, "arguments": ["all"], "lock_sha256": "x",
}


def write(path, obj):
    path.write_text(json.dumps(obj))


def test_summary_comes_from_raw_files(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "convert-v.json", {"variant": "v", "status": "failed", "error": "Trace\nTypeError: boom", "workarounds": []})
    write(tmp_path / "convert-w.json", {
        "variant": "w", "status": "converted", "workarounds": ["pin"], "seconds": 1.0,
        "mil_ops": [{"op": "const", "outputs": ["c"], "type_scope": []}, {"op": "linear", "outputs": ["a"], "type_scope": ["SwiGLU"]}],
        "parity": {"compute_units": "CPU_ONLY", "max_abs_prob_diff": 0.001, "max_abs_logit_diff": 0.01},
    })
    write(tmp_path / "plan-w-CPU_AND_NE.json", {
        "variant": "w", "compute_units": "CPU_AND_NE",
        "operations": [{"op": "ios18.linear", "outputs": ["a"], "preferred": "cpu", "supported": ["cpu"], "cost_weight": 1.0}],
    })
    text = render(tmp_path)
    assert "prediction" in text and "not an observation" in text
    assert "TypeError: boom" in text
    assert "dirty" in text
    assert "ios18.linear" in text and "unsupported" in text
    assert render(tmp_path) == text


def test_header_shows_versions_that_decide_conversion(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    text = render(tmp_path)
    assert "torch 2.7.0, coremltools 9.0, numpy 2.5.5" in text


def plan(variant, ops):
    return {
        "variant": variant, "compute_units": "CPU_AND_GPU",
        "operations": [
            {"op": kind, "outputs": [], "preferred": "gpu", "supported": ["gpu"], "cost_weight": w}
            for kind, w in ops
        ],
    }


def test_attention_cost_ranges_come_from_the_plans(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "plan-a-CPU_AND_GPU.json", plan("fp32-fused", [("ios18.scaled_dot_product_attention", 0.01)]))
    write(tmp_path / "plan-b-CPU_AND_GPU.json", plan("fp16-fused", [("ios18.scaled_dot_product_attention", 0.02)]))
    write(tmp_path / "plan-c-CPU_AND_GPU.json", plan("fp32-decomposed", [("ios18.matmul", 0.3), ("ios18.softmax", 0.1)]))
    text = render(tmp_path)
    assert "not comparable between fused and decomposed" in text
    assert "1.00% to 2.00%" in text and "40.00% to 40.00%" in text
    assert "every non-constant operation" in text
