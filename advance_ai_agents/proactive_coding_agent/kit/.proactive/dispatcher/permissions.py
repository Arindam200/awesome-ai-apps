"""Turn a routine's `can:` list into OpenCode permission rules.

Limits are enforced by OpenCode, not by the prompt. Written for OpenCode 1.4.x
(`permission` with `edit` / `bash` / `task` / ... keys), whose behaviour we checked:

- Every shell command is denied unless it matches an allowed pattern. The last matching rule
  wins, so the hard denies at the end always apply.
- Commands joined with `;`, `&&`, `|` or `$(...)` are checked part by part.
- A pattern is matched against the whole command *including* redirections, so `*>*` blocks
  `>`, `>>`, `2>&1` and `&>`: allowed read commands can't write files that way.
- File tools can't touch anything outside the project (`external_directory: deny`), while an
  allowed shell command may still *run* a script there.

Where a pattern can't express a safe rule, the agent gets a small trusted script instead, run from
the kit's tools folder. In GitHub Actions that folder is a read-only copy outside the workspace, so
nothing the agent or the project's code does can change it:
`gh_get.py` (GitHub API, GET only), `push_branch.py` (push one agent branch, never forced, never the
default branch), `run_tests.py` (run tests in an isolated container).
"""

from __future__ import annotations

BODY_FILE = ".git/proactive-body.md"  # the one file every routine may write: text for issues, comments and PRs

# Files OpenCode reads from the project at startup. A routine that edits them could change the
# settings or instructions of a later routine in the same job, so nobody may edit them.
OPENCODE_FILES = ["opencode.json", "opencode.jsonc", "*/opencode.json", "*/opencode.jsonc", ".opencode/*",
                  "*/.opencode/*", "AGENTS.md", "*/AGENTS.md"]


def _tool(tools_dir: str, script: str) -> list[str]:
    path = f"{tools_dir.rstrip('/')}/{script}"
    return [f"python {path}", f"python {path} *", f"python3 {path}", f"python3 {path} *"]


READ_COMMANDS = [
    # git, read-only (files themselves are read with OpenCode's read/glob/grep tools)
    "git log*", "git show*", "git diff*", "git status*", "git blame*", "git ls-files*",
    "git rev-parse*", "git grep*", "git shortlog*", "git describe*", "git fetch*", "git merge-base*",
    "git cat-file*", "git branch", "git branch -a", "git branch -r", "git branch -vv", "git branch --list*",
    # GitHub, read-only (the API goes through gh_get.py)
    "gh pr list*", "gh pr view*", "gh pr diff*", "gh pr checks*", "gh pr status*",
    "gh issue list*", "gh issue view*", "gh issue status*", "gh label list*",
    "gh run list*", "gh run view*", "gh workflow list*", "gh workflow view*",
    "gh repo view*", "gh release list*", "gh release view*", "gh search *",
    # harmless shell basics
    "ls", "ls *", "pwd", "wc *",
]

CAPABILITY_COMMANDS = {
    "comment-issue": ["gh issue comment *", "gh issue edit *"],
    "create-issue": ["gh issue create *", "gh label create *"],
    "comment-pr": ["gh pr comment *"],
    "run-tests": ["gh run download *"],  # + run_tests.py; the test commands are checked inside it
    # Git can only switch to the agent's own branch, stage and commit. No command that writes
    # arbitrary paths into the working tree (checkout/restore of paths, stash, merge, pull, ...):
    # file changes go through the edit tool, whose rules protect the kit and OpenCode's config.
    "open-pr": [
        "git switch -c {prefix}*", "git switch --create {prefix}*", "git switch {prefix}*",
        "git add *", "git commit *",
        "gh pr create *", "gh pr edit *", "gh pr comment *",
    ],
}
CAPABILITY_TOOLS = {"run-tests": ["run_tests.py"], "open-pr": ["push_branch.py"]}

