import copy
import gc
import math
import weakref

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
    def load():
        log.append(f"load {name}")

        def predict():
            log.append(name)
            clock.now += seconds

        return predict, {"variant": name, "compute_units": "u"}

    return load


def run(loaders, clock, *, repeats=1, seconds=1.0, warmup=0, reader=None, writes=None):
    document = {"results": [], "failed": []}
    measure(
        loaders, repeats=repeats, seconds=seconds, warmup=warmup, reader=reader, document=document,
        write=lambda d: writes is not None and writes.append(copy.deepcopy(d)), clock=clock, sleep=clock.sleep,
    )
    return document


def windows(document, variant):
    return next(r for r in document["results"] if r["variant"] == variant)["windows"]


def test_warm_up_is_outside_the_samples_and_the_counter_window():
    clock, log = Clock(), []
    found = run({("a", "u"): predictor(clock, log, "a", 0.5)}, clock, warmup=2, reader=Reader(log))
    assert log == ["load a", "a", "a", "snap", "a", "a", "snap"]
    window = windows(found, "a")[0]
    assert window["samples_s"] == [0.5, 0.5]
    assert window["seconds"] == 1.0
    assert window["histograms"] == {"ANE0 RD": [["1GB/s", 1]]}


def test_order_rotates_and_each_window_loads_its_own_model():
    clock, log = Clock(), []
    found = run({(n, "u"): predictor(clock, log, n, 1.0) for n in "ab"}, clock, repeats=2)
    assert log == ["load a", "a", "load b", "b", "load b", "b", "load a", "a"]
    assert [w["repeat"] for w in windows(found, "a")] == [0, 1]


def test_only_one_model_is_alive_at_a_time():
    clock, alive, most = Clock(), [], []

    def loader(name):
        def load():
            class Predict:
                def __call__(self):
                    clock.now += 1.0

            predict = Predict()
            alive.append(weakref.ref(predict))
            gc.collect()
            most.append(sum(r() is not None for r in alive))
            return predict, {"variant": name, "compute_units": "u"}

        return load

    run({(n, "u"): loader(n) for n in "abc"}, clock, repeats=2)
    assert max(most) == 1


def test_without_a_reader_there_are_no_histograms():
    clock = Clock()
    found = run({("a", "u"): predictor(clock, [], "a", 1.0)}, clock)
    assert windows(found, "a")[0]["histograms"] == {}


def test_the_document_is_written_after_every_window():
    clock, writes = Clock(), []
    run({(n, "u"): predictor(clock, [], n, 1.0) for n in "ab"}, clock, writes=writes)
    assert [len(d["results"]) for d in writes] == [1, 2]


def test_one_failure_keeps_the_others_and_is_not_retried():
    clock, log, writes = Clock(), [], []

    def broken():
        log.append("load broken")
        raise RuntimeError("boom")

    found = run(
        {("broken", "u"): broken, ("a", "u"): predictor(clock, log, "a", 1.0)}, clock,
        repeats=2, writes=writes,
    )
    assert found["failed"] == [{"variant": "broken", "compute_units": "u", "error": "RuntimeError: boom"}]
    assert log.count("load broken") == 1
    assert len(windows(found, "a")) == 2
    assert writes[-1] == found
