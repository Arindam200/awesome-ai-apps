"""The stations on the line. Agent stations call a model; code stations just run code.

Stripe calls this split "blueprints": agent nodes get latitude to decide, while
deterministic nodes (lint, push) never invoke an LLM. Same here: spec, scenarios,
build and judge are agents; checks, validate and the gate are plain Python.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from openai import OpenAIError

import prompts
from models import EmptyReply, complete, parse_json
from sandbox import run_python, sync_code
from tools import TOOLS, Workspace, parse_unittest, run_unit_tests

Emit = Callable[..., None]
MAX_BUILD_TURNS = int(os.getenv("MAX_BUILD_TURNS", "40"))
STUCK_AFTER = 10  # tool calls in a row without writing a file


# --- spec (agent) -----------------------------------------------------------------------------


def write_spec(seed: str) -> str:
    """Seed -> SPEC.md. The seed can be two lines; the spec has to pin down every format."""
    msg = complete(
        "spec",
        [{"role": "system", "content": prompts.SPEC}, {"role": "user", "content": f"Seed:\n\n{seed}"}],
        temperature=0.3,
        max_tokens=24000,
    )
    spec = (msg.content or "").strip()
    if spec.startswith("```"):
        spec = spec.strip("`").removeprefix("markdown").strip()
    return spec


# --- scenarios (agent) --------------------------------------------------------------------------


def write_scenarios(spec: str, n: int) -> list[dict]:
    """SPEC.md -> holdout scenarios. Written from the spec alone, never from the code."""
    system = prompts.SCENARIOS.replace("{n}", str(n))
    msg = complete(
        "scenarios",
        [{"role": "system", "content": system}, {"role": "user", "content": f"SPEC.md:\n\n{spec}"}],
        json_mode=True,
        temperature=0.4,
        max_tokens=32000,
    )
    scenarios = [s for s in parse_json(msg.content).get("scenarios", []) if s.get("steps")][:n]
    if not scenarios:
        raise ValueError("the scenarios station returned no usable scenarios")
    for i, s in enumerate(scenarios, 1):
        s["id"] = f"S{i:02d}"
        # Every third scenario is sealed: scored, but never turned into feedback for the builder.
        s["sealed"] = i % 3 == 0
    return scenarios


# --- build (agent loop) -------------------------------------------------------------------------


@dataclass
class BuildResult:
    turns: int = 0
    tool_calls: int = 0
    finished: bool = False
    summary: str = ""
    files: list[str] = field(default_factory=list)


def build(spec: str, ws: Workspace, emit: Emit, notes: str = "") -> BuildResult:
    """The coding agent: a tool loop that runs until it calls finish or runs out of turns.

    Each round starts a fresh conversation. The code carries over on disk, the chat history doesn't.
    """
    user = f"SPEC.md:\n\n{spec}"
    if notes:
        user += "\n\n" + notes
    messages = [{"role": "system", "content": prompts.BUILD}, {"role": "user", "content": user}]
    result = BuildResult()
    ws.files_written.clear()
    since_write: list[str] = []  # tool calls since the last file write, to spot a stuck loop
    nudges = 0
    for turn in range(1, MAX_BUILD_TURNS + 1):
        result.turns = turn
        # A full app.py is ~5k tokens. A reply that runs past 10k is a runaway generation, not code.
        msg = complete("build", messages, tools=TOOLS, temperature=0.2, max_tokens=10000, allow_truncated=True)
        if msg is None:
            messages.append({"role": "user", "content": prompts.TRUNCATED})
            emit("tool", name="truncated", detail="reply hit the output limit and was discarded")
            continue
        calls = msg.tool_calls or []
        assistant: dict = {"role": "assistant", "content": msg.content or ""}
        if calls:
            assistant["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.function.name, "arguments": c.function.arguments},
                }
                for c in calls
            ]
        messages.append(assistant)
        if not calls:
            # No tool call means the model thinks it's done. Treat it as finish.
            result.finished, result.summary = True, msg.content or ""
            break
        for c in calls:
            result.tool_calls += 1
            if c.function.name == "finish":
                result.finished = True
                try:
                    result.summary = json.loads(c.function.arguments or "{}").get("summary", "")
                except json.JSONDecodeError:
                    result.summary = ""
                out = "ok"
            else:
                out = ws.call(c.function.name, c.function.arguments)
                emit("tool", name=c.function.name, detail=_tool_detail(c.function.name, c.function.arguments, out))
                if c.function.name == "write_file":
                    since_write.clear()
                else:
                    since_write.append(f"{c.function.name}:{c.function.arguments}")
            messages.append({"role": "tool", "tool_call_id": c.id, "content": out})
        if result.finished:
            break
        # A model without a thinking budget can loop: the same check three times, or a long run of
        # checks that vary a little each time (one run grew a --tag list for 37 calls). Interrupt it,
        # and if it ignores three interruptions, end the pass and let the checks station take over.
        repeated = since_write and max(since_write.count(sig) for sig in set(since_write)) >= 3
        if repeated or len(since_write) >= STUCK_AFTER:
            nudges += 1
            since_write.clear()
            if nudges > 3:
                emit("tool", name="nudge", detail="still stuck after three nudges: ending this build pass")
                break
            messages.append({"role": "user", "content": prompts.STUCK})
            emit("tool", name="nudge", detail="tool calls without a change: nudged the builder")
    result.files = sorted(ws.files_written)
    return result


def _tool_detail(name: str, raw: str, out: str) -> str:
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError:
        args = {}
    if name == "write_file":
        return out
    if name == "read_file":
        return f"read {args.get('path', '?')}"
    if name == "run_tests":
        return out.splitlines()[-1] if out else ""
    if name == "run_app":
        cmds = args.get("commands") or []
        return " ; ".join(f"app.py {c}" for c in cmds)[:200]
    return name


# --- checks (code) ------------------------------------------------------------------------------


@dataclass
class ChecksResult:
    ok: bool
    lint_errors: int
    tests_run: int
    tests_failed: int
    output: str


def run_checks(ws: Workspace) -> ChecksResult:
    """Deterministic gate before QA: lint for real errors, then the builder's own unit tests.

    Shift feedback left: if a cheap check can catch it, don't spend judge tokens on it.
    """
    root = ws.root
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--fix", "--quiet", "--select", "F401", str(root)],
        check=False,
        capture_output=True,
    )
    lint = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--quiet",
            "--select",
            "E9,F63,F7,F82",
            "--output-format",
            "concise",
            str(root),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    lint_out = lint.stdout.strip().replace(str(root) + "/", "")
    lint_errors = len([line for line in lint_out.splitlines() if line.strip() and ":" in line])

    if not (root / "app.py").exists():
        return ChecksResult(False, lint_errors, 0, 0, "app.py is missing")
    if not (root / "tests").is_dir():
        return ChecksResult(False, lint_errors, 0, 0, "tests/ is missing: write unit tests with unittest")

    r = run_unit_tests(root, ws.scratch / "checks-run")
    ran, bad = parse_unittest(r)
    ok = lint_errors == 0 and r.ok and ran > 0
    output = ""
    if lint_errors:
        output += f"Lint errors:\n{lint_out}\n\n"
    if not r.ok or ran == 0:
        output += f"Unit tests (exit code {r.code}):\n{r.stderr}\n{r.stdout}"
    return ChecksResult(ok, lint_errors, ran, bad if r.code != 0 else 0, output.strip())


# --- validate (code) ----------------------------------------------------------------------------


def play_scenario(scenario: dict, workspace: Path, clean_room: Path) -> list[dict]:
    """Run one scenario's commands in a fresh folder with a copy of the code. Returns the trajectory."""
    if clean_room.exists():
        shutil.rmtree(clean_room)
    sync_code(workspace, clean_room)
    shutil.rmtree(clean_room / "tests", ignore_errors=True)
    for name, content in (scenario.get("files") or {}).items():
        target = (clean_room / name).resolve()
        if clean_room.resolve() in target.parents:  # starting files stay inside the room
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content if isinstance(content, str) else json.dumps(content))
    trajectory = []
    for step in scenario["steps"]:
        try:
            argv = shlex.split(step["args"])
        except ValueError:
            argv = step["args"].split()
        r = run_python(["app.py", *argv], clean_room)
        trajectory.append(
            {
                "args": step["args"],
                "expect": step["expect"],
                "exit_code": r.code,
                "stdout": r.stdout,
                "stderr": r.stderr,
                "timed_out": r.timed_out,
                "crashed": "Traceback (most recent call last)" in r.stderr,
            }
        )
    return trajectory


