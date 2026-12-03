"""The factory: a blueprint of stations and the loop that runs it.

    seed -> spec -> scenarios (hidden) -> build -> checks -> validate -> judge -> gate
                                            ^                                    |
                                            +------ QA notes (symptoms) ---------+

The gate ships when satisfaction reaches the target and no scenario hung or
crashed, sends QA notes back to the builder while rounds remain, and otherwise
hands the run back to a human.

Everything a run produces lands in runs/<id>/:
    seed.md, SPEC.md         the intent, before and after the spec station
    holdout/                 scenarios. Outside the workspace, so the builder can't read them
    workspace/               the builder's only world
    rounds/round-N/          checks output, trajectories and verdicts for each round
    events.jsonl, state.json the run log and the latest checkpoint
    REPORT.md, dist/         the outcome
"""

from __future__ import annotations

import json
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import prompts
import sandbox
import stations
from models import LEDGER, STYLESHEET, label
from tools import Workspace


@dataclass(frozen=True)
class Station:
    name: str
    kind: str  # "agent" calls a model, "code" just runs code
    does: str

    @property
    def model(self) -> str | None:
        return STYLESHEET.get(self.name) if self.kind == "agent" else None


BLUEPRINT = [
    Station("spec", "agent", "seed -> SPEC.md"),
    Station("scenarios", "agent", "SPEC.md -> hidden holdout scenarios"),
    Station("build", "agent", "SPEC.md + QA notes -> code and unit tests"),
    Station("checks", "code", "lint + the builder's own tests, before QA"),
    Station("validate", "code", "play every scenario in a clean room"),
    Station("judge", "agent", "score each trajectory -> satisfaction"),
    Station("gate", "code", "ship, loop with QA notes, or hand back"),
]

RUNS_DIR = Path(__file__).parent / "runs"


def slug(text: str) -> str:
    first = next((line for line in text.splitlines() if line.strip()), "run")
    return re.sub(r"[^a-z0-9]+", "-", first.lower().lstrip("# ").replace("seed:", "")).strip("-")[:32] or "run"


class Run:
    """The files and the event log of one factory run."""

    def __init__(self, seed: str, root: Path | None = None):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = root or RUNS_DIR / f"{stamp}-{slug(seed)}"
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "seed.md").write_text(seed)
        self.workspace = Workspace(self.dir / "workspace", self.dir / "scratch")
        self.started = time.monotonic()

    def write(self, rel: str, content) -> Path:
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content if isinstance(content, str) else json.dumps(content, indent=2))
        return p

    def log(self, event: dict) -> None:
        with (self.dir / "events.jsonl").open("a") as f:
            f.write(json.dumps(event) + "\n")


