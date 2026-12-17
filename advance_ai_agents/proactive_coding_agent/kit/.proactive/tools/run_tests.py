"""Run one of the project's test commands in an isolated container.

usage: python <kit>/tools/run_tests.py <test command...>
e.g.   python <kit>/tools/run_tests.py pytest -q tests/test_store.py::test_tag_line

Isolation (in GitHub Actions this is required):
- The tests run in a Docker container (config.yml `tests.image`) that gets only a *copy* of the code
  under test: the commit CI tested, or the repository. It has no access to the workspace, `.git/config`,
  the kit, the job's tokens or API keys, or the agent's processes. Nothing is passed in but CI=true.
- The container is created on the first call, `tests.setup` runs once in it (e.g. installing
  dependencies), and later calls reuse it. On a timeout the whole container is stopped, so nothing
  the tests started keeps running.
- Only commands matching the allowed test patterns run (config.yml `commands.run-tests`), without a
  shell, so pipes and redirects don't apply.

On your own machine without Docker, it runs the command locally instead (not isolated, and says so).

Settings come from the dispatcher in PROACTIVE_TEST_* environment variables.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

USAGE = "usage: python <kit>/tools/run_tests.py <test command...>"
DEFAULT_PATTERNS = ["pytest*", "python -m pytest*", "npm test*", "npm run test*", "npx jest*", "npx vitest*",
                    "pnpm test*", "yarn test*", "go test*", "cargo test*"]
# Local (no Docker) runs only: what test runners need to find their tools. Secrets are dropped.
KEEP_ENV = ["PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TEMP", "TMP", "TERM", "SHELL",
            "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "VIRTUAL_ENV", "CONDA_PREFIX", "JAVA_HOME", "GOROOT", "GOPATH", "CARGO_HOME", "RUSTUP_HOME"]
MAX_OUTPUT = 20_000
READY_MARK = "/tmp/.proactive-tests-ready"
IN_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"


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


# ---------- container ----------


def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def remove_container(name: str) -> None:
    try:
        run(["docker", "rm", "--force", name], timeout=60)
    except subprocess.TimeoutExpired:
        pass


def container_ready(name: str) -> bool:
    try:
        return run(["docker", "exec", name, "test", "-f", READY_MARK], timeout=30).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def start_container(name: str, source: Path, timeout: int) -> int:
    """Copy the code under test, start the container on that copy, run the one-time setup."""
    remove_container(name)
    copy = Path(setting("WORKDIR") or Path(tempfile.gettempdir()) / f"{name}-src")
    shutil.rmtree(copy, ignore_errors=True)
    # Symlinks are copied as links: inside the container they can only point within the container.
    shutil.copytree(source, copy, symlinks=True, ignore=shutil.ignore_patterns(".proactive-ci"))
    image = setting("IMAGE", "python:3.12-slim")
    started = run(["docker", "run", "--detach", "--name", name, "--label", "proactive-tests=1",
                   "--mount", f"type=bind,source={copy},target=/work", "--workdir", "/work",
                   image, "sleep", "infinity"], timeout=600)
    if started.returncode != 0:
        show(started.stdout)
        print(f"Couldn't start the test container from image {image!r} (config.yml tests.image).", file=sys.stderr)
        return started.returncode or 1
    setup = setting("SETUP")
    if setup:
        print(f"$ {setup}   (one-time setup in the test container)", flush=True)
        try:
            done = run(["docker", "exec", "--env", "CI=true", name, "sh", "-c", setup], timeout=timeout)
        except subprocess.TimeoutExpired:
            remove_container(name)
            print(f"Setup timed out after {timeout}s.", file=sys.stderr)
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
    if not container_ready(name):
        code = start_container(name, source, timeout)
        if code:
            return code
    print(f"$ {shlex.join(argv)}   (in the test container)", flush=True)
    proc = subprocess.Popen(["docker", "exec", "--env", "CI=true", "--env", "PYTHONDONTWRITEBYTECODE=1", name, *argv],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace")
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        remove_container(name)  # stops every process the tests started
        proc.kill()
        proc.communicate()
        print(f"Timed out after {timeout}s; the test container was stopped.", file=sys.stderr)
        return 124
    show(out)
    print(f"[exit code {proc.returncode}]")
    return proc.returncode


# ---------- local fallback (your own machine, no Docker) ----------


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
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)  # the whole group: test runner and everything it started
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        proc.communicate()
        print(f"Timed out after {timeout}s; the test processes were stopped.", file=sys.stderr)
        return 124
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

    if docker_ready():
        return run_in_container(argv, source, timeout)
    if IN_ACTIONS:
        print("Docker isn't available on this runner. Tests only run in an isolated container in GitHub Actions; "
              "use a runner with Docker (GitHub's ubuntu-latest has it).", file=sys.stderr)
        return 2
    return run_locally(argv, source, timeout)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
