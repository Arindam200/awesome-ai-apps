"""Proactive coding agent: runs your routines with OpenCode when a schedule or GitHub event fires.

In GitHub Actions (the workflow calls these):
    python .proactive/run_routines.py plan      # which routines match this event (no model calls)
    python .proactive/run_routines.py run       # run them

On your machine (from the repo root, with NEBIUS_API_KEY set and `gh` logged in):
    python .proactive/run_routines.py check                          # validate routines + workflow triggers
    python .proactive/run_routines.py list                           # show routines and their triggers
    python .proactive/run_routines.py run --routine morning-brief    # run one now
    python .proactive/run_routines.py run --routine stale-prs --set idle_days=0 --dry-run
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from dispatcher import events, github, records, stop  # noqa: E402
from dispatcher.agent import AgentError, Terminated, run_agent  # noqa: E402
from dispatcher.config import (  # noqa: E402
    IN_ACTIONS, KIT_DIR, ROUTINES_DIR, TOOLS_DIR, Config, ConfigError, load_config, repo_dir, workflow_file,
)
from dispatcher.permissions import build_permission, describe_allowed  # noqa: E402
from dispatcher.routines import Routine, load_routines, render  # noqa: E402

RESULT_FORMAT = """\
When you're done, end your final message with this block (valid JSON, nothing after it):

<proactive-result>
{"result": "acted" | "quiet" | "failed",
 "summary": "one line: what you did, or why there was nothing to do",
 "details": "a few lines with specifics (optional)",
 "outputs": [{"kind": "issue" | "comment" | "pr", "title": "...", "url": "https://github.com/..."}]}
</proactive-result>

- "acted": you created or updated something. List every issue, comment and PR in outputs.
- "quiet": nothing needed doing. outputs is [].
- "failed": you couldn't finish (missing data, denied command, broken setup). Say why in summary."""


# ---------- setup ----------


def parse_settings(raw: list[str] | str | None) -> dict:
    """'idle_days=0, lookback_hours=48' or ['idle_days=0'] -> dict (numbers become numbers)."""
    items = raw if isinstance(raw, list) else str(raw or "").split(",")
    settings = {}
    for item in items:
        if "=" not in item:
            continue
        key, value = (s.strip() for s in item.split("=", 1))
        settings[key] = yaml.safe_load(value) if value else ""
    return settings


def current_event(cwd: Path, cli_routines: list[str] | None) -> events.Event:
    if IN_ACTIONS and not cli_routines:
        return events.from_github_env()
    return events.manual_event(github.repo_from_git(cwd), github.default_branch(cwd))


def select(routines: list[Routine], event: events.Event, cwd: Path, cfg: Config,
           cli_routines: list[str] | None) -> tuple[list[Routine], list[str]]:
    """Routines to run now, plus notes on why others were skipped."""
    notes = []
    if event.manual:
        wanted = events.requested_routines(event, cli_routines)
        if "all" in wanted:
            return [r for r in routines if r.enabled], notes
        by_name = {r.name: r for r in routines}
        unknown = [n for n in wanted if n not in by_name]
        if unknown:
            notes.append(f"Unknown routine(s): {', '.join(unknown)}. Available: {', '.join(by_name)}")
        return [by_name[n] for n in wanted if n in by_name], notes  # manual runs work even if disabled
    chosen = []
    for r in routines:
        if not r.enabled:
            continue
        ok, reason = events.match(r, event, cwd, cfg.branch_prefix)
        (chosen.append(r) if ok else notes.append(f"{r.name}: skipped ({reason})"))
    return chosen, notes


# ---------- one routine ----------