# Always denied, even if a pattern above would allow it.
HARD_DENY = [
    "*>*",  # output redirection writes files, whatever command it's attached to
    "gh api*",  # flags like -XPUT / -ffield turn it into a write: use gh_get.py
    "git push*",  # several or forced refspecs can reach other branches: use push_branch.py
    "git * --output*", "git grep* -O*", "git grep* --open-files-in-pager*", "git fetch* --upload-pack*",
    "git * --ext-diff*",  # options that write files or run programs
    # git can't touch the kit, workflows or OpenCode's config either
    "git *.proactive*", "git *.github*", "git *opencode.json*", "git *.opencode*", "git *AGENTS.md*",
    # no other start point for a new branch (e.g. someone else's fetched code), and fetch can't write branches
    # ("?*" not " *": OpenCode treats a trailing " *" as optional, which would also block `git switch -c <branch>`)
    "git switch * * ?*", "git fetch* *:*",
    "git checkout*", "git restore*", "git stash*",  # they can write any path into the working tree
    "gh pr merge*", "gh pr close*", "gh pr review*", "gh issue close*", "gh issue delete*",
    "gh issue transfer*", "gh issue lock*", "gh repo delete*", "gh repo edit*", "gh repo archive*",
    "gh repo rename*", "gh secret*", "gh variable*", "gh workflow run*", "gh workflow enable*",
    "gh workflow disable*", "gh run rerun*", "gh run cancel*", "gh run delete*", "gh release create*",
    "git commit *--amend*", "git reset --hard*", "git clean*", "git config*",
]


def build_edit(caps: list[str]) -> dict[str, str]:
    """File edits: only routines that open PRs may change files, and never the kit, workflows, git
    internals or OpenCode's own config. Every routine may write BODY_FILE (inside .git, never committed)."""
    if "open-pr" in caps:
        rules = {"*": "allow", ".proactive/*": "deny", ".github/*": "deny", ".git/*": "deny"}
        rules.update({pattern: "deny" for pattern in OPENCODE_FILES})
    else:
        rules = {"*": "deny"}
    rules[BODY_FILE] = "allow"
    return rules


def build_permission(can: list[str], extra_commands: dict[str, list[str]], routine_commands: list[str],
                     branch_prefix: str, dry_run: bool, tools_dir: str) -> dict:
    """OpenCode `permission` block for one routine. `tools_dir`: the trusted tools folder (posix path)."""
    caps = ["read"] if dry_run else can
    allowed = list(READ_COMMANDS) + _tool(tools_dir, "gh_get.py")
    for cap in caps:
        allowed += [c.format(prefix=branch_prefix) for c in CAPABILITY_COMMANDS.get(cap, [])]
        for script in CAPABILITY_TOOLS.get(cap, []):
            allowed += _tool(tools_dir, script)
        if cap != "run-tests":  # test commands only run through run_tests.py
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
        "external_directory": "deny",  # file tools stay inside the project; nobody is there to approve "ask"
        "doom_loop": "deny",
    }


def describe_allowed(can: list[str], dry_run: bool, tools_dir: str) -> str:
    """What the routine may do, plus exactly how to do it with the allowed commands."""
    from .routines import CAPABILITIES

    tools = tools_dir.rstrip("/")
    caps = ["read"] if dry_run else can
    lines = [f"- {CAPABILITIES[c]}" for c in caps if c in CAPABILITIES]
    how = [
        "- Read files with your read, glob and grep tools (not cat or grep in the shell).",
        f"- GitHub API (read-only): `python {tools}/gh_get.py <api-path> [--paginate] [--jq <expr>]`, "
        "with a relative path like `repos/{owner}/{repo}/pulls/4/reviews`.",
        f"- Multi-line text (issue bodies, comments, PR descriptions): write it to `{BODY_FILE}` with your "
        f"write tool, then pass `--body-file {BODY_FILE}`.",
        "- Commands containing `>` are blocked (no redirects, no `2>&1`). In GitHub searches use ranges "
        "like `updated:2026-12-01..*` instead of `>`.",
    ]
    if "run-tests" in caps:
        how.append(f"- Run tests only with `python {tools}/run_tests.py <test command>`, e.g. "
                   f"`python {tools}/run_tests.py pytest -q tests/test_x.py::test_name`. It runs them in an isolated "
                   "container on the commit CI tested; the first call also installs the project's dependencies there.")
    if "open-pr" in caps:
        how.append("- Branches: `git switch -c <your-branch>` creates it from the current checkout; for your existing "
                   "branch, `git fetch origin <your-branch>` then `git switch <your-branch>`. Change files with your "
                   "edit/write tools, then `git add` and `git commit` (git checkout/restore/stash aren't available).")
        how.append(f"- Push your branch only with `python {tools}/push_branch.py <your-branch>`. Pushes are never "
                   "forced, so add commits on top instead of rewriting history.")
    return "\n".join(lines + ["", "How:"] + how)
