import os
import signal
import subprocess
import time

import pytest

from nsfwbench import collect
from nsfwbench.collect import (
    SleepGuard,
    applescript,
    interruptible,
    require_source,
    sampler_shell,
    stop_sampler,
)


@pytest.fixture
def fake(tmp_path):
    """A stand-in for powermetrics, run unprivileged, that records its pid."""
    tool = tmp_path / "a tool"
    tool.write_text(f'#!/bin/sh\necho $$ > "{tmp_path}/pid"\necho sample\nexec sleep 60\n')
    tool.chmod(0o755)
    return tool


def start(tmp_path, fake, parent=None):
    root, stop = tmp_path / "root dir", tmp_path / "the stop"
    shell = sampler_shell(root, stop, parent or os.getpid(), limit=9, tool=str(fake))
    process = subprocess.Popen(["/bin/sh", "-c", shell])
    return process, root, stop


def wait_for(condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def alive(tmp_path):
    try:
        os.kill(int((tmp_path / "pid").read_text()), 0)
    except ProcessLookupError:
        return False
    return True


def test_the_stop_file_ends_the_tool_and_removes_the_folder(tmp_path, fake):
    process, root, stop = start(tmp_path, fake)
    wait_for(lambda: (tmp_path / "pid").exists())
    assert (root / "powermetrics.txt").exists()
    stop_sampler(process, root, stop, timeout=10)
    assert process.returncode == 0
    assert not root.exists() and not stop.exists() and not alive(tmp_path)


def test_the_tool_ends_when_the_bench_process_is_gone(tmp_path, fake):
    parent = subprocess.Popen(["sleep", "60"])
    process, root, _ = start(tmp_path, fake, parent=parent.pid)
    wait_for(lambda: (tmp_path / "pid").exists())
    parent.kill()
    parent.wait()
    process.wait(timeout=10)
    assert not root.exists() and not alive(tmp_path)


def test_terminating_the_shell_ends_the_tool(tmp_path, fake):
    process, root, _ = start(tmp_path, fake)
    wait_for(lambda: (tmp_path / "pid").exists())
    process.terminate()
    process.wait(timeout=10)
    assert not root.exists() and not alive(tmp_path)


def test_something_already_at_the_root_path_is_refused_and_kept(tmp_path, fake):
    target = tmp_path / "target"
    target.mkdir()
    (tmp_path / "root dir").symlink_to(target)
    process, root, _ = start(tmp_path, fake)
    assert process.wait(timeout=10) == 1
    assert root.is_symlink() and not list(target.iterdir()) and not (tmp_path / "pid").exists()


def test_the_stop_file_stays_while_the_privileged_folder_does(tmp_path):
    root, stop = tmp_path / "root", tmp_path / "stop"
    root.mkdir()
    process = subprocess.Popen(["true"])
    process.wait()
    stop_sampler(process, root, stop, timeout=0.3)
    assert stop.exists()


def test_signals_raise_so_that_cleanup_runs():
    before = signal.getsignal(signal.SIGTERM)
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        with pytest.raises(KeyboardInterrupt):
            with interruptible():
                os.kill(os.getpid(), number)
                time.sleep(1)
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_sleep_shows_as_the_wall_clock_running_ahead():
    wall, monotonic = [0.0], [0.0]
    guard = SleepGuard(lambda: wall[0], lambda: monotonic[0])
    wall[0], monotonic[0] = 100.0, 100.0
    guard.check()
    wall[0], monotonic[0] = 200.0, 140.0
    with pytest.raises(RuntimeError, match="slept"):
        guard.check()


def test_a_changed_power_source_fails():
    require_source("Battery Power", "Battery Power")
    with pytest.raises(RuntimeError, match="changed"):
        require_source("Battery Power", "AC Power")


def test_applescript_keeps_quotes_backslashes_and_non_ascii():
    script = applescript('echo "é\\"')
    assert script.startswith('do shell script "echo \\"é\\\\\\"" with prompt ')
    assert script.endswith("with administrator privileges")


def test_the_raw_log_is_copied_while_it_still_exists(tmp_path):
    sampler = collect.Sampler.__new__(collect.Sampler)
    sampler.log, sampler.copy = tmp_path / "root.txt", tmp_path / "copy.txt"
    sampler.log.write_text("raw text")
    sampler._samples()
    sampler.log.unlink()
    assert sampler.copy.read_text() == "raw text"