def build_prompt(r: Routine, cfg: Config, event: events.Event, cwd: Path, log: records.LogBranch | None,
                 overrides: dict, dry_run: bool) -> tuple[str, dict]:
    context, values, trigger = events.describe(event, cwd)
    settings = {**r.settings, **overrides}
    lookback = float(settings.get("lookback_hours", 24))
    last = log.last_run(r.name) if log else None
    since = last["started_at"] if last else records.iso(records.utc_now() - timedelta(hours=lookback))
    values.update(settings, routine=r.name, label=cfg.label, branch_prefix=cfg.branch_prefix, since=since,
                  tools=tools_path(cwd),
                  # a fresh branch for each new PR, so an old branch (e.g. from a merged PR) is never reused
                  new_branch=f"{cfg.branch_prefix}{r.name}-{records.utc_now():%Y%m%d-%H%M%S}")

    rules, _ = render((KIT_DIR / "rules.md").read_text(encoding="utf-8"), values)
    task, missing = render(r.instructions, values)
    if missing:
        print(f"  note: no value for {sorted(missing)} in {r.path.name}")
    try:
        existing = github.open_items(cfg.label, cwd)
    except (RuntimeError, ValueError) as exc:
        existing = f"(couldn't list them: {exc}). Search with `gh` before creating anything."

    since_note = f"Last successful run of this routine: {since}." if last else f"Look back to {since}."
    dry = ("\n\n**DRY RUN:** you can only read. Don't create or change anything. Report what you *would* "
           "do, with result \"quiet\" and the plan in details.") if dry_run else ""
    prompt = (
        f"{rules}\n\n## Your task: {r.title}\n\n{task}\n\n"
        f"## What started this run\n\n{context}\n{since_note}\n\n"
        f"## Items you already created (open, label `{cfg.label}`)\n\n{existing}\n\n"
        f"## What you're allowed to do\n\n{describe_allowed(r.can, dry_run, tools_path(cwd))}{dry}\n\n"
        f"## Report\n\n{RESULT_FORMAT}\n"
    )
    return prompt, trigger


def reset_checkout(cwd: Path, sha: str) -> None:
    """In CI, put the checkout back where it was so the next routine starts clean."""
    if IN_ACTIONS and sha:
        subprocess.run(["git", "checkout", "--quiet", "--force", "--detach", sha], cwd=cwd, capture_output=True)
        subprocess.run(["git", "clean", "-fdq"], cwd=cwd, capture_output=True)


def run_one(r: Routine, cfg: Config, event: events.Event, cwd: Path, log: records.LogBranch | None,
            overrides: dict, dry_run: bool) -> records.RunRecord:
    started = records.utc_now()
    model = r.model or cfg.model
    record = records.RunRecord(
        id=f"{started:%Y-%m-%dT%H-%M-%SZ}_{r.name}",
        routine=r.name,
        trigger={},
        started_at=records.iso(started),
        actions_run_url=event.run_url,
        model=model.split("/", 1)[-1],
        dry_run=dry_run,
    )
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True).stdout.strip()
    try:
        prompt, record.trigger = build_prompt(r, cfg, event, cwd, log, overrides, dry_run)
        if os.getenv("PROACTIVE_PRINT_PROMPT") == "1":
            print(prompt)
        if r.writes and not dry_run:
            github.ensure_label(cfg.label, cwd)
        permission = build_permission(r.can, cfg.commands, r.commands, cfg.branch_prefix, dry_run, tools_path(cwd))
        test_dir, _ = events.ci_revision(event, cwd)
        tool_env = {  # read by the scripts in tools/
            "PROACTIVE_BRANCH_PREFIX": cfg.branch_prefix,
            "PROACTIVE_DEFAULT_BRANCH": event.default_branch,
            "PROACTIVE_TEST_PATTERNS": json.dumps(cfg.commands.get("run-tests", [])),
            "PROACTIVE_TEST_DIR": str(test_dir or cwd),
            "PROACTIVE_TEST_IMAGE": cfg.tests_image,
            "PROACTIVE_TEST_SETUP": cfg.tests_setup,
            "PROACTIVE_TEST_TIMEOUT": str(cfg.tests_timeout),
            "PROACTIVE_TEST_CONTAINER": test_container_name(),
        }
        outcome = run_agent(prompt, model, permission, r.max_steps or cfg.max_steps,
                            r.timeout_minutes or cfg.timeout_minutes, cwd, tool_env)
        record.result, record.summary, record.details = outcome.result, outcome.summary, outcome.details
        record.outputs, record.tokens = outcome.outputs, outcome.tokens
        if outcome.result == "failed":
            record.error = outcome.summary
    except Terminated as exc:  # before AgentError: it's a subclass
        record.result, record.error, record.summary, record.tokens = "failed", str(exc), str(exc), exc.tokens
        record.details = exc.transcript[-1500:]
    except AgentError as exc:
        record.result, record.error, record.tokens = "failed", str(exc), exc.tokens
        record.summary = str(exc)
        record.details = exc.transcript[-1500:]
    except Exception as exc:  # a failed routine is recorded, never hidden
        record.result, record.error = "failed", f"{type(exc).__name__}: {exc}"
        record.summary = record.error
        if stop.requested():  # e.g. a git/gh call cut short by the stop
            record.details = stop.message()
    finally:
        reset_checkout(cwd, head)
    record.cost_usd = records.cost_usd(record.tokens, cfg.prices)
    record.duration_s = round((records.utc_now() - started).total_seconds(), 1)
    return record


