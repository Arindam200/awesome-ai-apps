"""Git plumbing. Every run gets a fresh copy of the demo app as its own repo, and every ticket
gets its own git worktree: a separate folder on its own branch, so workers never touch each
other's files."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

from config import DEMO_APP


class GitError(RuntimeError):
    pass


# Worktrees share one .git folder. Two git commands at once (say, two workers getting a new
# worktree) can corrupt its bookkeeping, so the whole factory runs git one command at a time.
GIT_LOCK = threading.Lock()


# If these are set in your shell (a git hook or an IDE can set them), git ignores `cwd` and works
# on that other repository instead. The factory always means the folder it passes as `cwd`.
GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                     "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
                     "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM")


def git_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARS}


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    with GIT_LOCK:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              env=git_env())
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed:\n{proc.stdout}{proc.stderr}")
    return proc


class Workspace:
    def __init__(self, run_dir: Path):
        if shutil.which("git") is None:
            raise SystemExit("git is required: install it from https://git-scm.com and try again.")
        self.repo = run_dir / "repo"
        self.trees = run_dir / "worktrees"
        shutil.copytree(DEMO_APP, self.repo, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "software-factory")
        git(self.repo, "config", "user.email", "factory@example.com")
        git(self.repo, "config", "core.autocrlf", "false")
        (self.repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "Bookshop before the factory")

    def branch(self, issue_id: str) -> str:
        return issue_id.lower()

    def fresh_tree(self, issue_id: str) -> Path:
        """A new worktree for the ticket, starting from the latest main."""
        path = self.trees / issue_id.lower()
        if path.exists():
            git(self.repo, "worktree", "remove", "--force", str(path), check=False)
            shutil.rmtree(path, ignore_errors=True)
            git(self.repo, "worktree", "prune")
        git(self.repo, "worktree", "add", "-q", "-B", self.branch(issue_id), str(path), "main")
        return path

    def tree(self, issue_id: str) -> Path:
        return self.trees / issue_id.lower()

    def commit(self, issue_id: str, message: str) -> list[str]:
        """Commit whatever the worker changed. Returns the changed files (empty if nothing changed)."""
        path = self.tree(issue_id)
        git(path, "add", "-A")
        files = changed_files(path, "HEAD", cached=True)
        if files:
            git(path, "commit", "-q", "-m", message)
        return files

    def files_vs_main(self, issue_id: str) -> list[str]:
        return [f for f in git(self.tree(issue_id), "diff", "--name-only", "main...HEAD").stdout.splitlines() if f]

    def diff_vs_main(self, issue_id: str) -> str:
        return git(self.tree(issue_id), "diff", "main...HEAD").stdout

    def catch_up(self, issue_id: str) -> bool:
        """Bring the latest main into the ticket's branch. False on a merge conflict."""
        path = self.tree(issue_id)
        if git(path, "merge", "-q", "--no-edit", "main", check=False).returncode == 0:
            return True
        git(path, "merge", "--abort", check=False)
        return False

    def main_sha(self) -> str:
        return git(self.repo, "rev-parse", "HEAD").stdout.strip()

    def land(self, issue_id: str) -> str:
        """Merge a checked ticket into main. It already contains main, so this is a fast-forward."""
        git(self.repo, "merge", "-q", "--ff-only", self.branch(issue_id))
        return self.main_sha()[:7]

    def commit_main(self, message: str) -> list[str]:
        """Plain mode: the agent edited main directly. Commit everything it changed."""
        git(self.repo, "add", "-A")
        files = changed_files(self.repo, "HEAD", cached=True)
        if files:
            git(self.repo, "commit", "-q", "-m", message)
        return files


def changed_files(path: Path, ref: str, cached: bool = False) -> list[str]:
    args = ["diff", "--name-only"] + (["--cached"] if cached else []) + [ref]
    return [f for f in git(path, *args).stdout.splitlines() if f]
