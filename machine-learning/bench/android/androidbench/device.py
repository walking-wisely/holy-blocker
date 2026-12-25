"""What is read from a device. Nothing here returns a serial number or other identifier."""

import re
import shlex
import subprocess

_PROPERTIES = {
    "soc_manufacturer": "ro.soc.manufacturer",
    "soc_model": "ro.soc.model",
    "board_platform": "ro.board.platform",
    "android_release": "ro.build.version.release",
    "sdk": "ro.build.version.sdk",
    "abi": "ro.product.cpu.abi",
}


class Adb:
    def __init__(self, adb: str, serial: str):
        self.base = [adb, "-s", serial]

    def run(self, *args: str, timeout: float = 600) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*self.base, *args], capture_output=True, text=True, errors="replace", timeout=timeout
        )

    def shell(self, command: str) -> str:
        done = self.run("shell", command)
        if done.returncode:
            raise RuntimeError(f"adb shell failed ({done.returncode}): {done.stderr.strip()}")
        return done.stdout

    def execute(self, directory: str, argv: list[str], timeout: float) -> tuple[int, str]:
        """Runs a pushed binary and returns its exit code with stdout and stderr together."""
        env = f"LD_LIBRARY_PATH={directory} ADSP_LIBRARY_PATH={directory}"
        command = f"cd {shlex.quote(directory)} && {env} {shlex.join(argv)} 2>&1; echo EXIT=$?"
        try:
            out = self.run("shell", command, timeout=timeout).stdout
        except subprocess.TimeoutExpired as expired:
            partial = expired.stdout or b""
            return -1, partial.decode(errors="replace") + f"\nERROR: timed out after {timeout:.0f} s\n"
        body, found, code = out.rpartition("EXIT=")
        return (int(code), body) if found else (-1, out)

    def push(self, source, target: str) -> None:
        done = self.run("push", str(source), target)
        if done.returncode:
            raise RuntimeError(f"adb push failed: {done.stderr.strip()}")


def describe(shell) -> dict:
    def prop(name):
        return shell(f"getprop {name}").strip()

    device = {key: prop(name) for key, name in _PROPERTIES.items()}
    device["emulator"] = prop("ro.kernel.qemu") == "1" or prop("ro.hardware") in ("ranchu", "goldfish")
    memory = re.search(r"MemTotal:\s+(\d+)", shell("grep MemTotal /proc/meminfo"))
    device["memory_kb"] = int(memory.group(1)) if memory else None
    return device


def npu_vendor(soc_manufacturer: str) -> str | None:
    name = soc_manufacturer.lower()
    for key, vendor in (("qti", "qualcomm"), ("qualcomm", "qualcomm"), ("mediatek", "mediatek"), ("google", "google_tensor")):
        if key in name:
            return vendor
    return None


def parse_battery(dump: str) -> dict:
    level = re.search(r"^\s*level: (\d+)", dump, re.MULTILINE)
    temperature = re.search(r"^\s*temperature: (\d+)", dump, re.MULTILINE)
    return {
        "level": int(level.group(1)) if level else None,
        # dumpsys battery reports tenths of a degree Celsius.
        "temperature_c": int(temperature.group(1)) / 10 if temperature else None,
        "powered": re.findall(r"^\s*(AC|USB|Wireless|Dock) powered: true", dump, re.MULTILINE),
    }


def parse_thermal(dump: str) -> int | None:
    status = re.search(r"Thermal Status: (\d+)", dump)
    return int(status.group(1)) if status else None


def conditions(shell) -> dict:
    return {
        "battery": parse_battery(shell("dumpsys battery")),
        "thermal_status": parse_thermal(shell("dumpsys thermalservice")),
    }