# ---------- routines.json for the dashboard ----------


def next_run(cron: str) -> str | None:
    try:
        from croniter import croniter
    except ImportError:
        return None
    return records.iso(croniter(cron, records.utc_now()).get_next(type(records.utc_now())))


def trigger_label(r: Routine) -> dict:
    if r.schedules:
        return {"type": "schedule", "value": r.schedules[0], "label": f"{r.schedules[0]} (UTC)"}
    if r.events:
        name, _, qual = r.events[0].partition(".")
        verb = {"failed": "fails", "failure": "fails", "succeeded": "passes", "success": "passes"}.get(qual, "completes")
        label = {"workflow_run": f"When {' / '.join(r.workflows) or 'CI'} {verb}",
                 "push": f"Push to {qual or ', '.join(r.branches) or 'the default branch'}"}.get(
            name, f"On {r.events[0]}")
        return {"type": "event", "value": r.events[0], "label": label}
    return {"type": "manual", "value": "", "label": "Manual only"}


def routines_json(routines: list[Routine], cfg: Config, repo: str) -> dict:
    return {
        "repo": repo,
        "model": cfg.model.split("/", 1)[-1],
        "provider": cfg.provider_name,
        "prices_usd_per_1m_tokens": cfg.prices,
        "routines": [
            {"name": r.name, "title": r.title, "description": r.description, "trigger": trigger_label(r),
             "next_run_at": next_run(r.schedules[0]) if r.schedules else None, "enabled": r.enabled}
            for r in routines
        ],
    }


# ---------- commands ----------


def cmd_plan(args, cfg: Config, cwd: Path) -> int:
    routines, errors = load_routines(ROUTINES_DIR)
    for e in errors:
        print(f"::error::{e}" if IN_ACTIONS else f"error: {e}")
    event = current_event(cwd, args.routine)
    chosen, notes = select(routines, event, cwd, cfg, args.routine)
    for n in notes:
        print(n)
    names = ",".join(r.name for r in chosen)
    print(f"Event: {event.name or 'none'}. Routines to run: {names or 'none'}")
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"has_work={'true' if chosen else 'false'}\nroutines={names}\n")
    return 1 if event.manual and not chosen else 0


def tools_path(cwd: Path) -> str:
    """How the agent calls the kit's scripts: relative when the kit is inside the repo (local runs),
    absolute for the read-only copy outside the workspace (GitHub Actions)."""
    try:
        return TOOLS_DIR.resolve().relative_to(cwd.resolve()).as_posix()
    except ValueError:
        return TOOLS_DIR.resolve().as_posix()


def test_container_name() -> str:
    run_id = os.getenv("GITHUB_RUN_ID")
    return f"proactive-tests-{run_id}-{os.getenv('GITHUB_RUN_ATTEMPT', '1')}" if run_id else f"proactive-tests-{os.getpid()}"


def remove_test_container() -> None:
    """Remove the isolated test container, if a routine started one. The code under test was copied
    into the container's own storage, so this removes everything the tests wrote too."""
    if shutil.which("docker"):
        try:
            subprocess.run(["docker", "rm", "--force", test_container_name()], capture_output=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError):
            pass


