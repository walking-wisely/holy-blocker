import getpass
import platform
import re
import socket
import subprocess
from pathlib import Path

# A name may hold spaces, so prefer everything up to the next slash, quote or line end.
_NAME = r"""(?:[^/'"\n:]+(?=/|['"\n]|$)|[^/\s'":]+)"""
HOME_RE = re.compile("/Users/" + _NAME)
VOLUME_RE = re.compile("/Volumes/" + _NAME)
PRIVATE_TMP_RE = re.compile(r"""(?<![\w.<>~-])(?:/private)?/tmp(?:/[^/\s'"]+)+""")
TMP_RE = re.compile(r"(?:/private)?/var/folders/[^/\s'\"]+/[^/\s'\"]+/[A-Z0-9]\b")


class Scrubber:
    def __init__(self, paths: dict[str, str], names: dict[str, str]):
        self.paths = sorted(paths.items(), key=lambda kv: -len(kv[0]))
        self.names = [
            (re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", re.IGNORECASE), repl)
            for name, repl in sorted(names.items(), key=lambda kv: -len(kv[0]))
        ]

    def __call__(self, value):
        if isinstance(value, str):
            return self._text(value)
        if isinstance(value, dict):
            return {self(k): self(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self(v) for v in value]
        return value

    def _text(self, text: str) -> str:
        for path, repl in self.paths:
            text = text.replace(path, repl)
        for pattern, repl in (
            (HOME_RE, "~"),
            (VOLUME_RE, "<volume>"),
            (TMP_RE, "<tmp>"),
            (PRIVATE_TMP_RE, "<tmp>"),
        ):
            text = pattern.sub(repl, text)
        for pattern, repl in self.names:
            text = pattern.sub(repl, text)
        return text


def local_scrubber(repo: Path, cache: Path) -> Scrubber:
    hosts = {socket.gethostname(), platform.node()}
    for key in ("ComputerName", "LocalHostName", "HostName"):
        found = subprocess.run(["scutil", "--get", key], capture_output=True, text=True)
        if found.returncode == 0:
            hosts.add(found.stdout.strip())
    hosts |= {h.removesuffix(".local") for h in hosts}
    names = {h: "<host>" for h in hosts if len(h) > 2}
    names[getpass.getuser()] = "<user>"
    return Scrubber(
        paths={str(cache): "<cache>", str(repo): "<repo>", str(Path.home()): "~"}, names=names
    )
