import pytest

from nsfwbench.energy import (
    HEADER,
    OnCharger,
    battery_counters,
    battery_watts,
    complete_window,
    mean_watts,
    parse_powermetrics,
    summarize_battery,
    summarize_power,
)


def plist(connected=False):
    return {
        "ExternalConnected": connected,
        "Serial": "secret",
        "PowerTelemetryData": {"SystemLoadAccumulatorCount": 7, "AccumulatedSystemLoad": 7000},
    }


def test_only_the_two_counters_are_taken():
    assert battery_counters(plist()) == (7, 7000)


def test_counters_on_the_charger_are_refused():
    with pytest.raises(OnCharger):
        battery_counters(plist(connected=True))


def test_watts_are_the_accumulated_milliwatts_per_count():
    assert battery_watts([[0.0, 10, 10_000], [60.0, 20, 40_000], [120.0, 30, 90_000]]) == 4.0


def sample(cpu, gpu, ane):
    return (
        f"{HEADER} (date) (1000ms elapsed) ***\n\nCPU Power: {cpu} mW\nGPU Power: {gpu} mW\n"
        f"ANE Power: {ane} mW\nCombined Power (CPU + GPU + ANE): {cpu + gpu + ane} mW\n\n"
        f"**** GPU usage ****\nGPU Power: {gpu} mW\n"
    )


def test_each_sample_gives_one_value_per_rail():
    text = "Machine model: x\n" + sample(2000, 400, 0) + sample(1000, 200, 100)
    assert parse_powermetrics(text) == [
        {"CPU": 2000, "GPU": 400, "ANE": 0, "Combined": 2400},
        {"CPU": 1000, "GPU": 200, "ANE": 100, "Combined": 1300},
    ]
    assert mean_watts(parse_powermetrics(text)) == {"CPU": 1.5, "GPU": 0.3, "ANE": 0.05, "Combined": 1.85}


def test_a_missing_rail_is_an_error():
    with pytest.raises(ValueError, match="ANE"):
        mean_watts([{"CPU": 1, "GPU": 1, "Combined": 2}])
    with pytest.raises(ValueError):
        mean_watts([])


def test_the_window_skips_samples_in_progress_at_either_end():
    samples = list("abcdefg")
    assert complete_window(samples[:5], start=2, n=2) is None
    assert complete_window(samples[:6], start=2, n=2) == ["d", "e"]


def run(condition, repeat, **values):
    return {"condition": condition, "repeat": repeat, "seconds": 10.0, "scans": 0 if condition == "idle" else 20, **values}


def test_battery_extra_is_paired_with_the_idle_of_the_same_repeat():
    found = summarize_battery([
        run("idle", 0, watts=4.0), run("ne", 0, watts=5.0),
        run("ne", 1, watts=9.0), run("idle", 1, watts=6.0),
    ])
    assert found["idle"] == {"repeats": 2, "watts": 5.0, "min": 4.0, "max": 6.0}
    assert found["ne"]["scan_rate"] == 2.0
    assert found["ne"]["extra"] == {"mean": 2.0, "min": 1.0, "max": 3.0}
    assert found["ne"]["joules_per_scan"] == pytest.approx(1.0)


def rails(cpu, gpu, ane):
    return {"mean_w": {"CPU": cpu, "GPU": gpu, "ANE": ane, "Combined": cpu + gpu + ane}}


def test_power_energy_ignores_the_cpu_rail():
    found = summarize_power([run("idle", 0, **rails(4.0, 0.1, 0.0)), run("ne", 0, **rails(1.0, 0.1, 0.5))])
    assert found["ne"]["extra"]["mean"] == pytest.approx(0.5)
    assert found["ne"]["joules_per_scan"] == pytest.approx(0.25)
    assert found["ne"]["rails"]["CPU"] == 1.0


def test_a_condition_without_its_idle_has_no_extra():
    found = summarize_battery([run("idle", 0, watts=4.0), run("ne", 1, watts=5.0)])
    assert "extra" not in found["ne"]