def run_factory(
    seed: str,
    *,
    target: float = 0.9,
    max_rounds: int = 3,
    n_scenarios: int = 10,
    max_reworks: int = 2,
    approve_spec: Callable[[Path], bool] | None = None,
    on_event: Callable[[dict], None] = lambda _event: None,
    run_root: Path | None = None,
) -> dict:
    """Turn a seed into a program. Returns the final state (also saved as state.json)."""
    jail = sandbox.mode()  # fail before spending tokens if model-written code would run unsandboxed
    LEDGER.reset()  # one ledger per run, even when the Streamlit app runs several in one process
    run = Run(seed, run_root)
    state: dict = {"run_dir": str(run.dir), "status": "running", "rounds": [], "target": target}

    def emit(type_: str, **data) -> None:
        event = {"type": type_, "t": round(time.monotonic() - run.started, 2), "cost": round(LEDGER.total(), 5), **data}
        run.log(event)
        on_event(event)

    def checkpoint(at: str) -> None:
        state.update(at=at, cost=LEDGER.total(), ledger=LEDGER.by_station())
        run.write("state.json", state)

    emit("start", run_dir=str(run.dir), sandbox=jail, stylesheet={s.name: s.model for s in BLUEPRINT if s.model})

    # 1. spec (agent)
    emit("station", station="spec", status="running", model=STYLESHEET["spec"])
    spec = stations.write_spec(seed)
    spec_path = run.write("SPEC.md", spec)
    emit(
        "station",
        station="spec",
        status="done",
        detail=f"SPEC.md, {len(spec.splitlines())} lines",
        spend=LEDGER.total("spec"),
    )
    checkpoint("spec")

    # Optional human gate (Shapiro's level 4). Without it the line runs dark (level 5).
    if approve_spec:
        emit("gate", station="spec", status="waiting", detail="waiting for a human to approve SPEC.md")
        if not approve_spec(spec_path):
            state["status"] = "stopped"
            checkpoint("spec-gate")
            emit("end", status="stopped")
            return state
        spec = spec_path.read_text()

    # 2. scenarios (agent): written from the spec only, stored outside the workspace
    emit("station", station="scenarios", status="running", model=STYLESHEET["scenarios"])
    scenarios = stations.write_scenarios(spec, n_scenarios)
    run.write("holdout/scenarios.json", scenarios)
    sealed = sum(s["sealed"] for s in scenarios)
    emit(
        "station", station="scenarios", status="done",
        detail=f"{len(scenarios)} hidden scenarios ({sealed} sealed)", spend=LEDGER.total("scenarios"),
    )  # fmt: skip
    checkpoint("scenarios")

    notes = ""
    for rnd in range(1, max_rounds + 1):
        emit("round", round=rnd)
        rdir = f"rounds/round-{rnd}"

        # 3. build (agent loop), then 4. checks (code), reworking until the checks pass
        build_notes, attempts = notes, 0
        while True:
            emit("station", station="build", status="running", round=rnd, model=STYLESHEET["build"])
            spent = LEDGER.total("build")
            b = stations.build(spec, run.workspace, emit, notes=build_notes)
            emit(
                "station", station="build", status="done", round=rnd,
                detail=f"{b.tool_calls} tool calls, {len(b.files)} files", spend=LEDGER.total("build") - spent,
            )  # fmt: skip

            emit("station", station="checks", status="running", round=rnd)
            c = stations.run_checks(run.workspace)
            run.write(f"{rdir}/checks.txt", c.output or "ok")
            detail = f"lint errors {c.lint_errors}, unit tests {c.tests_run - c.tests_failed}/{c.tests_run} passing"
            emit("station", station="checks", status="done" if c.ok else "failed", round=rnd, detail=detail)
            if c.ok or attempts >= max_reworks:
                break
            attempts += 1
            build_notes = (notes + "\n\n" if notes else "") + prompts.CHECKS_FAILED.format(output=c.output[-3000:])

        # 5. validate (code): every scenario in its own clean room
        emit("station", station="validate", status="running", round=rnd)
        trajectories = stations.validate(scenarios, run.workspace.root, run.dir / "scratch" / "rooms")
        run.write(f"{rdir}/trajectories.json", trajectories)
        steps = sum(len(t) for t in trajectories.values())
        emit(
            "station",
            station="validate",
            status="done",
            round=rnd,
            detail=f"{len(scenarios)} scenarios, {steps} commands",
        )

        # 6. judge (agent): satisfaction instead of a green/red test suite
        emit("station", station="judge", status="running", round=rnd, model=STYLESHEET["judge"])
        spent = LEDGER.total("judge")
        verdicts = stations.judge(spec, scenarios, trajectories)
        run.write(f"{rdir}/verdicts.json", verdicts)
        score = stations.satisfaction(verdicts)
        sealed_score = stations.satisfaction(verdicts, sealed=True)
        passed = sum(v["satisfied"] for v in verdicts if not v["bad_scenario"])
        valid = sum(not v["bad_scenario"] for v in verdicts)
        flagged = [v["id"] for v in verdicts if v["bad_scenario"]]
        emit(
            "station", station="judge", status="done", round=rnd, spend=LEDGER.total("judge") - spent,
            detail=f"satisfaction {score:.2f} ({passed}/{valid}), sealed {sealed_score:.2f}"
            + (f", {len(flagged)} scenario(s) flagged as wrong" if flagged else ""),
            verdicts=verdicts,
        )  # fmt: skip
        state["rounds"].append(
            {"round": rnd, "satisfaction": score, "sealed": sealed_score, "passed": passed, "valid": valid,
             "flagged": flagged, "checks_ok": c.ok, "unit_tests": c.tests_run, "cost": LEDGER.total()}
        )  # fmt: skip

        # 7. gate (code): the score is a probability, but a hang or a crash is never acceptable
        hard = stations.hard_failures(trajectories)
        state["rounds"][-1]["hard_failures"] = hard
        if score >= target and not hard:
            state["status"] = "shipped"
            emit("station", station="gate", status="done", round=rnd, detail=f"{score:.2f} >= {target}: ship")
            break
        why = f"{score:.2f} < {target}" if score < target else f"{score:.2f}, but hangs or crashes: {len(hard)}"
        if rnd == max_rounds:
            state["status"] = "handed back"
            emit("station", station="gate", status="failed", round=rnd, detail=f"{why} after {rnd} rounds: hand back")
            break
        notes = prompts.REWORK.format(notes=stations.feedback(verdicts, hard))
        run.write(f"{rdir}/qa-notes.md", notes)
        emit("station", station="gate", status="loop", round=rnd, detail=f"{why}: QA notes back to build", notes=notes)
        checkpoint(f"round-{rnd}")

    if state["status"] == "shipped":
        shutil.copytree(run.workspace.root, run.dir / "dist", dirs_exist_ok=True)
    run.write("ledger.json", LEDGER.to_json())
    run.write("REPORT.md", report(state, run))
    checkpoint("end")
    emit("end", status=state["status"], cost=LEDGER.total(), seconds=round(time.monotonic() - run.started))
    return state


def report(state: dict, run: Run) -> str:
    lines = [
        f"# Factory report: {state['status']}",
        "",
        f"Target satisfaction: {state['target']}",
        "",
        "| Round | Satisfaction | Sealed | Passed | Hangs or crashes | Unit tests | Cost so far |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in state["rounds"]:
        lines.append(
            f"| {r['round']} | {r['satisfaction']:.2f} | {r['sealed']:.2f} | {r['passed']}/{r['valid']} "
            f"| {len(r.get('hard_failures', []))} | {r['unit_tests']} | ${r['cost']:.4f} |"
        )
    lines += [
        "",
        "## Spend by station",
        "",
        "| Station | Model | Calls | Input | Cached | Output | Cost |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, row in LEDGER.by_station().items():
        lines.append(
            f"| {name} | {label(row['model'])} | {row['calls']} | {row['input']:,} | {row['cached']:,} "
            f"| {row['output']:,} | ${row['cost']:.4f} |"
        )
    lines += ["", f"**Total: ${LEDGER.total():.4f}**", ""]
    last = run.dir / f"rounds/round-{len(state['rounds'])}/verdicts.json"
    if last.exists():
        lines += ["## Final verdicts", ""]
        for v in json.loads(last.read_text()):
            mark = "flagged" if v["bad_scenario"] else ("pass" if v["satisfied"] else "FAIL")
            sealed = " (sealed)" if v["sealed"] else ""
            lines.append(f"- **{v['id']}{sealed}** {v['title']}: {mark}, {v['satisfaction']:.2f}. {v['reason']}")
    return "\n".join(lines) + "\n"
