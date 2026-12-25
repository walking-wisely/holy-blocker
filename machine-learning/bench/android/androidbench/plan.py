"""Which binaries and flags each backend needs."""

_VENDOR_SUFFIX = {"qualcomm": "Qualcomm", "mediatek": "MediaTek"}


BACKENDS = ("cpu", "gpu-fp16", "gpu-fp32", "npu")


def _split(backend: str) -> tuple[str, str | None]:
    if backend not in BACKENDS:
        raise ValueError(f"unknown backend {backend}")
    unit, _, precision = backend.partition("-")
    return unit, precision or None


def benchmark_args(model, backend, directory, *, threads, runs, warmup) -> list[str]:
    unit, precision = _split(backend)
    args = [
        "./benchmark_model",
        f"--graph={model}",
        f"--num_runs={runs}",
        f"--warmup_runs={warmup}",
        f"--num_threads={threads}",
        "--print_partition_report=true",
    ]
    if unit == "gpu":
        args += ["--use_gpu=true", f"--gpu-precision={precision}"]
    if unit == "npu":
        args += [
            "--use_npu=true",
            f"--dispatch_library_path={directory}",
            f"--compiler_plugin_library_path={directory}",
            f"--compiler_cache_path={directory}/npu-cache",
        ]
    return args


def run_model_args(model, backend, directory) -> list[str]:
    unit, precision = _split(backend)
    args = ["./run_model", f"--graph={model}", f"--accelerator={unit}"]
    if precision:
        args.append(f"--gpu_precision={precision}")
    args += [f"--input_dir={directory}", f"--output_dir={directory}/out"]
    args.append(f"--dispatch_library_dir={directory if unit == 'npu' else ''}")
    if unit == "npu":
        args += [f"--compiler_plugin_library_dir={directory}", f"--compiler_cache_dir={directory}/npu-cache"]
    return args


def npu_plan(vendor: str | None, *, has_vendor_libs: bool) -> dict:
    if vendor is None:
        return {"skip": "LiteRT ships no NPU runtime for this chip vendor"}
    if vendor == "google_tensor":
        return {"skip": "Google Tensor takes only models compiled ahead of time, which this bench does not build"}
    if vendor == "qualcomm" and not has_vendor_libs:
        return {"skip": "Qualcomm needs the QNN libraries from the QAIRT SDK, pass --vendor-libs"}
    suffix = _VENDOR_SUFFIX[vendor]
    return {"files": [f"libLiteRtCompilerPlugin_{suffix}.so", f"libLiteRtDispatch_{suffix}.so"]}
