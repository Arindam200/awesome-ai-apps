"""The event that started this run, matching it to routines, and describing it to the agent."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .routines import Routine

ZERO_SHA = "0" * 40
MAX_FILES_IN_PROMPT = 200
CONCLUSION_ALIASES = {"failure": "failed", "success": "succeeded", "cancelled": "canceled"}


@dataclass
class Event:
    name: str  # schedule, push, workflow_run, pull_request, ..., workflow_dispatch, or manual (local)
    payload: dict = field(default_factory=dict)
    schedule: str = ""
    repo: str = ""
    run_url: str = ""
    inputs: dict = field(default_factory=dict)

    @property
    def manual(self) -> bool:
        return self.name in ("workflow_dispatch", "manual")

    @property
    def default_branch(self) -> str:
        return (self.payload.get("repository") or {}).get("default_branch") or "main"


def from_github_env() -> Event:
    payload = {}
    path = os.getenv("GITHUB_EVENT_PATH")
    if path and Path(path).exists():
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    server = os.getenv("GITHUB_SERVER_URL", "https://github.com")
    repo = os.getenv("GITHUB_REPOSITORY", "")
    run_id = os.getenv("GITHUB_RUN_ID", "")
    return Event(
        name=os.getenv("GITHUB_EVENT_NAME", ""),
        payload=payload,
        schedule=payload.get("schedule", ""),
        repo=repo,
        run_url=f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else "",
        inputs=payload.get("inputs") or {},
    )


def manual_event(repo: str, default_branch: str) -> Event:
    return Event(name="manual", repo=repo, payload={"repository": {"default_branch": default_branch}})


def requested_routines(event: Event, cli_names: list[str] | None = None) -> list[str]:
    """For manual runs: routine names from the CLI or the workflow_dispatch input ('all' = every one)."""
    raw = ",".join(cli_names) if cli_names else str(event.inputs.get("routine", ""))
    return [n.strip() for n in raw.split(",") if n.strip()]


# ---------- matching ----------


def glob_to_regex(pattern: str) -> re.Pattern:
    """Glob with ** support: '**/' any folders, '*' anything but '/', '?' one character."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    if pattern.endswith("/"):
        out += ".*"
    return re.compile(out + r"\Z")


def matches_any(path: str, patterns: list[str]) -> bool:
    return any(glob_to_regex(p).match(path) for p in patterns)


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def changed_files(event: Event, cwd: Path) -> list[str] | None:
    """Files changed by a push. None if it can't be worked out."""
    before, after = event.payload.get("before", ""), event.payload.get("after", "")
    if not after:
        return None
    try:
        if before and before != ZERO_SHA:
            out = _git("diff", "--name-only", before, after, cwd=cwd)
        else:  # new branch: just the last commit
            out = _git("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", after, cwd=cwd)
        return [line for line in out.splitlines() if line]
    except (subprocess.CalledProcessError, FileNotFoundError):
        files = set()
        for commit in event.payload.get("commits") or []:
            for key in ("added", "modified", "removed"):
                files.update(commit.get(key) or [])
        return sorted(files) or None


def qualifiers(event: Event) -> set[str]:
    """What can follow the dot in an event spec, e.g. workflow_run.failed or push.main."""
    p = event.payload
    quals = set()
    if p.get("action"):
        quals.add(p["action"])
    if event.name == "workflow_run":
        conclusion = (p.get("workflow_run") or {}).get("conclusion") or ""
        quals.update({conclusion, CONCLUSION_ALIASES.get(conclusion, conclusion)})
    if event.name == "push":
        quals.add(p.get("ref", "").removeprefix("refs/heads/"))
    quals.discard("")
    return quals


