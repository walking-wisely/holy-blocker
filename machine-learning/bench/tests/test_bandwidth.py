import pytest

from nsfwbench.bandwidth import estimate, traffic_per_predict


def hist(*counts):
    return [[f"  {4 * (i + 1)}GB/s", c] for i, c in enumerate(counts)]


def test_labels_are_upper_bucket_edges():
    assert estimate(hist(1, 1, 0, 0)) == {"low_gbs": 2.0, "high_gbs": 6.0, "top_share": 0.0, "samples": 2}


def test_top_bucket_share_is_reported():
    assert estimate(hist(3, 0, 0, 1))["top_share"] == 0.25


@pytest.mark.parametrize("histogram", [None, [], [["idle", 4]]])
def test_no_usable_histogram(histogram):
    assert estimate(histogram) is None


def test_bytes_per_predict():
    window = {"AGX RD": hist(0, 10), "AMCC RD": hist(0, 10)}
    found = traffic_per_predict(window, "AGX RD", seconds=2.0, predicts=100)
    assert found["low_mb"] == pytest.approx(80.0)
    assert found["high_mb"] == pytest.approx(160.0)
    assert found["coverage"] == 1.0


def test_missing_samples_may_be_idle_time_so_they_lower_the_low_bound():
    window = {"AGX RD": hist(0, 5), "AMCC RD": hist(0, 10)}
    found = traffic_per_predict(window, "AGX RD", seconds=2.0, predicts=100)
    assert found["low_mb"] == pytest.approx(40.0)
    assert found["high_mb"] == pytest.approx(160.0)
    assert found["coverage"] == 0.5


def test_missing_channel():
    assert traffic_per_predict({}, "ANE0 RD", seconds=1.0, predicts=1) is None


def test_a_channel_without_samples_counts_as_at_most_one_bucket():
    window = {"ANE0 RD": hist(0, 0), "AMCC RD": hist(0, 10)}
    found = traffic_per_predict(window, "ANE0 RD", seconds=2.0, predicts=100)
    assert found["low_mb"] == 0.0
    assert found["high_mb"] == pytest.approx(80.0)
    assert found["coverage"] == 0.0


@pytest.mark.parametrize("reference", [{}, {"AMCC RD": hist(0, 0)}])
def test_coverage_is_unknown_without_the_memory_controller(reference):
    found = traffic_per_predict({"ANE0 RD": hist(0, 5), **reference}, "ANE0 RD", seconds=2.0, predicts=100)
    assert found["coverage"] is None
    assert found["low_mb"] == 0.0
    assert found["high_mb"] == pytest.approx(160.0)
