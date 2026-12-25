from pathlib import Path

from androidbench.parse import parse_benchmark, parse_peak_kb, strip_timings, verdict

FIXTURES = Path(__file__).parent / "fixtures"


def read(name):
    return (FIXTURES / name).read_text()


def test_timings_and_memory():
    parsed = parse_benchmark(read("benchmark_cpu.txt"))
    assert parsed["completed"]
    assert parsed["timings"]["inference_avg_ms"] == 665.80
    assert parsed["timings"]["init_ms"] == 173.22
    assert parsed["timings"]["inference_median_ms"] == 665.176
    assert parsed["memory"] == {"init_mb": 504.55, "overall_mb": 660.69, "peak_mb": None}


def test_cpu_partitions():
    nodes = parse_benchmark(read("benchmark_cpu.txt"))["nodes"]
    assert nodes == {"accelerator": 0, "xnnpack": 1251, "fallback": 48, "total": 1299, "delegates": ["TfLiteXNNPackDelegate"]}


def test_gpu_partitions_and_refused_ops():
    parsed = parse_benchmark(read("benchmark_gpu.txt"))
    assert parsed["nodes"]["accelerator"] == 91
    assert parsed["nodes"]["total"] == 1299
    assert parsed["gpu_backend"] == "OpenGL"
    refused = {(r["op"], r["reason"]): r["lines"] for r in parsed["unsupported"]}
    assert refused["DEQUANTIZE", ""] == 1
    assert sum(refused.values()) > 1
    assert all(r["reason"] in ("", "Tensor dimensions must be less than 5.") for r in parsed["unsupported"])


def test_verdicts():
    cpu = parse_benchmark(read("benchmark_cpu.txt"))
    gpu = parse_benchmark(read("benchmark_gpu.txt"))
    assert verdict(cpu, "cpu", 0) == "cpu"
    assert verdict(gpu, "gpu-fp16", 0) == "partial"
    assert verdict(cpu, "gpu", 0) == "cpu-only"
    assert verdict(cpu, "cpu", 1) == "failed"
    assert verdict(parse_benchmark("INFO: STARTING!\n"), "gpu", 0) == "failed"


def test_full_delegation():
    parsed = {"completed": True, "nodes": {"accelerator": 10, "total": 10}}
    assert verdict(parsed, "npu", 0) == "full"


def test_no_partition_report_is_unknown():
    assert verdict({"completed": True, "nodes": None}, "gpu", 0) == "unknown"


def test_strip_timings_keeps_memory_and_partitions():
    text = strip_timings(read("benchmark_gpu.txt"))
    for timing in ("count=", "Inference (", "Warmup (", "Model initialization", "Throughput", "session in"):
        assert timing not in text
    assert "Overall footprint" in text and "PARTITION_REPORT" in text
    assert parse_benchmark(text)["timings"] == {}


def test_peak_resident_memory_from_run_model():
    assert parse_peak_kb("I0000 1 run_model.cc:251] VmHWM:\t  783808 kB\n") == 783808
    assert parse_peak_kb("Model run completed") is None
