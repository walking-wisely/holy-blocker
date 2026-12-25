from nsfwbench.load import paced


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def drive(rate, predict_seconds, until):
    clock, calls, waits = Clock(), [], []

    def predict():
        calls.append(clock.now)
        clock.now += predict_seconds

    def stop(timeout):
        waits.append(timeout)
        clock.now += timeout
        return clock.now >= until

    return paced(predict, rate, stop, clock), calls


def test_predicts_start_on_a_fixed_schedule():
    (scans, seconds), calls = drive(rate=2.0, predict_seconds=0.1, until=1.4)
    assert calls == [0.0, 0.5, 1.0]
    assert scans == 3 and seconds == 1.5


def test_rate_zero_runs_back_to_back():
    (scans, _), calls = drive(rate=0, predict_seconds=0.25, until=0.75)
    assert calls == [0.0, 0.25, 0.5] and scans == 3


def test_idle_predicts_nothing():
    stops = iter([False, False, True])
    assert paced(None, 1.0, lambda timeout: next(stops), Clock())[0] == 0
