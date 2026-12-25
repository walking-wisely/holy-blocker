import json

from nsfwbench import report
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


def latency(traffic, histograms):
    window = {"repeat": 0, "seconds": 1.0, "samples_s": [0.010, 0.020, 0.030], "histograms": histograms}
    return {
        "settings": {"repeats": 1, "seconds": 1.0, "warmup": 5},
        "traffic": traffic,
        "results": [{"variant": "v", "compute_units": "CPU_AND_NE", "max_abs_prob_diff": 0.002, "windows": [window]}],
        "skipped": [{"variant": "broken", "reason": "failed"}],
    }


def test_latency_table(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    full = [["1GB/s", 0], ["2GB/s", 10]]
    write(tmp_path / "latency.json", latency(
        {"status": "ok"}, {k: full for k in ("ANE0 RD", "ANE0 WR", "AMCC RD", "AMCC WR")}))
    text = render(tmp_path)
    assert "20.00" in text and "2.00e-03" in text
    assert "333 to 667+" in text and "100.00%" in text
    assert "other processes" in text and "estimate" in text
    assert "broken" in text


def test_latency_without_counters(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "latency.json", latency({"status": "unavailable", "reason": "no PMP channel"}, {}))
    text = render(tmp_path)
    assert "DRAM traffic: unavailable (no PMP channel)" in text and "20.00" in text


def row(text):
    return next(line for line in text.splitlines() if line.startswith("| v | CPU_AND_NE"))


FULL = [["1GB/s", 0], ["2GB/s", 10]]
IDLE = [["1GB/s", 0], ["2GB/s", 0]]


def test_a_unit_channel_without_samples_shows_zero_coverage(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "latency.json", latency(
        {"status": "ok"}, {"ANE0 RD": IDLE, "ANE0 WR": IDLE, "AMCC RD": FULL, "AMCC WR": FULL}))
    cells = row(render(tmp_path))
    assert "| 0 to 333 |" in cells and cells.endswith("| 0.00% |")


def test_coverage_is_unknown_without_the_memory_controller(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "latency.json", latency({"status": "ok"}, {"ANE0 RD": FULL, "ANE0 WR": FULL}))
    assert row(render(tmp_path)).endswith("| unknown |")


def test_latency_report_states_its_limits_and_failures(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    data = latency({"status": "ok"}, {})
    data["failed"] = [{"variant": "w", "compute_units": "CPU_AND_NE", "error": "RuntimeError: boom"}]
    data["results"].append({"variant": "z", "compute_units": "CPU_AND_NE", "max_abs_prob_diff": 0.0, "windows": []})
    write(tmp_path / "latency.json", data)
    text = render(tmp_path)
    assert "32 GB/s" in text and "compare compute units on" in text
    assert "requested" in text and "pause" in text
    assert "w, CPU_AND_NE: RuntimeError: boom" in text


def test_power_summary_reports_accelerator_rails_over_idle(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "power.json", {
        "settings": {"rate": 1.0, "seconds": 60, "repeats": 1, "settle": 15},
        "power_source": "Battery Power",
        "runs": [
            {"condition": "idle", "repeat": 0, "scans": 0, "seconds": 10.0,
             "mean_w": {"CPU": 3.0, "GPU": 0.01, "ANE": 0.0, "Combined": 3.01}},
            {"condition": "ne", "repeat": 0, "scans": 10, "seconds": 10.0,
             "mean_w": {"CPU": 2.0, "GPU": 0.01, "ANE": 0.25, "Combined": 2.26}},
        ],
    })
    text = render(tmp_path)
    assert "| ne |" in text and "+0.250" in text and "0.250 J" in text
    assert "-0.750" not in text


def test_battery_summary(tmp_path):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "battery.json", {
        "settings": {"rate": 4.0, "seconds": 180, "repeats": 1, "settle": 45},
        "runs": [
            {"condition": "idle", "repeat": 0, "scans": 0, "seconds": 10.0, "watts": 5.0},
            {"condition": "gpu", "repeat": 0, "scans": 40, "seconds": 10.0, "watts": 7.0},
        ],
    })
    text = render(tmp_path)
    assert "whole machine" in text and "+2.000" in text and "0.500 J" in text


def battery_run(tmp_path, ne_watts):
    write(tmp_path / "manifest.json", MANIFEST)
    write(tmp_path / "battery.json", {
        "settings": {"rate": 4.0, "seconds": 180, "repeats": 3, "settle": 45},
        "runs": [
            {"condition": "idle", "repeat": 0, "scans": 0, "seconds": 10.0, "watts": 5.0},
            {"condition": "ne", "repeat": 0, "scans": 30, "seconds": 10.0, "watts": ne_watts},
        ],
    })
    return render(tmp_path)


def test_a_partial_run_is_marked_with_its_repeats_and_achieved_rate(tmp_path):
    text = battery_run(tmp_path, 6.0)
    assert "Incomplete run:** 2 of 12 windows" in text
    assert "| ne | 1 | 3.00 |" in text


def test_a_negative_cost_per_scan_is_not_printed_as_a_result(tmp_path):
    text = battery_run(tmp_path, 4.0)
    assert "invalid: not above idle" in text and "-0.333 J" not in text


def test_repeats_without_an_idle_window_are_shown():
    assert report._repeats_cell({"repeats": 2, "paired": 1}) == "2 (1 with idle)"
    assert report._repeats_cell({"repeats": 2, "paired": 2}) == "2"
    assert report._repeats_cell({"repeats": 1}) == "1"
