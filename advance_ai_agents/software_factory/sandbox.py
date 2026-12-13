"""Where model-written code runs.

Nobody reads the code this factory runs, so every command (`python app.py ...`,
the builder's unit tests, every scenario) runs inside a sandbox, in a throwaway
folder that holds a copy of the code. FACTORY_SANDBOX picks the sandbox:

- auto (default): seatbelt on macOS. Anywhere else the factory refuses to start
  and asks you to choose docker, so nothing runs unsandboxed by accident.
- seatbelt: macOS `sandbox-exec`, deny by default. No network, no IPC to other
  apps, no programs but Python, writes only inside the run folder, and no reads
  in your home folder except the run folder and the Python install.
- docker: `python:3.12-slim` with no network, no capabilities, a read-only root
  filesystem, your uid instead of root, and capped memory, CPU and processes.
  Closer to Stripe's devboxes, which are cut off from production and the internet.
- none: a plain subprocess with a scrubbed environment and a timeout. It can reach
  the network and read your files. Only runs with FACTORY_ALLOW_UNSANDBOXED=1.

Programs built here use the standard library only, so the stock Python image is enough.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

DOCKER_IMAGE = os.getenv("FACTORY_DOCKER_IMAGE", "python:3.12-slim")
SKIP = {"__pycache__", ".pytest_cache", ".ruff_cache"}
MAX_OUTPUT = 4000


class SandboxUnavailable(RuntimeError):
    """No sandbox for this machine, and running unsandboxed wasn't explicitly allowed."""


def mode() -> str:
    """The sandbox in use. Raises SandboxUnavailable instead of silently running unsandboxed."""
    chosen = os.getenv("FACTORY_SANDBOX", "auto").lower()
    if chosen == "auto":
        if sys.platform == "darwin" and shutil.which("sandbox-exec"):
            return "seatbelt"
        raise SandboxUnavailable(
            "No built-in sandbox on this platform. Set FACTORY_SANDBOX=docker (recommended), or "
            "FACTORY_SANDBOX=none with FACTORY_ALLOW_UNSANDBOXED=1 to run model-written code directly."
        )
    if chosen == "none" and os.getenv("FACTORY_ALLOW_UNSANDBOXED") != "1":
        raise SandboxUnavailable(
            "FACTORY_SANDBOX=none runs model-written code with your permissions, network and files. "
            "Set FACTORY_ALLOW_UNSANDBOXED=1 to confirm."
        )
    if chosen not in ("seatbelt", "docker", "none"):
        raise SandboxUnavailable(f"Unknown FACTORY_SANDBOX={chosen!r}. Use auto, seatbelt, docker or none.")
    return chosen


@dataclass
class Result:
    code: int
    stdout: str
    stderr: str
    seconds: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out


def _clip(s: str) -> str:
    return s if len(s) <= MAX_OUTPUT else s[: MAX_OUTPUT // 2] + "\n...[clipped]...\n" + s[-MAX_OUTPUT // 2 :]


def sync_code(src: Path, dst: Path) -> None:
    """Copy the code from the workspace into a run folder. Data files already in dst are kept."""
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.rglob("*"):
        if f.is_file() and not (SKIP & set(f.relative_to(src).parts)):
            target = dst / f.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)


def _quote(p: Path) -> str:
    return '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pythons() -> set[Path]:
    """This Python and its siblings (python, python3, python3.12), as links and as real files."""
    found = {Path(os.path.abspath(sys.executable)), Path(sys.executable).resolve()}
    for p in Path(sys.prefix, "bin").glob("python*"):
        found |= {Path(os.path.abspath(p)), p.resolve()}
    return found


def _seatbelt_profile(room: Path) -> str:
    """macOS sandbox profile. Deny by default, then allow only what a stdlib Python program needs.

    No network, no mach or Apple Event IPC (so no `open`, `osascript` or keychain), no programs
    but Python (a test may still start `python app.py`), writes only inside the room, and no
    reading file contents in your home folder, temp folders or external volumes except the room
    and the Python install.
    """
    home = Path.home().resolve()
    python_dirs = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), Path(sys.exec_prefix).resolve()}
    reads = " ".join(f"(subpath {_quote(p)})" for p in sorted({room, *python_dirs}))
    pythons = " ".join(f"(literal {_quote(p)})" for p in sorted(_pythons()))
    return f"""(version 1)
(deny default)
(allow process-fork)
(allow process-exec {pythons})
(allow signal (target same-sandbox))
(allow sysctl-read)
(allow file-read*)
(deny file-read-data (subpath {_quote(home)}) (subpath "/private/var/folders") (subpath "/Volumes"))
(allow file-read-data {reads})
(allow file-write* (subpath {_quote(room)}) (literal "/dev/null"))
"""


def run_python(args: list[str], cwd: Path, timeout: int = 10) -> Result:
    """Run `python <args>` with cwd as the working folder, inside the configured sandbox."""
    cwd = cwd.resolve()
    sandbox = mode()
    env = {
        # `python3` in a test resolves to this Python, the only interpreter the seatbelt lets run.
        "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")]),
        "HOME": str(cwd),
        "TMPDIR": str(cwd / ".tmp"),
        "LANG": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
    }
    (cwd / ".tmp").mkdir(exist_ok=True)
    if sandbox == "docker":
        cmd = [
            "docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--read-only", "--tmpfs", "/tmp",
            "--user", f"{os.getuid()}:{os.getgid()}", "--memory", "512m", "--cpus", "1", "--pids-limit", "128",
            "-v", f"{cwd}:/w", "-w", "/w", "-e", "HOME=/w", "-e", "TMPDIR=/tmp",
            "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONHASHSEED=0",
            DOCKER_IMAGE, "python", *args,
        ]  # fmt: skip
        env = None
    elif sandbox == "seatbelt":
        cmd = ["sandbox-exec", "-p", _seatbelt_profile(cwd), sys.executable, *args]
    else:
        cmd = [sys.executable, *args]
    start = time.monotonic()
    try:
        p = subprocess.run(cmd, check=False, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        return Result(p.returncode, _clip(p.stdout), _clip(p.stderr), time.monotonic() - start)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        return Result(124, _clip(out), f"timed out after {timeout}s", time.monotonic() - start, timed_out=True)
