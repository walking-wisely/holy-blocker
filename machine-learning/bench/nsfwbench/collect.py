"""Runs the load process and reads the power sources around it. macOS only."""

import contextlib
import json
import os
import plistlib
import secrets
import shlex
import signal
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
from .manifest import power_source, run_command

BENCH = Path(__file__).resolve().parents[1]
PROMPT = "Holy Blocker bench: read power usage with powermetrics"
ROOT_PARENT = Path("/private/var/tmp")


@contextlib.contextmanager
def interruptible():
    """Turns Ctrl-C, SIGTERM and SIGHUP into an exception so that cleanup runs."""

    def stop(number, frame):
        raise KeyboardInterrupt(signal.Signals(number).name)

    previous = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


class SleepGuard:
    """The monotonic clock stands still while a Mac sleeps and the wall clock does not."""

    def __init__(self, wall=time.time, monotonic=time.monotonic):
        self.wall, self.monotonic = wall, monotonic
        self.reset()

    def reset(self) -> None:
        self.start = self.wall(), self.monotonic()

    def check(self) -> None:
        slept = (self.wall() - self.start[0]) - (self.monotonic() - self.start[1])
        if slept > 5:
            raise RuntimeError(f"the Mac slept for about {slept:.0f} s, so this window is not usable")
        self.reset()


@contextlib.contextmanager
def awake():
    process = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
    try:
        yield SleepGuard()
        if process.poll() is not None:
            raise RuntimeError("caffeinate stopped during the run")
    finally:
        process.terminate()
        process.wait()


def require_source(expected: str, current: str) -> None:
    if current != expected:
        raise RuntimeError(f"the power source changed from {expected} to {current}")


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
    write(document)
    with interruptible(), awake() as guard:
        time.sleep(8)
        subprocess.run(["pmset", "displaysleepnow"], check=True)
        for repeat, condition in planned:
            package, units = _model(packages, condition)
            guard.reset()
            read_battery()
            with load_process(package, units, rate, seed) as load:
                time.sleep(settle)
                # The counter publishes about once a minute, so a window starts and ends on an update.
                count, total = _next_update(read_battery()[0])
                start = time.monotonic()
                samples = [[0.0, count, total]]
                while samples[-1][0] < seconds:
                    count, total = _next_update(count)
                    samples.append([time.monotonic() - start, count, total])
            guard.check()
            document["runs"].append(
                {"condition": condition, "repeat": repeat, **load, "watts": battery_watts(samples), "samples": samples}
            )
            write(document)
            print(f"{len(document['runs'])}/{len(planned)} {condition}: {document['runs'][-1]['watts']:.3f} W", flush=True)


def sampler_shell(folder, stop, parent: int, limit: int, tool: str = "/usr/bin/powermetrics") -> str:
    """Runs as root. It writes only inside `folder`, which it must create itself.

    mkdir fails on anything already there, a symlink included, and in a sticky directory nobody
    else can replace what root created.
    """
    folder, stop, tool = (shlex.quote(str(v)) for v in (folder, stop, tool))
    wanted = f"[ ! -e {stop} ] && kill -0 {int(parent)} 2>/dev/null"
    cleanup = f'[ -n "$P" ] && kill $P 2>/dev/null && wait $P; rm -rf {folder}'
    return (
        f"{wanted} || exit 0; umask 022; mkdir {folder} || exit 1; "
        f"P=; trap {shlex.quote(cleanup)} EXIT; trap 'exit 1' HUP INT TERM; "
        f"{tool} --samplers cpu_power,gpu_power,ane_power -i 1000 -b 1 -n {int(limit)} "
        f"> {folder}/powermetrics.txt & P=$!; "
        f"while kill -0 $P 2>/dev/null && {wanted}; do sleep 1; done; [ -e {stop} ]"
    )


def applescript(shell: str) -> str:
    # AppleScript has no \u escapes.
    quoted = json.dumps(shell, ensure_ascii=False)
    return f'do shell script {quoted} with prompt "{PROMPT}" with administrator privileges'


def stop_sampler(process, root: Path, stop: Path, timeout: float = 30.0) -> None:
    """The stop file stays unless the privileged shell, which removes `root` on exit, is gone."""
    stop.touch()
    if not root.exists() and process.poll() is None:
        process.terminate()
    deadline = time.monotonic() + timeout
    while root.exists() or process.poll() is None:
        if time.monotonic() > deadline:
            print(f"powermetrics may still be running; leaving {stop} in place to stop it", file=sys.stderr)
            return
        time.sleep(0.2)
    stop.unlink(missing_ok=True)


class Sampler:
    """One administrator dialog starts powermetrics for the whole run."""

    def __init__(self, folder: Path, limit: int):
        self.root = ROOT_PARENT / f"holy-blocker-power-{secrets.token_hex(8)}"
        self.log, self.stop = self.root / "powermetrics.txt", folder / "powermetrics.stop"
        self.copy = folder / "powermetrics.txt"
        script = applescript(sampler_shell(self.root, self.stop.resolve(), os.getpid(), limit))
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
        try:
            raw = self.log.read_bytes()
        except FileNotFoundError:
            return []
        self.copy.write_bytes(raw)
        return parse_powermetrics(raw.decode(errors="replace"))

    def window(self, n: int) -> list[dict]:
        start = len(self._samples())
        while (found := complete_window(self._samples(), start, n)) is None:
            self._check()
            time.sleep(1)
        return found

    def close(self) -> None:
        try:
            self._samples()
        finally:
            stop_sampler(self.process, self.root, self.stop)


def power(packages: dict, folder: Path, *, rate, seconds, repeats, settle, seed, document: dict, write) -> None:
    planned = schedule(repeats)
    n = round(seconds)
    write(document)
    with interruptible(), awake() as guard:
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
                guard.reset()
                require_source(document["power_source"], power_source(run_command)["source"])
                with load_process(package, units, rate, seed) as load:
                    time.sleep(settle)
                    samples = sampler.window(n)
                require_source(document["power_source"], power_source(run_command)["source"])
                guard.check()
                document["runs"].append(
                    {"condition": condition, "repeat": repeat, **load, "mean_w": mean_watts(samples), "samples_mw": samples}
                )
                write(document)
                print(f"{len(document['runs'])}/{len(planned)} {condition}", flush=True)
        finally:
            sampler.close()
