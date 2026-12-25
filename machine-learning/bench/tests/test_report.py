import json

from nsfwbench.report import render

MANIFEST = {
    "run_id": "r", "git": {"commit": "abc", "dirty": True}, "chip": "Apple M5",
    "memory_bytes": 1, "macos": {"version": "27", "build": "B"}, "xcode": "Xcode 27",
    "power": {"source": "AC Power", "low_power_mode": False}, "packages": {"torch": "2.7.0"},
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
