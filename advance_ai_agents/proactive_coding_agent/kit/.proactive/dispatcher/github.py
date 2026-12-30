"""Small `gh` / `git` helpers the dispatcher uses itself (not the agent)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from . import stop


def gh(*args: str, cwd: Path) -> str:
    if not shutil.which("gh"):
        raise RuntimeError("GitHub CLI (gh) is not installed")
    try:
        result = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                                timeout=stop.network_timeout(120))
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"gh {' '.join(args[:2])} timed out") from None
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"gh {' '.join(args)} failed")
    return result.stdout


def repo_from_git(cwd: Path) -> str:
    """owner/name from the origin remote, e.g. for local runs."""
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=cwd, capture_output=True, text=True).stdout
    m = re.search(r"github\.com[:/]([^/]+/[^/\s]+?)(?:\.git)?\s*$", url)
    return m.group(1) if m else ""


def default_branch(cwd: Path) -> str:
    out = subprocess.run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=cwd,
                         capture_output=True, text=True).stdout.strip()
    if out:
        return out.removeprefix("origin/")
    try:
        return json.loads(gh("repo", "view", "--json", "defaultBranchRef", cwd=cwd))["defaultBranchRef"]["name"]
    except (RuntimeError, ValueError, KeyError, TypeError):
        return "main"


def ensure_label(label: str, cwd: Path) -> None:
    gh("label", "create", label, "--color", "5319E7", "--force",
       "--description", "Created by the proactive coding agent", cwd=cwd)


def open_items(label: str, cwd: Path, limit: int = 30) -> str:
    """Open issues and PRs with our label, as markdown for the prompt."""
    lines = []
    for kind in ("issue", "pr"):
        fields = "number,title,url" + (",headRefName" if kind == "pr" else "")
        items = json.loads(gh(kind, "list", "--label", label, "--state", "open", "--limit", str(limit),
                              "--json", fields, cwd=cwd) or "[]")
        for item in items:
            branch = f" (branch `{item['headRefName']}`)" if item.get("headRefName") else ""
            lines.append(f"- {'PR' if kind == 'pr' else 'Issue'} #{item['number']}: {item['title']}{branch} {item['url']}")
    return "\n".join(lines) or "None yet."
