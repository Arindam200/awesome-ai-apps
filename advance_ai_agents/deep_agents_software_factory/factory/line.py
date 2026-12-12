"""The factory line: a queue of tickets, a few workers in parallel, one gate, a person for risky
changes, and a lessons file that every new attempt reads.

    queue -> worker (own worktree) -> gate -> [approval if risky] -> merge into main
                 ^                      |
                 +---- symptoms --------+   (up to MAX_ATTEMPTS, then a person takes over)
"""
from __future__ import annotations

import json
import queue
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from backlog import APP_DIR, RISKY_PATHS, unique_issues
from config import MAX_ATTEMPTS, MAX_CONFLICTS, MODEL, WORKERS, make_model
from factory.events import EventLog, ModelUsage
from factory.gate import hidden_checks, last_lines, score, visible_tests
from factory.worker import build_agent, run_agent
from factory.workspace import Workspace

CONFLICT_NOTE = ("Another worker's change to the same code was merged while you worked, and your change "
                 "no longer fits on top of it. You are starting again from the latest code: read it "
                 "fresh, because it already contains that other change.")


def ticket_text(issue: dict) -> str:
    return f"{issue['id']}: {issue['title']}\n\n{issue['body']}"


class Factory:
    def __init__(self, issue_ids: list[str], log: EventLog, run_dir: Path, workers: int = WORKERS,
                 approver=None, approved_by: str = "a person", model=None):
        self.issues = unique_issues(issue_ids)
        self.log, self.run_dir = log, run_dir
        self.workers = max(1, min(workers, len(self.issues)))
        self.approver = approver                  # None = wait for decide() (the browser)
        self.approved_by = approved_by            # shown in the log: "a person" or "auto-approve"
        self.model = model or make_model()
        self.ws = Workspace(run_dir)
        self.gate_lock = threading.Lock()         # one gate: changes are checked and merged one at a time
        self.free_lanes: queue.Queue[int] = queue.Queue()
        for n in range(1, self.workers + 1):
            self.free_lanes.put(n)
        self.merged: list[str] = []
        self.handed_back: list[str] = []
        self.lessons: list[str] = []
        self.caught = 0                           # changes the gate stopped
        self.decisions: dict[str, dict] = {}
        self.lock = threading.Lock()

    # ---- the line --------------------------------------------------------------------------
    def run(self) -> dict:
        self.log.emit("run_start", mode="factory", model=MODEL, workers=self.workers,
                      issues=[{**i, "risky": i["area"] == "payments"} for i in self.issues])
        for issue in self.issues:
            self.log.emit("queued", issue=issue["id"])
        with ThreadPoolExecutor(max_workers=len(self.issues)) as pool:
            list(pool.map(self.process, self.issues))
        return finish(self.log, self.ws.repo, self.run_dir, "factory", self.issues, self.merged,
                      self.handed_back, self.caught)

    @contextmanager
    def lane(self):
        """A worker slot. Only `workers` agents run at once; the rest of the queue waits here."""
        n = self.free_lanes.get()
        try:
            yield n
        finally:
            self.free_lanes.put(n)

    def process(self, issue: dict) -> None:
        try:
            self._process(issue)
        except Exception as exc:  # noqa: BLE001 - one broken ticket must not stop the line
            self.log.emit("error", issue=issue["id"], message=f"{type(exc).__name__}: {exc}"[:400])
            self.hand_back(issue["id"], f"the factory hit an error: {type(exc).__name__}")

    def _process(self, issue: dict) -> None:
        iid, feedback, fresh = issue["id"], None, True
        attempt = rejections = conflicts = 0
        last_findings = ""  # kept across a conflict, so starting over doesn't mean forgetting
        # A rejection is the worker's mistake and uses up one of its attempts. A merge conflict
        # isn't: someone else merged first, so the worker simply starts again on the latest code.
        while rejections < MAX_ATTEMPTS and conflicts <= MAX_CONFLICTS:
            attempt += 1
            with self.lane() as w:
                where = {"worker": w, "issue": iid}
                path = self.ws.fresh_tree(iid) if fresh else self.ws.tree(iid)
                self.log.emit("pick", attempt=attempt, feedback=feedback, **where)
                try:
                    agent = build_agent(self.model, path, self.log, **where)
                    summary = run_agent(agent, self.task(issue, feedback, fresh), self.log,
                                        run_name=f"{iid} attempt {attempt}", **where)
                except Exception as exc:  # noqa: BLE001 - one broken attempt must not stop the line
                    self.log.emit("error", message=f"{type(exc).__name__}: {exc}"[:400], **where)
                    self.hand_back(iid, f"the worker crashed: {type(exc).__name__}")
                    return
                files = self.ws.commit(iid, f"{iid}: {issue['title']}")
                self.log.emit("submit", summary=summary[:600], files=files, attempt=attempt, **where)

            verdict = self.check(issue, attempt)
            if verdict["kind"] == "pass":
                if verdict["risky"] and not self.approve(issue):
                    self.hand_back(iid, "a person rejected the change")
                    return
                verdict = self.land(issue, attempt, verdict["sha"])
                if verdict is None:
                    return
            if verdict["kind"] == "conflict":
                conflicts += 1
                fresh = True
                feedback = CONFLICT_NOTE + (f"\n\nBefore that, the QA gate had found:\n{last_findings}"
                                            if last_findings else "")
            else:
                rejections += 1
                feedback, fresh = verdict["feedback"], False
                last_findings = verdict["feedback"]
        self.hand_back(iid, f"still failing after {rejections} rejections" if rejections >= MAX_ATTEMPTS
                       else "it kept conflicting with other changes")

    def task(self, issue: dict, feedback: str | None, fresh: bool) -> str:
        parts = [f"Your ticket:\n\n{ticket_text(issue)}"]
        with self.lock:
            lessons = list(self.lessons)
        if lessons:
            parts.append("Lessons the QA gate taught other workers on this codebase:\n"
                         + "\n".join(f"- {line}" for line in lessons))
        if feedback and fresh:
            # After a merge conflict the worktree starts over from the latest main: the old edits are gone.
            parts.append(f"{feedback}\n\nReapply your fix to the latest code.")
        elif feedback:
            parts.append(f"Your previous attempt came back from the QA gate:\n{feedback}\n\n"
                         "Your earlier edits are still in the code. Fix what the gate found.")
        return "\n\n".join(parts)

    # ---- the gate --------------------------------------------------------------------------
    def check(self, issue: dict, attempt: int) -> dict:
        with self.gate_lock:
            return self._check(issue, attempt)

    def _check(self, issue: dict, attempt: int) -> dict:
        iid = issue["id"]
        tree = self.ws.tree(iid)
        self.log.emit("gate_start", issue=iid, attempt=attempt)

        def result(name, ok, detail=""):
            self.log.emit("gate_check", issue=iid, check=name, ok=ok, detail=detail)
            return ok

        files = self.ws.files_vs_main(iid)
        outside = [f for f in files if not f.startswith(APP_DIR)]
        if not files:
            result("changes app code only", False, "no files changed")
            return self.reject(issue, "You didn't change any file. The ticket is not fixed yet.")
        if outside:
            result("changes app code only", False, ", ".join(outside))
            return self.reject(issue, f"Your change edits files outside {APP_DIR} ({', '.join(outside)}). "
                                      "Tests and test settings stay as they are: fix the app code instead.")
        result("changes app code only", True, ", ".join(files))

        if not self.ws.catch_up(iid):
            result("up to date with main", False, "merge conflict with a change merged earlier")
            self.log.emit("sent_back", issue=iid, reason="conflict", feedback=[CONFLICT_NOTE])
            return {"kind": "conflict"}
        result("up to date with main", True)

        ok, out = visible_tests(tree)
        if not result("existing tests pass", ok, out.splitlines()[-1] if out else ""):
            return self.reject(issue, "The existing tests fail with your change:\n" + last_lines(out, 20))

        with self.lock:
            merged = list(self.merged)
        ok, problems = hidden_checks(tree, [iid] + merged)
        if not result("hidden checks pass", ok, "; ".join(problems)):
            return self.reject(issue, "\n".join(f"- {p}" for p in problems), problems)

        risky = sorted(f for f in files if f in RISKY_PATHS)
        self.log.emit("gate_pass", issue=iid, risky=risky)
        return {"kind": "pass", "risky": risky, "sha": self.ws.main_sha()}

    def reject(self, issue: dict, feedback: str, problems: list[str] | None = None) -> dict:
        """Every rejection, whatever check failed, goes back to the worker and becomes one lesson."""
        with self.lock:
            self.caught += 1
        problems = problems or [feedback]
        self.learn(issue, problems)
        self.log.emit("sent_back", issue=issue["id"], reason="failed", feedback=problems)
        return {"kind": "fail", "feedback": feedback}

    def land(self, issue: dict, attempt: int, checked_sha: str) -> dict | None:
        """Merge into main. If main moved while a person was reviewing, check again first.
        Returns None once merged, or the failed verdict."""
        with self.gate_lock:
            if self.ws.main_sha() != checked_sha:
                verdict = self._check(issue, attempt)
                if verdict["kind"] != "pass":
                    return verdict
            files = self.ws.files_vs_main(issue["id"])
            sha = self.ws.land(issue["id"])
            with self.lock:
                self.merged.append(issue["id"])
            self.log.emit("merged", issue=issue["id"], sha=sha, files=files)
            return None

    # ---- people and memory -----------------------------------------------------------------
    def approve(self, issue: dict) -> bool:
        iid = issue["id"]
        diff = self.ws.diff_vs_main(iid)
        # Each request gets its own token, so a late click meant for an earlier request (or an
        # earlier run) can't approve this one.
        token = uuid.uuid4().hex
        if self.approver is not None:
            self.log.emit("approval_needed", issue=iid, title=issue["title"], diff=diff[:5000], token=token)
            ok = bool(self.approver(issue, diff))
        else:
            slot = {"event": threading.Event(), "ok": False, "token": token}
            with self.lock:                       # ready before the browser can see the request
                self.decisions[iid] = slot
            self.log.emit("approval_needed", issue=iid, title=issue["title"], diff=diff[:5000], token=token)
            slot["event"].wait()
            ok = slot["ok"]
        self.log.emit("approval", issue=iid, approved=ok, by=self.approved_by)
        return ok

    def decide(self, issue_id: str, ok: bool, token: str) -> bool:
        """A person's decision from the browser. Accepted only for the request that's waiting now."""
        with self.lock:
            slot = self.decisions.get(issue_id)
            if slot is None or slot["token"] != token:
                return False
            del self.decisions[issue_id]
        slot["ok"] = ok
        slot["event"].set()
        return True

    def hand_back(self, iid: str, reason: str) -> None:
        with self.lock:
            self.handed_back.append(iid)
        self.log.emit("handed_back", issue=iid, reason=reason)

    def learn(self, issue: dict, problems: list[str]) -> None:
        """Turn a rejection into one general lesson, so other workers don't repeat it."""
        lesson = "; ".join(problems)[:200]
        try:
            reply = self.model.invoke(
                "A QA gate rejected a change to a small Python bookshop codebase.\n"
                f"Ticket: {issue['title']}\nWhat QA found:\n" + "\n".join(problems) +
                "\n\nWrite ONE short lesson (max 20 words) that would help other developers on this "
                "codebase avoid the same kind of mistake. Make it general, not about this ticket. "
                "Reply with the lesson only.",
                config={"callbacks": [ModelUsage(self.log, issue=issue["id"], role="lessons")],
                        "run_name": "write lesson"})
            text = str(reply.content).strip().strip('"').splitlines()[0]
            lesson = text or lesson
        except Exception:  # noqa: BLE001 - fall back to the raw symptom
            pass
        with self.lock:
            self.lessons.append(lesson)
            (self.run_dir / "lessons.md").write_text("".join(f"- {line}\n" for line in self.lessons),
                                                    encoding="utf-8")
        self.log.emit("lesson", issue=issue["id"], text=lesson)


