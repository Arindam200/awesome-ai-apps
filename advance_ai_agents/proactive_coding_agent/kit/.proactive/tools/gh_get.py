"""Read-only GitHub API access for the agent: always a GET request, never a write.

usage: python .proactive/tools/gh_get.py <api-path> [--paginate] [--jq <expression>]
e.g.   python .proactive/tools/gh_get.py repos/{owner}/{repo}/pulls/4/reviews --jq '.[].state'

The agent may not run `gh api` directly: its flags (-X, -f, -F, --input, ...) can turn any call
into a write, in forms a permission pattern can't reliably catch. This script builds the call
itself, so only the path and the output options come from the agent.
"""

from __future__ import annotations

import re
import subprocess
import sys

PATH_RE = re.compile(r"^[A-Za-z0-9_.~/?=&%,:+@{}-]+$")
USAGE = "usage: python .proactive/tools/gh_get.py <api-path> [--paginate] [--jq <expression>]"


def main(argv: list[str]) -> int:
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    path, rest = argv[0], argv[1:]
    if path.startswith("-") or not PATH_RE.match(path) or path.lstrip("/").startswith("graphql"):
        print(f"Not an API path: {path!r}. {USAGE}", file=sys.stderr)
        return 2

    extra: list[str] = []
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--paginate":
            extra.append("--paginate")
        elif arg in ("--jq", "-q") and i + 1 < len(rest):
            extra += ["--jq", rest[i + 1]]
            i += 1
        elif arg.startswith("--jq="):
            extra += ["--jq", arg.split("=", 1)[1]]
        else:
            print(f"Option not allowed: {arg!r}. Only --paginate and --jq. {USAGE}", file=sys.stderr)
            return 2
        i += 1

    return subprocess.run(["gh", "api", "--method", "GET", path, *extra]).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
