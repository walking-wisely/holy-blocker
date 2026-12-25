from androidbench.device import describe, npu_vendor, parse_battery, parse_thermal

PROPS = {
    "ro.kernel.qemu": "",
    "ro.hardware": "qcom",
    "ro.soc.manufacturer": "QTI",
    "ro.soc.model": "SM8650",
    "ro.board.platform": "pineapple",
    "ro.build.version.release": "15",
    "ro.build.version.sdk": "35",
    "ro.product.cpu.abi": "arm64-v8a",
    "ro.serialno": "SECRET123",
}


def shell(props):
    def run(command):
        if command.startswith("getprop "):
            return props.get(command.split()[1], "") + "\n"
        return "MemTotal:        8000000 kB\n"

    return run


def test_describe_holds_no_identifier():
    device = describe(shell(PROPS))
    assert device["soc_model"] == "SM8650"
    assert device["android_release"] == "15"
    assert device["memory_kb"] == 8000000
    assert not device["emulator"]
    assert "SECRET123" not in str(device)


def test_emulator_detection():
    assert describe(shell({**PROPS, "ro.kernel.qemu": "1"}))["emulator"]
    assert describe(shell({**PROPS, "ro.hardware": "ranchu"}))["emulator"]


def test_npu_vendor():
    assert npu_vendor("QTI") == "qualcomm"
    assert npu_vendor("Qualcomm") == "qualcomm"
    assert npu_vendor("Mediatek") == "mediatek"
    assert npu_vendor("Google") == "google_tensor"
    assert npu_vendor("Samsung") is None
    assert npu_vendor("") is None


def test_battery_and_thermal():
    dump = "  AC powered: false\n  USB powered: true\n  Wireless powered: false\n  level: 81\n  temperature: 305\n"
    assert parse_battery(dump) == {"level": 81, "temperature_c": 30.5, "powered": ["USB"]}
    assert parse_thermal("IsStatusOverride: false\nThermal Status: 2\n") == 2
    assert parse_thermal("nothing") is None
