from androidbench.report import render_host, render_run

ROW = {
    "variant": "fp16-fused",
    "backend": "gpu",
    "verdict": "partial",
    "nodes": {"accelerator": 91, "total": 1299},
    "unsupported": [{"op": "RESHAPE", "reason": "Tensor dimensions must be less than 5.", "lines": 72}],
    "timings": {"inference_median_ms": 12.5, "init_ms": 100.0},
    "memory": {"overall_mb": 700.0, "peak_mb": None},
    "functional": {"max_abs_prob_diff": 2e-06, "peak_rss_kb": 1048576},
}
DEVICE = {"soc_manufacturer": "QTI", "soc_model": "SM8650", "android_release": "15", "emulator": False}


def test_run_table():
    text = render_run({"device": DEVICE}, {"runs": [ROW], "skipped": [{"backend": "npu", "reason": "no vendor"}]})
    assert "SM8650" in text and "91 / 1299" in text and "12.5" in text
    assert "RESHAPE" in text and "npu: no vendor" in text


def test_emulator_report_has_no_time_columns():
    text = render_run({"device": {**DEVICE, "emulator": True}}, {"runs": [ROW], "skipped": []})
    assert "Emulator" in text
    assert "12.5" not in text and " ms" not in text
    assert "700" in text


def test_failed_row_shows_error():
    row = {"variant": "v", "backend": "gpu", "verdict": "failed", "error": "boom"}
    assert "boom" in render_run({"device": DEVICE}, {"runs": [row], "skipped": []})


def test_output_check_failure_is_listed():
    row = {**ROW, "functional": {"error": "non-finite output"}}
    text = render_run({"device": DEVICE}, {"runs": [row], "skipped": []})
    assert "gpu output check: non-finite output" in text


def test_peak_memory_in_table():
    assert "1024.0" in render_run({"device": DEVICE}, {"runs": [ROW], "skipped": []})


def test_host_table():
    text = render_host({"chip": "Apple M5"}, {"threads": 4, "results": [{"name": "torch-fused-fp32", "median_ms": 100.0, "min_ms": 99.0, "max_ms": 101.0, "runs": 9}]})
    assert "Apple M5" in text and "torch-fused-fp32" in text and "not phone" in text
