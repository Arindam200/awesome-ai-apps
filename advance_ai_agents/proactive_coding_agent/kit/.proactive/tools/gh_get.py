"""Read-only GitHub API access for the agent: always a GET request to the GitHub API, never a write.

usage: python <kit>/tools/gh_get.py <api-path> [--paginate] [--jq <expression>]
e.g.   python <kit>/tools/gh_get.py repos/{owner}/{repo}/pulls/4/reviews --jq '.[].state'

The agent may not run `gh api` directly: its flags (-X, -f, -F, --input, ...) can turn any call
into a write, in forms a permission pattern can't reliably catch. This script builds the call
itself, so only the path and the output options come from the agent. The path must be a relative
REST path: `gh api` sends a full URL (`https://...`) as-is, to any host, so those are refused.
"""

from __future__ import annotations

import re
import subprocess
import sys

# REST path, e.g. repos/{owner}/{repo}/pulls/4. No ':' (so no URLs), no '..' segments.
PATH_RE = re.compile(r"^/?[A-Za-z0-9_.~%{}@+,=-]+(/[A-Za-z0-9_.~%{}@+,=-]+)*/?$")
# Optional query string, e.g. state=open&per_page=100 or q=repo:o/r+is:pr
QUERY_RE = re.compile(r"^[A-Za-z0-9_.~%{}@+,=:&/-]*$")
USAGE = "usage: python <kit>/tools/gh_get.py <api-path> [--paginate] [--jq <expression>]"


def valid_path(raw: str) -> bool:
    path, _, query = raw.partition("?")
    segments = [s for s in path.strip("/").split("/") if s]
    return bool(
        segments
        and PATH_RE.match(path)
        and QUERY_RE.match(query)
        and ".." not in segments
        and "." not in segments
        and segments[0].lower() != "graphql"
        and not raw.startswith("//")
        and "://" not in raw
    )


def main(argv: list[str]) -> int:
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    path, rest = argv[0], argv[1:]
    if path.startswith("-") or not valid_path(path):
        print(f"Not a relative GitHub REST path: {path!r}. {USAGE}", file=sys.stderr)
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
