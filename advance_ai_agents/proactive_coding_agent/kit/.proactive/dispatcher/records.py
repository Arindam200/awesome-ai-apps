"""Run records: one JSON file per routine run, the same shape the dashboard reads.

Saved to:
- the `proactive-log` branch (runs/<id>.json + routines.json), in GitHub Actions
- .proactive/runs/ when running locally (git-ignored)
- the Actions job summary, as a table
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import stop
from .config import IN_ACTIONS, KIT_DIR

BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


@dataclass
class RunRecord:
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
    model: str = ""
    dry_run: bool = False
    error: str | None = None


def cost_usd(tokens: dict, prices: dict) -> float:
    uncached = max(tokens["input"] - tokens["cached"], 0)
    total = uncached * prices["input"] + tokens["cached"] * prices["cached_input"] + tokens["output"] * prices["output"]
    return round(total / 1_000_000, 4)


def _git(*args: str, cwd: Path, check: bool = True, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check, timeout=timeout)


def _fetch(branch: str, remote_ref: str, repo: Path) -> bool:
    """Fetch the log branch. False if it doesn't exist yet, or the network is slow or down."""
    try:
        return _git("fetch", "--quiet", "origin", f"+refs/heads/{branch}:{remote_ref}", cwd=repo, check=False,
                    timeout=stop.network_timeout(60)).returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


class LogBranch:
    """Reads and writes run records on a branch that never touches the working checkout."""

    def __init__(self, branch: str, repo: Path):
        self.branch, self.repo = branch, repo
        self.remote_ref = f"refs/remotes/origin/{branch}"
        self.available = False
        if branch:
            self.available = _fetch(branch, self.remote_ref, repo)

    def last_run(self, routine: str) -> dict | None:
        """The most recent non-failed record of a routine, or None."""
        if not self.available:
            return None
        listing = _git("ls-tree", "--name-only", f"{self.remote_ref}:runs", cwd=self.repo, check=False).stdout
        for name in sorted((n for n in listing.split() if n.endswith(f"_{routine}.json")), reverse=True):
            shown = _git("show", f"{self.remote_ref}:runs/{name}", cwd=self.repo, check=False)
            try:
                record = json.loads(shown.stdout)
            except json.JSONDecodeError:
                continue
            if record.get("result") != "failed" and not record.get("dry_run"):
                return record
        return None

    def save(self, files: dict[str, str], message: str, attempts: int = 3) -> None:
        """Commit files (path -> content) on top of the branch and push.

        Uses a temporary git index, so the working checkout, the current branch and local refs
        are never touched. Retries if another run pushed first. Raises RuntimeError on any failure,
        so callers only need to catch that.
        """
        last_error = ""
        for attempt in range(attempts):
            if attempt and stop.requested():
                break  # stopping: one quick try only, the runner is about to kill the job
            index = Path(tempfile.mkdtemp(prefix="proactive-log-")) / "index"
            env = {**os.environ, "GIT_INDEX_FILE": str(index),
                   "GIT_AUTHOR_NAME": BOT_NAME, "GIT_AUTHOR_EMAIL": BOT_EMAIL,
                   "GIT_COMMITTER_NAME": BOT_NAME, "GIT_COMMITTER_EMAIL": BOT_EMAIL}

            def git(*args: str, stdin: str | None = None) -> str:
                data = stdin.encode("utf-8") if stdin is not None else None  # bytes: no CRLF on Windows
                out = subprocess.run(["git", *args], cwd=self.repo, env=env, input=data, capture_output=True,
                                     check=True).stdout
                return out.decode("utf-8").strip()

            try:
                exists = _fetch(self.branch, self.remote_ref, self.repo)
                content = dict(files)
                if exists:
                    git("read-tree", self.remote_ref)
                else:
                    git("read-tree", "--empty")
                    content["README.md"] = "Run records written by the proactive coding agent. Don't merge this branch.\n"
                for rel, text in content.items():
                    blob = git("hash-object", "-w", "--stdin", stdin=text)
                    git("update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")
                tree = git("write-tree")
                parent = ["-p", self.remote_ref] if exists else []
                commit = git("commit-tree", tree, *parent, "-m", message)
                pushed = _git("push", "--quiet", "origin", f"{commit}:refs/heads/{self.branch}",
                              cwd=self.repo, check=False, timeout=stop.network_timeout(60))
                if pushed.returncode == 0:
                    self.available = True
                    return
                last_error = pushed.stderr.strip()
            except (subprocess.SubprocessError, OSError) as exc:  # failed command, timeout, git missing
                err = getattr(exc, "stderr", None)
                err = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
                last_error = (err or str(exc)).strip()
            finally:
                shutil.rmtree(index.parent, ignore_errors=True)
        raise RuntimeError(f"Could not save run records to '{self.branch}': {last_error}")


def save_local(record: RunRecord) -> Path:
    folder = KIT_DIR / "runs"
    folder.mkdir(exist_ok=True)
    path = folder / f"{record.id}.json"
    path.write_text(to_json(record), encoding="utf-8")
    return path


def to_json(data) -> str:
    return json.dumps(asdict(data) if isinstance(data, RunRecord) else data, indent=2, ensure_ascii=False) + "\n"


def write_job_summary(records: list[RunRecord]) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path or not records:
        return
    icon = {"acted": "✅ acted", "quiet": "💤 quiet", "failed": "❌ failed"}
    lines = ["## Proactive agent", "", "| Routine | Result | Summary | Tokens in / out | Cost |", "|---|---|---|---|---|"]
    for r in records:
        summary = (r.error or r.summary or "").replace("|", "\\|").replace("\n", " ")[:200]
        links = " ".join(f"[{o['kind']}]({o['url']})" for o in r.outputs)
        dry = " (dry run)" if r.dry_run else ""
        lines.append(f"| {r.routine}{dry} | {icon.get(r.result, r.result)} | {summary} {links} | "
                     f"{r.tokens['input']:,} / {r.tokens['output']:,} | ${r.cost_usd:.4f} |")
    for r in records:  # the full report, collapsed, so a dry run's plan is readable on the run page
        if r.details:
            title = f"{r.routine}{' (dry run)' if r.dry_run else ''}: details"
            lines += ["", f"<details><summary>{title}</summary>", "", r.details, "", "</details>"]
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def should_push_log() -> bool:
    return IN_ACTIONS or os.getenv("PROACTIVE_PUSH_LOG") == "1"
