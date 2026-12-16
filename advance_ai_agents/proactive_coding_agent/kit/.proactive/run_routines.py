"""Dispatcher for the proactive coding agent.

Runs inside GitHub Actions:
1. Read every routine in .proactive/routines/*.md (YAML frontmatter + instructions).
2. Keep the routines whose trigger matches the event that started this workflow.
3. Run each one with OpenCode (headless) on Nebius Token Factory.
4. Save one run record (JSON) per routine to the `proactive-log` branch for the dashboard.

Structure only for now: functions marked TODO are not implemented yet.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
ROUTINES_DIR = ROOT / "routines"
LOG_BRANCH = "proactive-log"

MODEL_ID = os.getenv("MODEL_ID", "moonshotai/Kimi-K3.1-Pro")
PRICES = {  # USD per 1M tokens (Token Factory, Kimi K3.1 Pro)
    "input": float(os.getenv("PRICE_INPUT", "2.00")),
    "cached": float(os.getenv("PRICE_CACHED", "0.20")),
    "output": float(os.getenv("PRICE_OUTPUT", "10.00")),
}


@dataclass
class Routine:
    name: str
    schedule: str | None
    event: str | None
    can: list[str]
    instructions: str


@dataclass
class RunRecord:
    """One run = one JSON file. Same shape the dashboard reads."""

    id: str
    routine: str
    trigger: dict
    started_at: str
    duration_s: float = 0.0
    result: str = "quiet"  # acted | quiet | failed
    summary: str = ""
    details: str = ""
    outputs: list[dict] = field(default_factory=list)
    tokens: dict = field(default_factory=lambda: {"input": 0, "cached": 0, "output": 0})
    cost_usd: float = 0.0
    actions_run_url: str = ""
    model: str = MODEL_ID
    error: str | None = None


def load_routines() -> list[Routine]:
    """Parse every routine file: YAML frontmatter between --- lines, then the instructions."""
    routines = []
    for path in sorted(ROUTINES_DIR.glob("*.md")):
        _, front, body = path.read_text(encoding="utf-8").split("---", 2)
        meta = yaml.safe_load(front) or {}
        trigger = meta.get("trigger", {})
        routines.append(
            Routine(
                name=meta.get("name", path.stem),
                schedule=trigger.get("schedule"),
                event=trigger.get("event"),
                can=meta.get("can", []),
                instructions=body.strip(),
            )
        )
    return routines


def matching_routines(routines: list[Routine]) -> list[Routine]:
    """Pick the routines that should run for the event that started this workflow."""
    event = os.getenv("EVENT_NAME", "")
    if event == "workflow_dispatch":
        wanted = os.getenv("DISPATCH_ROUTINE", "")
        return [r for r in routines if r.name == wanted]
    if event == "schedule":
        cron = os.getenv("EVENT_SCHEDULE", "")
        return [r for r in routines if r.schedule == cron]
    if event == "workflow_run":
        if os.getenv("EVENT_CONCLUSION") != "failure":
            return []
        return [r for r in routines if r.event == "workflow_run.failed"]
    if event == "push":
        return [r for r in routines if r.event == "push.main"]
    return []


def run_with_opencode(routine: Routine) -> dict:
    """Run one routine headless with OpenCode and return what happened.

    TODO:
    - build the prompt: shared rules (stay quiet, never post twice, never push to main,
      label everything `proactive-agent`) + routine.instructions + event context
    - limit tools to routine.can
    - call `opencode run ...` with .proactive/opencode.json
    - collect result (acted/quiet/failed), summary, outputs (links) and token usage
    """
    raise NotImplementedError


def cost_usd(tokens: dict) -> float:
    uncached = tokens["input"] - tokens["cached"]
    return round(
        (uncached * PRICES["input"] + tokens["cached"] * PRICES["cached"] + tokens["output"] * PRICES["output"])
        / 1_000_000,
        4,
    )


def save_record(record: RunRecord) -> None:
    """Write the run record as JSON to the `proactive-log` branch.

    TODO: commit runs/<id>.json to LOG_BRANCH without touching the current checkout
    (e.g. a git worktree or the GitHub contents API).
    """
    print(json.dumps(record.__dict__, indent=2))


def main() -> None:
    for routine in matching_routines(load_routines()):
        started = datetime.now(timezone.utc)
        record = RunRecord(
            id=f"{started:%Y-%m-%dT%H-%M-%SZ}_{routine.name}",
            routine=routine.name,
            trigger={"type": os.getenv("EVENT_NAME", ""), "value": os.getenv("EVENT_SCHEDULE", "")},
            started_at=started.isoformat(timespec="seconds").replace("+00:00", "Z"),
        )
        try:
            outcome = run_with_opencode(routine)
            record.result = outcome["result"]
            record.summary = outcome["summary"]
            record.details = outcome.get("details", "")
            record.outputs = outcome.get("outputs", [])
            record.tokens = outcome["tokens"]
            record.cost_usd = cost_usd(record.tokens)
        except Exception as exc:  # a failed routine is recorded, never hidden
            record.result = "failed"
            record.error = str(exc)
        record.duration_s = round((datetime.now(timezone.utc) - started).total_seconds(), 1)
        save_record(record)


if __name__ == "__main__":
    main()
