"""Run one of the project's test commands, on the revision that failed CI, without secrets.

usage: python .proactive/tools/run_tests.py <test command...>
e.g.   python .proactive/tools/run_tests.py pytest -q tests/test_store.py::test_tag_line

- Where: PROACTIVE_TEST_DIR, the checkout of the commit CI tested (set by the dispatcher for
  `workflow_run` events), or the repository root when there is none.
- What: only commands that match the allowed test patterns (config.yml `commands.run-tests`,
  passed in PROACTIVE_TEST_PATTERNS). Run without a shell, so pipes and redirects don't apply.
- Environment: a minimal one. Tokens and API keys (GH_TOKEN, NEBIUS_API_KEY, ...) are not passed
  to the project's test code.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

USAGE = "usage: python .proactive/tools/run_tests.py <test command...>"
DEFAULT_PATTERNS = ["pytest*", "python -m pytest*", "npm test*", "npm run test*", "npx jest*", "npx vitest*",
                    "pnpm test*", "yarn test*", "go test*", "cargo test*"]
# Only what test runners need to find their tools. Everything else, secrets included, is dropped.
KEEP_ENV = ["PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TEMP", "TMP", "TERM", "SHELL",
            "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "VIRTUAL_ENV", "CONDA_PREFIX", "pythonLocation", "Python_ROOT_DIR", "Python2_ROOT_DIR",
            "Python3_ROOT_DIR", "PKG_CONFIG_PATH", "LD_LIBRARY_PATH", "JAVA_HOME", "GOROOT", "GOPATH",
            "GOCACHE", "GOMODCACHE", "CARGO_HOME", "RUSTUP_HOME", "NVM_DIR", "DOTNET_ROOT"]
TIMEOUT_S = int(os.environ.get("PROACTIVE_TEST_TIMEOUT", "600"))
MAX_OUTPUT = 20_000


def wildcard(pattern: str) -> re.Pattern:
    return re.compile("".join(".*" if c == "*" else re.escape(c) for c in pattern) + r"\Z", re.S)


def main(argv: list[str]) -> int:
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        patterns = json.loads(os.environ["PROACTIVE_TEST_PATTERNS"])
    except (KeyError, ValueError):
        patterns = DEFAULT_PATTERNS
    command = shlex.join(argv)
    plain = " ".join(argv)
    if not any(wildcard(p).match(command) or wildcard(p).match(plain) for p in patterns):
        print(f"Not an allowed test command: {plain!r}. Allowed: {', '.join(patterns)} "
              "(add your own in .proactive/config.yml under commands.run-tests).", file=sys.stderr)
        return 2

    test_dir = Path(os.environ.get("PROACTIVE_TEST_DIR") or ".").resolve()
    if not test_dir.is_dir():
        print(f"Test directory not found: {test_dir}", file=sys.stderr)
        return 2
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    env.update(CI="true", PYTHONDONTWRITEBYTECODE="1")

    print(f"$ {plain}   (in {test_dir})", flush=True)
    try:
        proc = subprocess.run(argv, cwd=test_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S)
    except FileNotFoundError:
        print(f"Command not found: {argv[0]}. Is the project's tooling installed in the workflow?", file=sys.stderr)
        return 127
    except subprocess.TimeoutExpired:
        print(f"Timed out after {TIMEOUT_S}s.", file=sys.stderr)
        return 124
    out = proc.stdout or ""
    if len(out) > MAX_OUTPUT:
        out = f"[... {len(out) - MAX_OUTPUT} characters cut ...]\n" + out[-MAX_OUTPUT:]
    print(out, end="" if out.endswith("\n") else "\n")
    print(f"[exit code {proc.returncode}]")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