def run_plain(issue_ids: list[str], log: EventLog, run_dir: Path) -> dict:
    """The baseline: one plain Deep Agent, the whole backlog, no gate. Whatever it writes ships."""
    issues = unique_issues(issue_ids)
    ws = Workspace(run_dir)
    log.emit("run_start", mode="plain", model=MODEL, workers=1,
             issues=[{**i, "risky": i["area"] == "payments"} for i in issues])
    for issue in issues:
        log.emit("queued", issue=issue["id"])
    where = {"worker": 1, "issue": "BACKLOG"}
    log.emit("pick", attempt=1, feedback=None, **where)
    backlog = "\n\n".join(ticket_text(i) for i in issues)
    try:
        agent = build_agent(make_model(), ws.repo, log, plain=True, **where)
        summary = run_agent(agent, f"Here is the backlog:\n\n{backlog}", log, run_name="plain agent", **where)
    except Exception as exc:  # noqa: BLE001
        log.emit("error", message=f"{type(exc).__name__}: {exc}"[:400], **where)
        summary = "crashed"
    files = ws.commit_main("Plain agent: the whole backlog")
    log.emit("submit", summary=summary[:600], files=files, attempt=1, **where)
    merged = [i["id"] for i in issues] if files else []
    for iid in merged:
        log.emit("merged", issue=iid, sha=ws.main_sha()[:7], files=None, ungated=True)
    return finish(log, ws.repo, run_dir, "plain", issues, merged, [], 0)


def finish(log: EventLog, repo: Path, run_dir: Path, mode: str, issues: list[dict], merged: list[str],
           handed_back: list[str], caught: int) -> dict:
    """Score the final main branch with every hidden test, the same way for both modes."""
    log.emit("scoring")
    fixed = score(repo, [i["id"] for i in issues])
    suite_ok, _ = visible_tests(repo)
    summary = {
        "mode": mode, "model": MODEL, "issues": [i["id"] for i in issues],
        "merged": merged, "handed_back": handed_back, "caught_by_gate": caught,
        "fixed": sum(v["ok"] for v in fixed.values()), "total": len(issues),
        "broken_but_merged": [i for i in merged if not fixed[i]["ok"]],
        "existing_tests_pass": suite_ok, "per_issue": fixed,
        "tokens": log.tokens, "cost_usd": log.cost(), "seconds": log.elapsed(),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    log.emit("run_end", **{k: v for k, v in summary.items() if k != "per_issue"}, per_issue=fixed)
    return summary
