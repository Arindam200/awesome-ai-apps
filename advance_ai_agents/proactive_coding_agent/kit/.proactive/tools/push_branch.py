"""Push exactly one of the agent's own branches, and nothing else.

usage: python <kit>/tools/push_branch.py <branch>
e.g.   python <kit>/tools/push_branch.py proactive/docs-drift

The agent may not run `git push` directly: a push can carry several refspecs
(`git push origin proactive/x +main`), forced ones, or `src:dst` pairs that land on another
branch, and a permission pattern only sees the start of the command. This script takes one
branch name, checks it, and pushes it to the branch of the same name:

- it must start with the agent's prefix (PROACTIVE_BRANCH_PREFIX, e.g. "proactive/", ending in "/"),
- it can never be the default branch (PROACTIVE_DEFAULT_BRANCH), even with an odd prefix,
- it's a normal push: never forced, so existing history on the remote is never overwritten,
- it pushes only that branch: no tags (`--no-follow-tags`) and no submodules.
"""

from __future__ import annotations

import os
import subprocess
import sys

USAGE = "usage: python <kit>/tools/push_branch.py <branch>"


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main(argv: list[str]) -> int:
    prefix = os.environ.get("PROACTIVE_BRANCH_PREFIX", "proactive/")
    default_branch = os.environ.get("PROACTIVE_DEFAULT_BRANCH", "")
    if not prefix.endswith("/") or prefix == "/":
        return fail(f"Refusing to push: the branch prefix {prefix!r} must end in '/' (check config.yml).")
    if len(argv) != 1:
        return fail(f"Give exactly one branch name (no options; pushes are never forced). {USAGE}")
    branch = argv[0].removeprefix("refs/heads/")

    if default_branch and branch in (default_branch, f"refs/heads/{default_branch}"):
        return fail(f"Refusing to push to the default branch {default_branch!r}.")
    if not branch.startswith(prefix) or branch == prefix:
        return fail(f"Only branches starting with {prefix!r} can be pushed (got {branch!r}).")
    if any(c in branch for c in ":+ \\") or branch.startswith("-"):
        return fail(f"Not a plain branch name: {branch!r}.")
    if git("check-ref-format", "--branch", branch).returncode != 0:
        return fail(f"Not a valid branch name: {branch!r}.")
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode != 0:
        return fail(f"No local branch {branch!r}. Create it and commit first.")

    ref = f"refs/heads/{branch}"
    # Only this branch: no tags (even with push.followTags set) and no submodule pushes.
    cmd = ["git", "push", "--no-follow-tags", "--recurse-submodules=no", "--set-upstream", "origin", f"{ref}:{ref}"]
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
