"""Turn a routine's `can:` list into OpenCode permission rules.

Limits are enforced by OpenCode, not by the prompt. Written for OpenCode 1.4.x
(`permission` with `edit` / `bash` / `task` / ... keys), whose behaviour we checked:

- Every shell command is denied unless it matches an allowed pattern. The last matching rule
  wins, so the hard denies at the end always apply.
- Commands joined with `;`, `&&`, `|` or `$(...)` are checked part by part.
- A pattern is matched against the whole command *including* redirections, so `*>*` blocks
  `>`, `>>`, `2>&1` and `&>`: allowed read commands can't write files that way.

Where a pattern can't express a safe rule, the agent gets a small trusted wrapper instead:
`tools/gh_get.py` (GitHub API, GET only), `tools/push_branch.py` (push one agent branch),
`tools/run_tests.py` (run tests on the CI revision without secrets).
"""

from __future__ import annotations

BODY_FILE = ".git/proactive-body.md"  # the one file every routine may write: text for issues, comments and PRs


def _py(script: str) -> list[str]:
    return [f"python .proactive/tools/{script} *", f"python3 .proactive/tools/{script} *"]


READ_COMMANDS = [
    # git, read-only (files themselves are read with OpenCode's read/glob/grep tools)
    "git log*", "git show*", "git diff*", "git status*", "git blame*", "git ls-files*",
    "git rev-parse*", "git grep*", "git shortlog*", "git describe*", "git fetch*", "git merge-base*",
    "git cat-file*", "git branch", "git branch -a", "git branch -r", "git branch -vv", "git branch --list*",
    # GitHub, read-only
    "gh pr list*", "gh pr view*", "gh pr diff*", "gh pr checks*", "gh pr status*",
    "gh issue list*", "gh issue view*", "gh issue status*", "gh label list*",
    "gh run list*", "gh run view*", "gh workflow list*", "gh workflow view*",
    "gh repo view*", "gh release list*", "gh release view*", "gh search *",
    *_py("gh_get.py"),
    # harmless shell basics
    "ls", "ls *", "pwd", "wc *",
]

CAPABILITY_COMMANDS = {
    "comment-issue": ["gh issue comment *", "gh issue edit *"],
    "create-issue": ["gh issue create *", "gh label create *"],
    "comment-pr": ["gh pr comment *"],
    "run-tests": [*_py("run_tests.py"), "gh run download *"],  # test patterns are checked inside run_tests.py
    "open-pr": [
        "git checkout -b {prefix}*", "git switch -c {prefix}*", "git checkout {prefix}*",
        "git switch {prefix}*", "git add *", "git commit *", "git restore *", "git stash*",
        *_py("push_branch.py"),
        "gh pr create *", "gh pr edit *", "gh pr comment *", "gh pr checkout *",
    ],
}

# Always denied, even if a pattern above would allow it.
HARD_DENY = [
    "*>*",  # output redirection writes files, whatever command it's attached to
    "gh api*",  # flags like -XPUT / -ffield turn it into a write: use tools/gh_get.py
    "git push*",  # several or forced refspecs can reach other branches: use tools/push_branch.py
    "git * --output*", "git grep* -O*", "git grep* --open-files-in-pager*", "git fetch* --upload-pack*",
    "git * --ext-diff*",  # options that write files or run programs
    "gh pr merge*", "gh pr close*", "gh pr review*", "gh issue close*", "gh issue delete*",
    "gh issue transfer*", "gh issue lock*", "gh repo delete*", "gh repo edit*", "gh repo archive*",
    "gh repo rename*", "gh secret*", "gh variable*", "gh workflow run*", "gh workflow enable*",
    "gh workflow disable*", "gh run rerun*", "gh run cancel*", "gh run delete*", "gh release create*",
    "git commit *--amend*", "git reset --hard*", "git clean*", "git config*",
]


def build_edit(caps: list[str]) -> dict[str, str]:
    """File edits: only routines that open PRs may change files, never the kit or workflows.
    Every routine may write BODY_FILE (inside .git, so it's never committed)."""
    if "open-pr" in caps:
        rules = {"*": "allow", ".proactive/*": "deny", ".github/*": "deny", ".git/*": "deny"}
    else:
        rules = {"*": "deny"}
    rules[BODY_FILE] = "allow"
    return rules


def build_permission(can: list[str], extra_commands: dict[str, list[str]], routine_commands: list[str],
                     branch_prefix: str, dry_run: bool) -> dict:
    """OpenCode `permission` block for one routine."""
    caps = ["read"] if dry_run else can
    allowed = list(READ_COMMANDS)
    for cap in caps:
        allowed += [c.format(prefix=branch_prefix) for c in CAPABILITY_COMMANDS.get(cap, [])]
        if cap != "run-tests":  # test commands only run through tools/run_tests.py
            allowed += extra_commands.get(cap, [])
    if not dry_run:
        allowed += routine_commands

    bash: dict[str, str] = {"*": "deny"}
    for pattern in allowed:
        bash[pattern] = "allow"
    for pattern in HARD_DENY:
        bash[pattern.format(prefix=branch_prefix)] = "deny"

    return {
        "edit": build_edit(caps),
        "bash": bash,
        "task": "deny",  # subagents don't inherit these limits, so no delegation
        "skill": "deny",
        "webfetch": "deny",
        "external_directory": "deny",  # nobody is there to approve, so "ask" would hang
        "doom_loop": "deny",
    }


def describe_allowed(can: list[str], dry_run: bool) -> str:
    """What the routine may do, plus how to do it with the allowed commands."""
    from .routines import CAPABILITIES

    caps = ["read"] if dry_run else can
    lines = [f"- {CAPABILITIES[c]}" for c in caps if c in CAPABILITIES]
    how = [
        "- Read files with your read, glob and grep tools (not cat or grep in the shell).",
        "- GitHub API (read-only): `python .proactive/tools/gh_get.py <api-path> [--paginate] [--jq <expr>]`.",
        f"- Multi-line text (issue bodies, comments, PR descriptions): write it to `{BODY_FILE}` with your "
        f"write tool, then pass `--body-file {BODY_FILE}`.",
        "- Commands containing `>` are blocked (no redirects, no `2>&1`). In GitHub searches use ranges "
        "like `updated:2026-12-01..*` instead of `>`.",
    ]
    if "run-tests" in caps:
        how.append("- Run tests only with `python .proactive/tools/run_tests.py <test command>`, e.g. "
                   "`python .proactive/tools/run_tests.py pytest -q tests/test_x.py::test_name`. It runs them on the "
                   "commit CI tested.")
    if "open-pr" in caps:
        how.append("- Push your branch only with `python .proactive/tools/push_branch.py <your-branch>` "
                   "(add `--force-with-lease` to update it after a rebase).")
    return "\n".join(lines + ["", "How:"] + how)
