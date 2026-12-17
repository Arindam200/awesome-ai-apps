"""Push exactly one of the agent's own branches, and nothing else.

usage: python .proactive/tools/push_branch.py <branch> [--force-with-lease]
e.g.   python .proactive/tools/push_branch.py proactive/docs-drift

The agent may not run `git push` directly: a push can carry several refspecs
(`git push origin proactive/x +main`), forced ones, or `src:dst` pairs that land on another
branch, and a permission pattern only sees the start of the command. This script takes one
branch name, checks it, and pushes it to the branch of the same name, so the destination can
only ever be an agent branch (prefix from PROACTIVE_BRANCH_PREFIX, default "proactive/").
"""

from __future__ import annotations

import os
import subprocess
import sys

USAGE = "usage: python .proactive/tools/push_branch.py <branch> [--force-with-lease]"


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def main(argv: list[str]) -> int:
    prefix = os.environ.get("PROACTIVE_BRANCH_PREFIX", "proactive/")
    force = "--force-with-lease" in argv
    names = [a for a in argv if a != "--force-with-lease"]
    if len(names) != 1:
        print(f"Give exactly one branch name. {USAGE}", file=sys.stderr)
        return 2
    branch = names[0].removeprefix("refs/heads/")

    if not branch.startswith(prefix) or branch == prefix:
        print(f"Only branches starting with {prefix!r} can be pushed (got {branch!r}).", file=sys.stderr)
        return 2
    if any(c in branch for c in ":+ \\") or branch.startswith("-"):
        print(f"Not a plain branch name: {branch!r}.", file=sys.stderr)
        return 2
    if git("check-ref-format", "--branch", branch).returncode != 0:
        print(f"Not a valid branch name: {branch!r}.", file=sys.stderr)
        return 2
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode != 0:
        print(f"No local branch {branch!r}. Create it and commit first.", file=sys.stderr)
        return 2

    ref = f"refs/heads/{branch}"
    cmd = ["git", "push", "--set-upstream"]
    if force:  # only ever for the agent's own branch, and only if nobody else pushed to it meanwhile
        cmd.append(f"--force-with-lease={ref}")
    cmd += ["origin", f"{ref}:{ref}"]
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