def use_token_for_git() -> None:
    """The workflow checks out without storing the job token (persist-credentials: false), so no code
    can read it from .git/config. Git gets it from this process's environment instead: only the
    dispatcher and what it starts (the agent, the scripts in tools/) see it, never the test container."""
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if not token:
        return
    server = os.getenv("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    n = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    os.environ[f"GIT_CONFIG_KEY_{n}"] = f"http.{server}/.extraheader"
    os.environ[f"GIT_CONFIG_VALUE_{n}"] = f"AUTHORIZATION: basic {basic}"
    os.environ["GIT_CONFIG_COUNT"] = str(n + 1)


def exclude_from_git(cwd: Path, rel: str) -> None:
    """Keep the CI revision checkout out of `git status` / `git add` and safe from `git clean`."""
    if not rel:
        return
    try:
        info = Path(subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=cwd,
                                   capture_output=True, text=True, check=True).stdout.strip())
        info = info if info.is_absolute() else cwd / info
        entry = f"/{rel.strip('/')}/"
        existing = info.read_text(encoding="utf-8") if info.exists() else ""
        if entry not in existing.splitlines():
            info.parent.mkdir(parents=True, exist_ok=True)
            separator = "" if not existing or existing.endswith("\n") else "\n"
            info.write_text(f"{existing}{separator}{entry}\n", encoding="utf-8")
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"warning: couldn't add {rel} to .git/info/exclude: {exc}")


def cmd_run(args, cfg: Config, cwd: Path) -> int:
    routines, errors = load_routines(ROUTINES_DIR)
    for e in errors:
        print(f"::error::{e}" if IN_ACTIONS else f"error: {e}")
    event = current_event(cwd, args.routine)
    chosen, notes = select(routines, event, cwd, cfg, args.routine)
    for n in notes:
        print(n)
    if not chosen:
        print("No routine matches this event. Nothing to do.")
        return 1 if errors or (event.manual and notes) else 0

    overrides = {**parse_settings(event.inputs.get("settings")), **parse_settings(args.set)}
    dry_run = args.dry_run or str(event.inputs.get("dry_run", "")).lower() == "true"
    push_log = records.should_push_log() and cfg.log_branch and not args.no_log
    log = records.LogBranch(cfg.log_branch, cwd) if cfg.log_branch else None
    if IN_ACTIONS:  # the agent can't run `git config`, so give its commits an author here
        for key, value in (("user.name", records.BOT_NAME), ("user.email", records.BOT_EMAIL)):
            if not subprocess.run(["git", "config", key], cwd=cwd, capture_output=True, text=True).stdout.strip():
                subprocess.run(["git", "config", key, value], cwd=cwd, check=False)
    exclude_from_git(cwd, os.getenv("CI_REVISION_DIR", ""))

    done: list[records.RunRecord] = []
    try:
        for r in chosen:
            print(f"\n▶ {r.name}{' (dry run)' if dry_run else ''}")
            if stop.requested():
                print(f"  not started: {stop.message()}")
                continue
            record = run_one(r, cfg, event, cwd, log, overrides, dry_run)
            done.append(record)
            print(f"  {record.result}: {record.summary or record.error}")
            for o in record.outputs:
                print(f"  → {o['kind']}: {o['url']}")
            print(f"  tokens in {record.tokens['input']:,} (cached {record.tokens['cached']:,}), "
                  f"out {record.tokens['output']:,} · ${record.cost_usd:.4f} · {record.duration_s}s")
            save_record(record, routines, cfg, event, log if push_log else None)
    finally:
        records.write_job_summary(done)  # even if something above went wrong
        stop.kill_leftovers()
        remove_test_container()

    return 1 if errors or stop.requested() or any(r.result == "failed" for r in done) else 0


def save_record(record: records.RunRecord, routines: list[Routine], cfg: Config, event: events.Event,
                log: records.LogBranch | None) -> None:
    """Keep the record locally and/or on the log branch. Never raises: losing a record is a warning,
    not a reason to crash the run."""
    try:
        if not IN_ACTIONS:
            print(f"  saved {records.save_local(record)}")
        if log:
            log.save({f"runs/{record.id}.json": records.to_json(record),
                      "routines.json": records.to_json(routines_json(routines, cfg, event.repo))},
                     f"run: {record.id} ({record.result})")
    except Exception as exc:
        msg = f"Could not save the record of {record.id}: {exc}"
        print(f"::warning::{msg}" if IN_ACTIONS else f"warning: {msg}")


