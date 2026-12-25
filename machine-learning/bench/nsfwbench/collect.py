"""Runs the load process and reads the power sources around it. macOS only."""

import contextlib
import json
import plistlib
import shlex
import subprocess
import sys
import time
from pathlib import Path

from .energy import (
    CONDITIONS,
    battery_counters,
    battery_watts,
    complete_window,
    mean_watts,
    parse_powermetrics,
)
from .latency import rotated_order

BENCH = Path(__file__).resolve().parents[1]
PROMPT = "Holy Blocker bench: read power usage with powermetrics"


@contextlib.contextmanager
def load_process(package, units: str, rate: float, seed: int):
    """Yields a dict that holds the scan count and seconds once the block ends."""
    command = [sys.executable, "-m", "nsfwbench.load", str(rate), str(seed)]
    command += [str(package), units] if package else []
    process = subprocess.Popen(command, cwd=BENCH, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        while (line := process.stdout.readline().strip()) != "ready":
            if not line and process.poll() is not None:
                raise RuntimeError(f"the model process exited with {process.returncode}")
        done = {}
        yield done
        output = process.communicate("stop\n")[0]
        if process.returncode:
            raise RuntimeError(f"the model process exited with {process.returncode}")
        done.update(json.loads(output.strip().splitlines()[-1]))
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def schedule(repeats: int) -> list[tuple[int, str]]:
    return [(repeat, name) for repeat, order in enumerate(rotated_order(CONDITIONS, repeats)) for name in order]


def _model(packages: dict, condition: str) -> tuple:
    if CONDITIONS[condition] is None:
        return None, "-"
    variant, units = CONDITIONS[condition]
    return packages[variant], units


def read_battery() -> tuple[int, int]:
    found = subprocess.run(["ioreg", "-rw0", "-a", "-c", "AppleSmartBattery"], capture_output=True, check=True)
    return battery_counters(plistlib.loads(found.stdout)[0])


def _next_update(previous: int) -> tuple[int, int]:
    deadline = time.monotonic() + 600
    while (now := read_battery())[0] == previous:
        if time.monotonic() > deadline:
            raise RuntimeError("the power counter has not updated for 10 minutes")
        time.sleep(1)
    return now


def battery(packages: dict, *, rate, seconds, repeats, settle, seed, document: dict, write) -> None:
    planned = schedule(repeats)
    print(
        f"about {len(planned) * (seconds + settle + 60) / 60:.0f} minutes; the screen turns off now, "
        "leave the lid open and do not touch",
        flush=True,
    )
    time.sleep(8)
    subprocess.run(["pmset", "displaysleepnow"], check=True)
    for repeat, condition in planned:
        package, units = _model(packages, condition)
        with load_process(package, units, rate, seed) as load:
            time.sleep(settle)
            # The counter publishes about once a minute, so a window starts and ends on an update.
            count, total = _next_update(read_battery()[0])
            start = time.monotonic()
            samples = [[0.0, count, total]]
            while samples[-1][0] < seconds:
                count, total = _next_update(count)
                samples.append([time.monotonic() - start, count, total])
        document["runs"].append(
            {"condition": condition, "repeat": repeat, **load, "watts": battery_watts(samples), "samples": samples}
        )
        write(document)
        print(f"{len(document['runs'])}/{len(planned)} {condition}: {document['runs'][-1]['watts']:.3f} W", flush=True)


def sampler_shell(log, stop, limit: int) -> str:
    log, stop = shlex.quote(str(log)), shlex.quote(str(stop))
    return (
        f"/usr/bin/powermetrics --samplers cpu_power,gpu_power,ane_power -i 1000 -b 1 -n {limit} "
        f"> {log} & P=$!; while kill -0 $P 2>/dev/null && [ ! -e {stop} ]; do sleep 1; done; "
        f"kill $P 2>/dev/null; wait $P; [ -e {stop} ]"
    )


def applescript(shell: str) -> str:
    # AppleScript has no \u escapes.
    quoted = json.dumps(shell, ensure_ascii=False)
    return f'do shell script {quoted} with prompt "{PROMPT}" with administrator privileges'


class Sampler:
    """One administrator dialog starts powermetrics for the whole run; a stop file ends it."""

    def __init__(self, folder: Path, limit: int):
        self.log, self.stop = folder / "powermetrics.txt", folder / "powermetrics.stop"
        script = applescript(sampler_shell(self.log, self.stop, limit))
        self.process = subprocess.Popen(["osascript", "-e", script])
        try:
            while not self._samples():
                self._check()
                time.sleep(1)
        except BaseException:
            self.close()
            raise

    def _check(self) -> None:
        if self.process.poll() is not None:
            raise RuntimeError(f"powermetrics stopped early (exit {self.process.returncode}); was the dialog cancelled?")

    def _samples(self) -> list[dict]:
        return parse_powermetrics(self.log.read_text(errors="replace")) if self.log.exists() else []

    def window(self, n: int) -> list[dict]:
        start = len(self._samples())
        while (found := complete_window(self._samples(), start, n)) is None:
            self._check()
            time.sleep(1)
        return found

    def close(self) -> None:
        self.stop.touch()
        self.process.wait()
        self.stop.unlink(missing_ok=True)


def power(packages: dict, folder: Path, *, rate, seconds, repeats, settle, seed, document: dict, write) -> None:
    planned = schedule(repeats)
    n = round(seconds)
    sampler = Sampler(folder, limit=len(planned) * (n + round(settle) + 30) + 60)
    try:
        with load_process(*_model(packages, "ne"), 0, seed):
            time.sleep(3)
            busy = mean_watts(sampler.window(10))["ANE"]
        if not busy:
            raise RuntimeError("powermetrics reports no Neural Engine power while it is busy")
        print(f"probe: ANE {busy:.3f} W while busy", flush=True)
        for repeat, condition in planned:
            package, units = _model(packages, condition)
            with load_process(package, units, rate, seed) as load:
                time.sleep(settle)
                samples = sampler.window(n)
            document["runs"].append(
                {"condition": condition, "repeat": repeat, **load, "mean_w": mean_watts(samples), "samples_mw": samples}
            )
            write(document)
            print(f"{len(document['runs'])}/{len(planned)} {condition}", flush=True)
    finally:
        sampler.close()
