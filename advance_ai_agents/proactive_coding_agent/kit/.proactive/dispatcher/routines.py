"""Routine files: markdown with YAML frontmatter (when it runs, what it may do) + instructions."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

CAPABILITIES = {
    "read": "Read the code, git history, issues, PRs and CI runs",
    "comment-issue": "Comment on issues and edit issue labels/body",
    "create-issue": "Create issues",
    "comment-pr": "Comment on pull requests",
    "run-tests": "Run the project's test commands",
    "open-pr": "Edit files, push a branch and open or update a pull request",
}
EVENT_RE = re.compile(r"^[a-z_]+(\.[A-Za-z0-9_\-/]+)?$")
FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n(.*))?\Z", re.S)
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


class RoutineError(Exception):
    pass


def as_list(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


@dataclass
class Routine:
    name: str
    path: Path
    title: str = ""
    description: str = ""
    enabled: bool = True
    schedules: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    branches: list[str] = field(default_factory=list)  # push / pull_request base branches
    paths: list[str] = field(default_factory=list)  # push: run only if a changed file matches
    paths_ignore: list[str] = field(default_factory=list)  # push: skip if every changed file matches
    workflows: list[str] = field(default_factory=list)  # workflow_run: only these workflow names
    can: list[str] = field(default_factory=lambda: ["read"])
    commands: list[str] = field(default_factory=list)  # extra allowed shell commands
    settings: dict = field(default_factory=dict)
    model: str | None = None
    max_steps: int | None = None
    timeout_minutes: int | None = None
    instructions: str = ""

    @property
    def writes(self) -> bool:
        return any(c != "read" for c in self.can)


def parse_routine(path: Path) -> Routine:
    try:
        text = path.read_text(encoding="utf-8").lstrip("﻿").replace("\r\n", "\n")
    except UnicodeDecodeError as exc:
        raise RoutineError(f"{path.name}: not valid UTF-8 text ({exc.reason} at byte {exc.start}); save it as UTF-8") from exc
    match = FRONTMATTER_RE.match(text)
    if not match:
        raise RoutineError(f"{path.name}: must start with YAML frontmatter between '---' lines")
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise RoutineError(f"{path.name}: invalid YAML frontmatter: {exc}") from exc
    if not isinstance(meta, dict):
        raise RoutineError(f"{path.name}: frontmatter must be a mapping")
    if True in meta:  # YAML 1.1 reads a bare `on:` key as boolean true
        raise RoutineError(f"{path.name}: use `trigger:` instead of `on:`")

    trigger = meta.get("trigger") or {}
    if not isinstance(trigger, dict):
        raise RoutineError(f"{path.name}: `trigger` must be a mapping")
    settings = meta.get("settings") or {}
    if not isinstance(settings, dict):
        raise RoutineError(f"{path.name}: `settings` must be a mapping of name: value (got {type(settings).__name__})")
    for key in ("name", "title", "description", "model"):
        if meta.get(key) is not None and not isinstance(meta[key], (str, int, float)):
            raise RoutineError(f"{path.name}: `{key}` must be text")
    can = [str(c) for c in as_list(meta.get("can"))] or ["read"]
    if "read" not in can:
        can.insert(0, "read")

    routine = Routine(
        name=str(meta.get("name") or path.stem),
        path=path,
        title=str(meta.get("title") or str(meta.get("name") or path.stem).replace("-", " ").capitalize()),
        description=str(meta.get("description") or "").strip(),
        enabled=bool(meta.get("enabled", True)),
        schedules=[str(s).strip() for s in as_list(trigger.get("schedule"))],
        events=[str(e).strip() for e in as_list(trigger.get("event"))],
        branches=[str(b) for b in as_list(trigger.get("branches"))],
        paths=[str(p) for p in as_list(trigger.get("paths"))],
        paths_ignore=[str(p) for p in as_list(trigger.get("paths_ignore"))],
        workflows=[str(w) for w in as_list(trigger.get("workflows"))],
        can=can,
        commands=[str(c) for c in as_list(meta.get("commands"))],
        settings={str(k): v for k, v in settings.items()},
        model=str(meta["model"]) if meta.get("model") else None,
        max_steps=meta.get("max_steps"),
        timeout_minutes=meta.get("timeout_minutes"),
        instructions=(match.group(2) or "").strip(),
    )
    problems = validate(routine)
    if problems:
        raise RoutineError(f"{path.name}: " + "; ".join(problems))
    return routine


def validate(r: Routine) -> list[str]:
    problems = []
    if not r.instructions:
        problems.append("instructions are empty")
    unknown = [c for c in r.can if c not in CAPABILITIES]
    if unknown:
        problems.append(f"unknown capabilities {unknown} (known: {sorted(CAPABILITIES)})")
    for cron in r.schedules:
        if len(cron.split()) != 5:
            problems.append(f"schedule '{cron}' must have 5 cron fields")
        else:
            try:
                from croniter import croniter

                if not croniter.is_valid(cron):
                    problems.append(f"schedule '{cron}' is not a valid cron expression")
            except ImportError:
                pass
    for event in r.events:
        if not EVENT_RE.match(event):
            problems.append(f"event '{event}' should look like 'push' or 'workflow_run.failed'")
    for key in ("max_steps", "timeout_minutes"):
        value = getattr(r, key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value <= 0):
            problems.append(f"{key} must be a positive whole number")
    return problems


def load_routines(directory: Path) -> tuple[list[Routine], list[str]]:
    """Load every routine. A broken file is reported, it doesn't stop the others."""
    routines, errors, seen = [], [], set()
    for path in sorted(directory.glob("*.md")):
        try:
            routine = parse_routine(path)
        except (RoutineError, OSError) as exc:
            errors.append(str(exc))
            continue
        except Exception as exc:  # anything unforeseen in one file must not stop the other routines
            errors.append(f"{path.name}: could not be read ({type(exc).__name__}: {exc})")
            continue
        if routine.name in seen:
            errors.append(f"{path.name}: another routine is already named '{routine.name}'")
            continue
        seen.add(routine.name)
        routines.append(routine)
    return routines, errors


def render(text: str, values: dict) -> tuple[str, set[str]]:
    """Fill {{placeholders}}. Returns the text and the names that had no value."""
    missing = set()

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key in values and values[key] is not None:
            return str(values[key])
        missing.add(key)
        return m.group(0)

    return PLACEHOLDER_RE.sub(sub, text), missing
