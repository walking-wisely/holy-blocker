import re
import subprocess


def run_command(args, cwd=None) -> str:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout


def git_state(run, repo) -> dict:
    # Earlier runs' output must not mark the code dirty.
    status = run(
        ["git", "status", "--porcelain", "--", ".", ":(exclude)machine-learning/bench/results"],
        cwd=repo,
    )
    return {"commit": run(["git", "rev-parse", "HEAD"], cwd=repo).strip(), "dirty": bool(status.strip())}


def power_source(run) -> dict:
    # Only the first line: the battery line carries a hardware identifier.
    source = re.search(r"'(.+)'", run(["pmset", "-g", "batt"]).splitlines()[0])
    low = re.search(r"lowpowermode\s+(\d)", run(["pmset", "-g"]))
    return {
        "source": source.group(1) if source else None,
        "low_power_mode": bool(int(low.group(1))) if low else None,
    }


def _xcode(run) -> str | None:
    try:
        lines = run(["xcodebuild", "-version"]).split("\n")
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None
    return f"{lines[0]} ({lines[1].removeprefix('Build version ')})"


def build_manifest(*, run, repo, argv, packages, lock_sha256, model, run_id) -> dict:
    def out(*args):
        return run(list(args)).strip()

    return {
        "run_id": run_id,
        "git": git_state(run, repo),
        "chip": out("sysctl", "-n", "machdep.cpu.brand_string"),
        "memory_bytes": int(out("sysctl", "-n", "hw.memsize")),
        "macos": {"version": out("sw_vers", "-productVersion"), "build": out("sw_vers", "-buildVersion")},
        "xcode": _xcode(run),
        "power": power_source(run),
        "packages": packages,
        "lock_sha256": lock_sha256,
        "model": model,
        "arguments": list(argv),
    }