def match(routine: Routine, event: Event, cwd: Path, branch_prefix: str) -> tuple[bool, str]:
    """Does this routine run for this event? Returns (yes/no, reason)."""
    if event.name == "schedule":
        ok = event.schedule in routine.schedules
        return ok, "schedule matches" if ok else f"not scheduled for '{event.schedule}'"

    specs = [s for s in routine.events if s.partition(".")[0] == event.name]
    if not specs:
        return False, f"no '{event.name}' trigger"
    quals = qualifiers(event)
    if not any(not s.partition(".")[2] or s.partition(".")[2] in quals for s in specs):
        return False, f"'{event.name}' with {sorted(quals) or 'no qualifier'} doesn't match {specs}"

    p = event.payload
    if event.name == "push":
        ref = p.get("ref", "")
        if not ref.startswith("refs/heads/") or p.get("deleted"):
            return False, "not a branch push"
        branch = ref.removeprefix("refs/heads/")
        has_branch_qualifier = any(s.partition(".")[2] for s in specs)
        if not has_branch_qualifier and not matches_any(branch, routine.branches or [event.default_branch]):
            return False, f"branch '{branch}' not watched"
        if branch.startswith(branch_prefix):
            return False, "push to the agent's own branch"
        message = (p.get("head_commit") or {}).get("message", "")
        if "[skip proactive]" in message:
            return False, "commit message has [skip proactive]"
        if routine.paths or routine.paths_ignore:
            files = changed_files(event, cwd)
            if files is not None:
                if routine.paths and not any(matches_any(f, routine.paths) for f in files):
                    return False, "no changed file matches `paths`"
                if routine.paths_ignore and all(matches_any(f, routine.paths_ignore) for f in files):
                    return False, "every changed file matches `paths_ignore`"

    if event.name == "workflow_run":
        run = p.get("workflow_run") or {}
        if routine.workflows and run.get("name") not in routine.workflows:
            return False, f"workflow '{run.get('name')}' not in {routine.workflows}"
        if (run.get("head_branch") or "").startswith(branch_prefix):
            return False, "run is on the agent's own branch"
        if "run-tests" in routine.can and is_fork_run(event):
            return False, "the CI run is from a fork: its code isn't run here, for safety"

    if event.name.startswith("pull_request") and routine.branches:
        base = ((p.get("pull_request") or {}).get("base") or {}).get("ref", "")
        if not matches_any(base, routine.branches):
            return False, f"PR base '{base}' not watched"

    return True, "trigger matches"


# ---------- the commit CI tested (for rerunning tests) ----------


def is_fork_run(event: Event) -> bool:
    """A workflow_run whose code comes from another repository (a PR from a fork)."""
    run = event.payload.get("workflow_run") or {}
    head = (run.get("head_repository") or {}).get("full_name")
    base = (event.payload.get("repository") or {}).get("full_name") or event.repo
    return bool(head and base and head != base)


def ci_revision(event: Event, cwd: Path) -> tuple[Path | None, str]:
    """The checkout of the commit CI tested, if the workflow prepared it, and a note for the agent.

    The workflow checks that commit out into CI_REVISION_DIR (only for runs from this repository),
    separate from the trusted kit that runs the agent. We use it only if it's really that commit.
    """
    run = event.payload.get("workflow_run") or {}
    sha = run.get("head_sha") or ""
    if event.name != "workflow_run" or not sha:
        return None, "No CI revision is checked out: tests run on the current checkout."
    if is_fork_run(event):
        return None, "This CI run is from a fork. Its code isn't run here, so don't rerun tests."
    rel = os.getenv("CI_REVISION_DIR", "")
    if not rel:
        return None, (f"The commit CI tested (`{sha[:7]}`) isn't checked out, so tests would run on the current "
                      "checkout instead. Only rerun tests if `git rev-parse HEAD` equals that commit.")
    path = (cwd / rel).resolve()
    try:
        head = _git("rev-parse", "HEAD", cwd=path).strip()
    except (subprocess.CalledProcessError, FileNotFoundError, NotADirectoryError):
        head = ""
    if head != sha:
        return None, (f"The commit CI tested (`{sha[:7]}`) couldn't be checked out at `{rel}/`. "
                      "Don't rerun tests: report `failed` and say so.")
    return path, (f"The commit CI tested (`{sha[:7]}`) is checked out at `{rel}/`. "
                  "run_tests.py (see \"How\" below) runs tests on a copy of it, so reruns test exactly what CI tested.")


# ---------- describing the event to the agent ----------