def cmd_list(args, cfg: Config, cwd: Path) -> int:
    routines, errors = load_routines(ROUTINES_DIR)
    for r in routines:
        t = trigger_label(r)
        state = "" if r.enabled else "  [disabled]"
        print(f"{r.name:<16} {t['label']:<32} can: {', '.join(r.can)}{state}")
    for e in errors:
        print(f"error: {e}")
    return 1 if errors else 0


def workflow_triggers() -> tuple[dict, list[str]]:
    path = workflow_file()
    if not path.exists():
        return {}, [f"workflow file not found at {path}"]
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    on = data.get("on", data.get(True)) or {}  # YAML 1.1 reads `on` as true
    if isinstance(on, str):
        on = {on: {}}
    if isinstance(on, list):
        on = {name: {} for name in on}
    return {k: (v or {}) for k, v in on.items()}, []


def cmd_check(args, cfg: Config, cwd: Path) -> int:
    routines, errors = load_routines(ROUTINES_DIR)
    warnings: list[str] = []
    on, wf_errors = workflow_triggers()
    errors += wf_errors
    if on:
        crons = {str(c.get("cron", "")).strip() for c in on.get("schedule") or []}
        used = set()
        for r in routines:
            for cron in r.schedules:
                used.add(cron)
                if cron not in crons:
                    errors.append(f"{r.name}: schedule '{cron}' is missing from the workflow. Add `- cron: \"{cron}\"`")
            for spec in r.events:
                name = spec.partition(".")[0]
                if name not in on:
                    errors.append(f"{r.name}: event '{name}' is not a trigger in the workflow. Add it under `on:`")
                if name == "workflow_run":
                    watched = on["workflow_run"].get("workflows") or []
                    if r.workflows and not set(r.workflows) <= set(watched):
                        warnings.append(f"{r.name}: workflows {r.workflows} aren't all in the workflow's "
                                        f"workflow_run.workflows {watched}")
                    names = {str((yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("name", ""))
                             for p in workflow_file().parent.glob("*.y*ml")}
                    for w in watched:
                        if w not in names:
                            warnings.append(f"workflow_run watches '{w}', but no workflow here has that `name:`. "
                                            "Set it to your CI workflow's exact name")
        for cron in sorted(crons - used):
            warnings.append(f"workflow cron '{cron}' isn't used by any routine")
    if not (KIT_DIR / "opencode.json").exists():
        errors.append("opencode.json is missing")
    for e in errors:
        print(f"✗ {e}")
    for w in warnings:
        print(f"! {w}")
    print(f"{len(routines)} routine(s) OK" if not errors else f"{len(errors)} problem(s) found")
    return 1 if errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Proactive coding agent dispatcher")
    sub = parser.add_subparsers(dest="command")
    for name in ("run", "plan"):
        p = sub.add_parser(name)
        p.add_argument("--routine", action="append", help="routine name (repeatable, or 'all'); runs it now")
        if name == "run":
            p.add_argument("--dry-run", action="store_true", help="read only: report what it would do")
            p.add_argument("--set", action="append", default=[], help="setting override, e.g. idle_days=0")
            p.add_argument("--no-log", action="store_true", help="don't push the run record to the log branch")
    sub.add_parser("check")
    sub.add_parser("list")
    args = parser.parse_args()
    if args.command is None:  # plain `python run_routines.py` behaves like `run`
        args = parser.parse_args(["run"])

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    stop.install()
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"::error::{exc}" if IN_ACTIONS else f"error: {exc}")
        return 1
    cwd = repo_dir()
    if IN_ACTIONS:
        use_token_for_git()
    commands = {"run": cmd_run, "plan": cmd_plan, "check": cmd_check, "list": cmd_list}
    return commands[args.command](args, cfg, cwd)


if __name__ == "__main__":
    sys.exit(main())
