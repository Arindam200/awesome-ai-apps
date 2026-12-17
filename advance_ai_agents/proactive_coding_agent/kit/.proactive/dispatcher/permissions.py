"""Turn a routine's `can:` list into OpenCode permission rules.

Limits are enforced by OpenCode, not by the prompt: every shell command is denied unless it
matches an allowed pattern, and the hard limits at the end always win (the last matching rule
applies). Written for OpenCode 1.4.x (`permission` with `edit` / `bash` / `webfetch` keys).
"""

from __future__ import annotations

READ_COMMANDS = [
    # git, read-only
    "git log*", "git show*", "git diff*", "git status*", "git blame*", "git ls-files*",
    "git rev-parse*", "git grep*", "git shortlog*", "git describe*", "git fetch*",
    "git branch --list*", "git branch -a*", "git branch -r*", "git merge-base*",
    # GitHub, read-only
    "gh pr list*", "gh pr view*", "gh pr diff*", "gh pr checks*", "gh pr status*",
    "gh issue list*", "gh issue view*", "gh issue status*", "gh label list*",
    "gh run list*", "gh run view*", "gh workflow list*", "gh workflow view*",
    "gh repo view*", "gh release list*", "gh release view*", "gh search *", "gh api *",
    # files and text
    "ls*", "cat *", "head *", "tail *", "wc *", "grep *", "rg *", "find *", "tree*",
    "sort*", "uniq*", "cut *", "jq *", "date*", "pwd", "echo *",
]

CAPABILITY_COMMANDS = {
    "comment-issue": ["gh issue comment *", "gh issue edit *"],
    "create-issue": ["gh issue create *", "gh label create *"],
    "comment-pr": ["gh pr comment *"],
    "run-tests": ["gh run download *"],  # + config.yml commands.run-tests
    "open-pr": [
        "git checkout -b {prefix}*", "git switch -c {prefix}*", "git checkout {prefix}*",
        "git switch {prefix}*", "git add *", "git commit *", "git restore *", "git stash*",
        "git push origin {prefix}*", "git push -u origin {prefix}*",
        "git push --set-upstream origin {prefix}*", "git push --force-with-lease origin {prefix}*",
        "gh pr create *", "gh pr edit *", "gh pr comment *", "gh pr checkout *",
    ],
}

# Always denied, even if a pattern above would allow it.
HARD_DENY = [
    "gh api *-X *", "gh api *--method*", "gh api *-f *", "gh api *-F *", "gh api *--field*",
    "gh api *--raw-field*", "gh api *--input*", "gh api graphql*",
    "find *-delete*", "find *-exec*", "find *-ok *",
    "gh pr merge*", "gh pr close*", "gh pr review*", "gh issue close*", "gh issue delete*",
    "gh issue transfer*", "gh repo delete*", "gh repo edit*", "gh repo archive*", "gh repo rename*",
    "gh secret*", "gh variable*", "gh workflow run*", "gh workflow enable*", "gh workflow disable*",
    "gh run rerun*", "gh run cancel*", "gh release create*",
    "git push * main*", "git push * master*", "git push *--force *", "git push *-f *", "git push *--delete*",
    "git push *:*",  # refspecs like branch:main could push to another branch
    "git commit *--amend*", "git reset --hard*", "git clean*", "git config*",
]


def build_permission(can: list[str], extra_commands: dict[str, list[str]], routine_commands: list[str],
                     branch_prefix: str, dry_run: bool) -> dict:
    """OpenCode `permission` block for one routine."""
    caps = ["read"] if dry_run else can
    allowed = list(READ_COMMANDS)
    for cap in caps:
        allowed += [c.format(prefix=branch_prefix) for c in CAPABILITY_COMMANDS.get(cap, [])]
        allowed += extra_commands.get(cap, [])
    if not dry_run:
        allowed += routine_commands

    bash: dict[str, str] = {"*": "deny"}
    for pattern in allowed:
        bash[pattern] = "allow"
    for pattern in HARD_DENY:
        bash[pattern.format(prefix=branch_prefix)] = "deny"

    return {
        "edit": "allow" if "open-pr" in caps else "deny",
        "bash": bash,
        "webfetch": "deny",
        "external_directory": "deny",  # nobody is there to approve, so "ask" would hang
        "doom_loop": "deny",
    }


def describe_allowed(can: list[str], dry_run: bool) -> str:
    from .routines import CAPABILITIES

    caps = ["read"] if dry_run else can
    return "\n".join(f"- {CAPABILITIES[c]}" for c in caps if c in CAPABILITIES)
