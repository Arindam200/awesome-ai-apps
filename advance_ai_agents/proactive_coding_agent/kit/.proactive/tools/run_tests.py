"""Run one of the project's test commands in an isolated container.

usage: python <kit>/tools/run_tests.py <test command...>
e.g.   python <kit>/tools/run_tests.py pytest -q tests/test_store.py::test_tag_line

Isolation (in GitHub Actions this is required):
- The tests run in a Docker container (config.yml `tests.image`). The code under test (the commit CI
  tested, or the repository) is *copied into* the container: no folder is shared with the runner, so
  the tests have no access to the workspace, `.git/config`, the kit, the job's tokens or API keys,
  or the agent's processes, and everything they write disappears with the container.
- The container is created on the first call, `tests.setup` runs once in it (e.g. installing
  dependencies), and later calls reuse it as long as the code under test hasn't changed. Each
  container is labelled with a fingerprint of the code it was given; if the code changed, it's rebuilt.
- On a timeout, a failed setup, Ctrl+C or a stop signal, the container is removed, so nothing the
  tests started keeps running.
- Only commands matching the allowed test patterns run (config.yml `commands.run-tests`), without a
  shell, so pipes and redirects don't apply.

On your own machine without Docker, it runs the command locally instead (not isolated, and says so).

Settings come from the dispatcher in PROACTIVE_TEST_* environment variables.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from pathlib import Path

USAGE = "usage: python <kit>/tools/run_tests.py <test command...>"
DEFAULT_PATTERNS = ["pytest*", "python -m pytest*", "npm test*", "npm run test*", "npx jest*", "npx vitest*",
                    "pnpm test*", "yarn test*", "go test*", "cargo test*"]
# Local (no Docker) runs only: what test runners need to find their tools. Secrets are dropped.
KEEP_ENV = ["PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TEMP", "TMP", "TERM", "SHELL",
            "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "VIRTUAL_ENV", "CONDA_PREFIX", "JAVA_HOME", "GOROOT", "GOPATH", "CARGO_HOME", "RUSTUP_HOME"]
SKIP_DIRS = {".git", ".proactive-ci"}  # not part of the fingerprint; .proactive-ci is never copied
MAX_OUTPUT = 20_000
READY_MARK = "/tmp/.proactive-tests-ready"
LABEL = "proactive-tests"
IN_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"


class Stopped(Exception):
    """Ctrl+C or a stop signal arrived while tests were running."""


def _stop(signum, _frame):
    raise Stopped(signal.Signals(signum).name)


def setting(name: str, default: str = "") -> str:
    return os.environ.get(f"PROACTIVE_TEST_{name}", default)


def wildcard(pattern: str) -> re.Pattern:
    return re.compile("".join(".*" if c == "*" else re.escape(c) for c in pattern) + r"\Z", re.S)


def show(out: str) -> None:
    if len(out) > MAX_OUTPUT:
        out = f"[... {len(out) - MAX_OUTPUT} characters cut ...]\n" + out[-MAX_OUTPUT:]
    print(out, end="" if out.endswith("\n") else "\n", flush=True)


def run(cmd: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def fingerprint(source: Path) -> str:
    """Changes whenever a file under `source` is added, removed or modified (git metadata excluded)."""
    digest = hashlib.sha256()
    for root, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            path = Path(root, name)
            try:
                st = path.lstat()
                target = os.readlink(path) if path.is_symlink() else ""
            except OSError:
                continue
            digest.update(f"{path.relative_to(source).as_posix()}\0{st.st_size}\0{st.st_mtime_ns}\0{target}\n".encode())
    return digest.hexdigest()[:32]


# ---------- container ----------


def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def remove_container(name: str) -> None:
    """Removing the container removes everything in it: the copied code and anything the tests wrote."""
    try:
        run(["docker", "rm", "--force", name], timeout=60)
    except subprocess.TimeoutExpired:
        pass


def container_ready(name: str, source_print: str) -> bool:
    """Running, set up, and given the same code that's in the source now."""
    try:
        label = run(["docker", "inspect", "--format", '{{index .Config.Labels "proactive-tests.source"}}', name],
                    timeout=30)
        if label.returncode != 0 or label.stdout.strip() != source_print:
            return False
        return run(["docker", "exec", name, "test", "-f", READY_MARK], timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def start_container(name: str, source: Path, source_print: str, timeout: int) -> int:
    """Start a fresh container, copy the code under test into it, run the one-time setup."""
    remove_container(name)
    image = setting("IMAGE", "python:3.12-slim")
    started = run(["docker", "run", "--detach", "--name", name, "--label", f"{LABEL}=1",
                   "--label", f"{LABEL}.source={source_print}", "--workdir", "/work",
                   image, "sleep", "infinity"], timeout=600)
    if started.returncode != 0:
        show(started.stdout)
        remove_container(name)
        print(f"Couldn't start the test container from image {image!r} (config.yml tests.image).", file=sys.stderr)
        return started.returncode or 1
    # Copy, don't mount: the container's own storage holds the code, and goes away with it.
    copied = run(["docker", "cp", f"{source}{os.sep}.", f"{name}:/work"], timeout=600)
    if copied.returncode != 0:
        show(copied.stdout)
        remove_container(name)
        print("Couldn't copy the code into the test container.", file=sys.stderr)
        return copied.returncode or 1
    run(["docker", "exec", name, "rm", "-rf", "/work/.proactive-ci"], timeout=120)
    setup = setting("SETUP")
    if setup:
        print(f"$ {setup}   (one-time setup in the test container)", flush=True)
        try:
            done = run(["docker", "exec", "--env", "CI=true", name, "sh", "-c", setup], timeout=timeout)
        except subprocess.TimeoutExpired:
            remove_container(name)
            print(f"Setup timed out after {timeout}s; the test container was removed.", file=sys.stderr)
            return 124
        show(done.stdout)
        if done.returncode != 0:
            remove_container(name)
            print(f"[setup failed with exit code {done.returncode}: check config.yml tests.setup]", file=sys.stderr)
            return done.returncode
    run(["docker", "exec", name, "touch", READY_MARK], timeout=30)
    return 0


def run_in_container(argv: list[str], source: Path, timeout: int) -> int:
    name = setting("CONTAINER", "proactive-tests-local")
    source_print = fingerprint(source)
    if not container_ready(name, source_print):
        code = start_container(name, source, source_print, timeout)
        if code:
            return code
    print(f"$ {shlex.join(argv)}   (in the test container)", flush=True)
    proc = subprocess.Popen(["docker", "exec", "--env", "CI=true", "--env", "PYTHONDONTWRITEBYTECODE=1", name, *argv],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace")
    try:
        out, _ = proc.communicate(timeout=timeout)
    except (subprocess.TimeoutExpired, Stopped) as exc:
        remove_container(name)  # stops every process the tests started
        proc.kill()
        proc.communicate()
        if isinstance(exc, Stopped):
            print(f"Stopped ({exc}); the test container was removed.", file=sys.stderr)
            return 130
        print(f"Timed out after {timeout}s; the test container was removed.", file=sys.stderr)
        return 124
    show(out)
    print(f"[exit code {proc.returncode}]")
    return proc.returncode


# ---------- local fallback (your own machine, no Docker) ----------


def kill_group(proc: subprocess.Popen) -> None:
    """The test runner and everything it started, then reap it."""
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    proc.communicate()


def run_locally(argv: list[str], source: Path, timeout: int) -> int:
    print(f"$ {shlex.join(argv)}   (locally in {source}: Docker isn't available, so this isn't isolated)", flush=True)
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    env.update(CI="true", PYTHONDONTWRITEBYTECODE="1")
    group = {"start_new_session": True} if os.name == "posix" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        proc = subprocess.Popen(argv, cwd=source, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", **group)
    except FileNotFoundError:
        print(f"Command not found: {argv[0]}. Is the project's tooling installed?", file=sys.stderr)
        return 127
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_group(proc)
        print(f"Timed out after {timeout}s; the test processes were stopped.", file=sys.stderr)
        return 124
    except Stopped as exc:
        kill_group(proc)
        print(f"Stopped ({exc}); the test processes were stopped.", file=sys.stderr)
        return 130
    show(out)
    print(f"[exit code {proc.returncode}]")
    return proc.returncode


def main(argv: list[str]) -> int:
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        patterns = json.loads(setting("PATTERNS")) or []
    except ValueError:
        patterns = []
    patterns = patterns or DEFAULT_PATTERNS
    plain = " ".join(argv)
    if not any(wildcard(p).match(plain) or wildcard(p).match(shlex.join(argv)) for p in patterns):
        print(f"Not an allowed test command: {plain!r}. Allowed: {', '.join(patterns)} "
              "(add your own in .proactive/config.yml under commands.run-tests).", file=sys.stderr)
        return 2

    source = Path(setting("DIR") or ".").resolve()
    if not source.is_dir():
        print(f"Test directory not found: {source}", file=sys.stderr)
        return 2
    timeout = int(setting("TIMEOUT", "600"))

    # Ctrl+C and stop signals become Stopped, so the cleanup below always runs before exiting.
    signal.signal(signal.SIGINT, _stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop)
    try:
        if docker_ready():
            return run_in_container(argv, source, timeout)
        if IN_ACTIONS:
            print("Docker isn't available on this runner. Tests only run in an isolated container in GitHub Actions; "
                  "use a runner with Docker (GitHub's ubuntu-latest has it).", file=sys.stderr)
            return 2
        return run_locally(argv, source, timeout)
    except Stopped as exc:  # arrived outside a test command (e.g. during setup): clean up the container
        remove_container(setting("CONTAINER", "proactive-tests-local"))
        print(f"Stopped ({exc}).", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
