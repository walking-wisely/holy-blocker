import math

import pytest

from nsfwbench.latency import max_prob_diff, measure, rotated_order


def test_every_item_runs_once_per_repeat_and_starts_move():
    order = rotated_order("abcdef", 3)
    assert [sorted(o) for o in order] == [list("abcdef")] * 3
    assert [o[0] for o in order] == ["a", "c", "e"]


def test_max_prob_diff_is_taken_after_softmax():
    assert max_prob_diff([0.0, math.log(3)], [0.5, 0.5]) == pytest.approx(0.25)


def test_max_prob_diff_keeps_nan():
    assert math.isnan(max_prob_diff([float("nan"), 0.0], [0.5, 0.5]))


class Clock:
    now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Reader:
    def __init__(self, log):
        self.log = log

    def snap(self):
        self.log.append("snap")

    def histograms(self, before, after):
        return {"ANE0 RD": [["1GB/s", 1]]}


def predictor(clock, log, name, seconds):
    def predict():
        log.append(name)
        clock.now += seconds

    return predict


def test_warm_up_is_outside_the_samples_and_the_counter_window():
    clock, log = Clock(), []
    windows = measure(
        {"a": predictor(clock, log, "a", 0.5)}, repeats=1, seconds=1.0, warmup=2,
        reader=Reader(log), clock=clock, sleep=clock.sleep,
    )
    assert log == ["a", "a", "snap", "a", "a", "snap"]
    assert windows["a"][0]["samples_s"] == [0.5, 0.5]
    assert windows["a"][0]["seconds"] == 1.0
    assert windows["a"][0]["histograms"] == {"ANE0 RD": [["1GB/s", 1]]}


def test_order_rotates_between_repeats():
    clock, log = Clock(), []
    measure(
        {n: predictor(clock, log, n, 1.0) for n in "ab"}, repeats=2, seconds=1.0, warmup=0,
        reader=None, clock=clock, sleep=clock.sleep,
    )
    assert log == ["a", "b", "b", "a"]


def test_without_a_reader_there_are_no_histograms():
    clock = Clock()
    windows = measure(
        {"a": predictor(clock, [], "a", 1.0)}, repeats=1, seconds=1.0, warmup=0,
        reader=None, clock=clock, sleep=clock.sleep,
    )
    assert windows["a"][0]["histograms"] == {}