def hard_failures(trajectories: dict[str, list[dict]]) -> list[str]:
    """Hangs and crashes. Not a matter of judgment, so they block shipping whatever the score says.

    Reported as the command name and the kind of failure only, so even a sealed scenario can
    report one without revealing its inputs.
    """
    found: list[str] = []
    for steps in trajectories.values():
        for t in steps:
            command = (t["args"].split() or ["(no command)"])[0]
            if t.get("timed_out"):
                note = f"`{command}` never finished: it was killed after the time limit"
            elif t.get("crashed"):
                last = t["stderr"].strip().splitlines()[-1][:160]
                note = f"`{command}` crashed with an uncaught exception: {last}"
            else:
                continue
            if note not in found:
                found.append(note)
    return found


def validate(scenarios: list[dict], workspace: Path, rooms: Path) -> dict[str, list[dict]]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {s["id"]: pool.submit(play_scenario, s, workspace, rooms / s["id"]) for s in scenarios}
        return {sid: f.result() for sid, f in futures.items()}


# --- judge (agent) ------------------------------------------------------------------------------


def judge_one(spec: str, scenario: dict, trajectory: list[dict]) -> dict:
    # The spec goes first and is identical for every call, so the provider can cache that prefix.
    steps = "\n\n".join(
        f"Step {i}: python app.py {t['args']}\nExpected: {t['expect']}\n"
        f"Exit code: {t['exit_code']}\nstdout:\n{t['stdout'] or '(empty)'}\nstderr:\n{t['stderr'] or '(empty)'}"
        for i, t in enumerate(trajectory, 1)
    )
    files = scenario.get("files") or {}
    setup = "".join(f"\nStarting file {name}:\n{content}\n" for name, content in files.items()) or (
        "\nStarting files: none. The folder was empty before step 1.\n"
    )
    user = (
        f"SPEC.md:\n\n{spec}\n\n---\nScenario: {scenario['title']}\nStory: {scenario['story']}\n{setup}"
        f"\nTrajectory:\n\n{steps}"
    )
    messages = [{"role": "system", "content": prompts.JUDGE}, {"role": "user", "content": user}]
    judge_error = False
    try:
        try:
            msg = complete("judge", messages, json_mode=True, temperature=0.0, max_tokens=12000)
        except EmptyReply:  # it reasoned through its whole budget: ask again, thinking less
            msg = complete("judge", messages, json_mode=True, temperature=0.0, max_tokens=12000, reasoning="low")
        v = parse_json(msg.content)
        p = max(0.0, min(1.0, float(v.get("satisfaction", 0))))
    except (OpenAIError, EmptyReply, ValueError, TypeError) as e:
        # A judge that can't answer doesn't get to pass the scenario, but its error isn't a bug report.
        v, p, judge_error = {"reason": f"judge error: {e}", "symptom": "", "bad_scenario": False}, 0.0, True
    return {
        "id": scenario["id"],
        "title": scenario["title"],
        "sealed": scenario["sealed"],
        "satisfaction": p,
        "satisfied": p >= 0.5,
        "bad_scenario": bool(v.get("bad_scenario", False)),
        "reason": v.get("reason", ""),
        "symptom": v.get("symptom", ""),
        "judge_error": judge_error,
    }