def describe(event: Event, cwd: Path) -> tuple[str, dict, dict]:
    """Returns (markdown for the prompt, values for {{placeholders}}, trigger for the run record)."""
    p = event.payload
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    values: dict = {"now": now, "repo": event.repo, "default_branch": event.default_branch}
    lines: list[str] = []

    if event.manual:
        # No event data on a manual run: point event-based routines at the latest real data instead.
        latest_failed = "the latest failed CI run (find it with `gh run list --status failure --limit 1`)"
        values.update(
            branch=event.default_branch, before="HEAD~1", after="HEAD",
            run_id=latest_failed, run_url=latest_failed, head_sha="of that run", head_branch=event.default_branch,
        )
        lines += [
            f"Started manually at {now}, not by an event.",
            "- If this task is about a push, treat the latest commit on "
            f"`{event.default_branch}` as the push: `git show --stat HEAD`, `git diff HEAD~1 HEAD`.",
            "- If it's about a failed CI run, use the most recent failed run: `gh run list --status failure --limit 1`.",
        ]
        trigger = {"type": "manual", "value": "Run workflow" if event.name == "workflow_dispatch" else "local"}
    elif event.name == "schedule":
        lines.append(f"Started by the schedule `{event.schedule}` (UTC) at {now}.")
        trigger = {"type": "schedule", "value": event.schedule}
    elif event.name == "push":
        branch = p.get("ref", "").removeprefix("refs/heads/")
        before, after = p.get("before", ""), p.get("after", "")
        values.update(branch=branch, before=before, after=after)
        lines += [
            f"A push to `{branch}` at {now}.",
            f"- Commits: {len(p.get('commits') or [])} (`{before[:7]}..{after[:7]}`). "
            f"See the diff with `git diff {before} {after}`"
            if before and before != ZERO_SHA
            else f"- New branch, head commit `{after[:7]}`.",
            f"- Pushed by: {(p.get('pusher') or {}).get('name', 'unknown')}",
        ]
        if p.get("compare"):
            lines.append(f"- Compare: {p['compare']}")
        files = changed_files(event, cwd)
        if files is not None:
            lines.append(f"- Changed files ({len(files)}):")
            lines += [f"  - {f}" for f in files[:MAX_FILES_IN_PROMPT]]
            if len(files) > MAX_FILES_IN_PROMPT:
                lines.append(f"  - ... and {len(files) - MAX_FILES_IN_PROMPT} more (use git diff --name-only)")
        trigger = {"type": "event", "value": f"push.{branch}"}
    elif event.name == "workflow_run":
        run = p.get("workflow_run") or {}
        conclusion = run.get("conclusion", "")
        values.update(
            run_id=run.get("id"), run_url=run.get("html_url"), workflow=run.get("name"),
            head_branch=run.get("head_branch"), head_sha=run.get("head_sha"),
        )
        lines += [
            f"The workflow **{run.get('name')}** finished with `{conclusion}` at {now}.",
            f"- Run: {run.get('html_url')} (id `{run.get('id')}`)",
            f"- Branch `{run.get('head_branch')}`, commit `{(run.get('head_sha') or '')[:7]}`, "
            f"started by a `{run.get('event')}` event",
            f"- Failed logs: `gh run view {run.get('id')} --log-failed`",
            f"- {ci_revision(event, cwd)[1]}",
        ]
        trigger = {"type": "event", "value": f"workflow_run.{CONCLUSION_ALIASES.get(conclusion, conclusion)}"}
    else:
        item = p.get("pull_request") or p.get("issue") or p.get("discussion") or {}
        action = p.get("action", "")
        lines.append(f"A `{event.name}` event" + (f" (`{action}`)" if action else "") + f" at {now}.")
        if item:
            values.update(number=item.get("number"), url=item.get("html_url"))
            lines.append(f"- #{item.get('number')}: {item.get('title')} ({item.get('html_url')})")
            lines.append(f"- Author: {(item.get('user') or {}).get('login', 'unknown')}")
        if p.get("comment"):
            lines.append(f"- Comment: {p['comment'].get('html_url')}")
        trigger = {"type": "event", "value": f"{event.name}.{action}" if action else event.name}

    return "\n".join(lines), values, trigger
