import pytest

from androidbench.plan import benchmark_args, npu_plan, run_model_args


def args_for(backend):
    return benchmark_args("m.tflite", backend, "/d", threads=4, runs=30, warmup=2)


def test_cpu_and_gpu_args():
    cpu = args_for("cpu")
    assert "--num_threads=4" in cpu and "--use_gpu=true" not in cpu
    assert "--print_partition_report=true" in cpu
    gpu = args_for("gpu-fp32")
    assert "--use_gpu=true" in gpu and "--gpu-precision=fp32" in gpu


def test_npu_args_point_at_the_pushed_folder():
    args = args_for("npu")
    assert "--use_npu=true" in args
    assert "--dispatch_library_path=/d" in args
    assert "--compiler_plugin_library_path=/d" in args
    assert "--compiler_cache_path=/d/npu-cache" in args


def test_run_model_flags_follow_the_backend():
    assert run_model_args("m", "gpu-fp16", "/d")[2:4] == ["--accelerator=gpu", "--gpu_precision=fp16"]
    assert "--accelerator=cpu" in run_model_args("m", "cpu", "/d")
    assert "--compiler_cache_dir=/d/npu-cache" in run_model_args("m", "npu", "/d")


def test_unknown_backend():
    with pytest.raises(ValueError):
        benchmark_args("m", "dsp", "/d", threads=1, runs=1, warmup=1)


def test_npu_plan():
    assert npu_plan(None, has_vendor_libs=False)["skip"]
    assert "ahead of time" in npu_plan("google_tensor", has_vendor_libs=False)["skip"]
    assert "--vendor-libs" in npu_plan("qualcomm", has_vendor_libs=False)["skip"]
    assert npu_plan("qualcomm", has_vendor_libs=True)["files"] == [
        "libLiteRtCompilerPlugin_Qualcomm.so",
        "libLiteRtDispatch_Qualcomm.so",
    ]
    assert not npu_plan("mediatek", has_vendor_libs=False).get("skip")