def judge(spec: str, scenarios: list[dict], trajectories: dict[str, list[dict]]) -> list[dict]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(judge_one, spec, s, trajectories[s["id"]]) for s in scenarios]
        return [f.result() for f in futures]


def satisfaction(verdicts: list[dict], sealed: bool | None = None) -> float:
    """StrongDM's metric: of all observed trajectories, what fraction likely satisfy the user?"""
    pool = [v for v in verdicts if not v["bad_scenario"] and (sealed is None or v["sealed"] == sealed)]
    return sum(v["satisfied"] for v in pool) / len(pool) if pool else 0.0


# --- feedback (code) ----------------------------------------------------------------------------


def feedback(verdicts: list[dict], hard: list[str], sample: int = 4) -> str:
    """Turn failures into QA notes. Symptoms only: the builder never sees a scenario.

    Hangs and crashes are reported from every scenario. Judge symptoms come only from unsealed ones.
    """
    failing = [
        v
        for v in verdicts
        if not v["satisfied"] and not v["bad_scenario"] and not v["sealed"] and not v.get("judge_error")
    ]
    total_failed = sum(1 for v in verdicts if not v["satisfied"] and not v["bad_scenario"])
    notes = [f"- {h}" for h in hard] + [f"- {v['symptom'] or v['reason']}" for v in failing[:sample]]
    head = f"{total_failed} of {len(verdicts)} hidden scenarios failed."
    if not notes:
        return head + " All failures are in sealed scenarios, so no details: re-check the spec end to end."
    return head + " What QA saw:\n" + "\n".join(notes)
