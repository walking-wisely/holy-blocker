from nsfwbench.manifest import build_manifest, git_state, power_source

OUTPUTS = {
    ("git", "rev-parse", "HEAD"): "abc123\n",
    ("git", "status", "--porcelain", "--", ".", ":(exclude)machine-learning/bench/results"): "",
    ("sysctl", "-n", "machdep.cpu.brand_string"): "Apple M5\n",
    ("sysctl", "-n", "hw.memsize"): "25769803776\n",
    ("sw_vers", "-productVersion"): "27.2.1\n",
    ("sw_vers", "-buildVersion"): "26B131\n",
    ("xcodebuild", "-version"): "Xcode 27.3\nBuild version 27C47\n",
    ("pmset", "-g", "batt"): "Now drawing from 'AC Power'\n -InternalBattery-0 (id=123)\t97%;\n",
    ("pmset", "-g"): " sleep 1\n lowpowermode         0\n",
}


def run(args, cwd=None):
    return OUTPUTS[tuple(args)]


def test_dirty_flag_follows_porcelain_output():
    assert git_state(run, "/r") == {"commit": "abc123", "dirty": False}
    dirty = lambda args, cwd=None: " M x\n" if "status" in args else "abc123\n"
    assert git_state(dirty, "/r")["dirty"] is True


def test_power_source_omits_battery_identifiers():
    assert power_source(run) == {"source": "AC Power", "low_power_mode": False}


def test_manifest_records_environment_and_model():
    m = build_manifest(
        run=run, repo="/r", argv=["all"], packages={"torch": "2.7.0"},
        lock_sha256="f" * 64, model={"revision": "r1"}, run_id="id",
    )
    assert m["git"]["commit"] == "abc123"
    assert m["chip"] == "Apple M5"
    assert m["memory_bytes"] == 25769803776
    assert m["macos"] == {"version": "27.2.1", "build": "26B131"}
    assert m["xcode"] == "Xcode 27.3 (27C47)"
    assert m["packages"] == {"torch": "2.7.0"}
    assert m["model"] == {"revision": "r1"}
    assert m["arguments"] == ["all"]
    assert "123" not in str(m["power"])


def test_missing_xcode_is_recorded_not_fatal():
    def no_xcode(args, cwd=None):
        if args[0] == "xcodebuild":
            raise FileNotFoundError
        return run(args, cwd)

    m = build_manifest(
        run=no_xcode, repo="/r", argv=[], packages={}, lock_sha256="", model={}, run_id="id"
    )
    assert m["xcode"] is None
