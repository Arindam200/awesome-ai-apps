"""The gate decides what merges. It is plain code, not a model, so a worker can't talk its way past it.

Checks, in order:
  1. app code only     - the change edits files under shop/ and nothing else
  2. up to date        - the latest main merges into the branch without a conflict
  3. existing tests    - the codebase's own test suite still passes
  4. hidden checks     - this ticket's hidden tests, plus those of every ticket already merged
A failed hidden check goes back to the worker as a short symptom ("searching 'DUNE' did not find
Dune"), never as the test itself.

Every test run happens on a throwaway copy of the code in a temporary folder, which is deleted
afterwards. Whatever the code writes while its tests run never reaches the worker's worktree, and
the copied hidden tests are gone once the check is over. This is a guard, not a sandbox: the code
still runs as your user, so only point the factory at code you'd run yourself."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from backlog import hidden_test_file
from config import HIDDEN_TESTS

# Only these parts of a worktree are copied into a test run.
SNAPSHOT_IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache")


def run_pytest(cwd: Path, targets: list[str], extra: list[str] | None = None) -> tuple[bool, str]:
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", *(extra or [])]
    env = {**os.environ, "PYTHONPATH": str(cwd), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run(args + targets, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              env=env, timeout=120)
    except subprocess.TimeoutExpired:
        return False, "the tests took longer than 2 minutes (an endless loop?)"
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip()


@contextmanager
def snapshot(cwd: Path):
    """A throwaway copy of the code under test, in a fresh temporary folder."""
    tmp = Path(tempfile.mkdtemp(prefix="factory-run-"))
    try:
        code = tmp / "code"
        shutil.copytree(cwd, code, ignore=SNAPSHOT_IGNORE)
        yield tmp, code
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def visible_tests(cwd: Path) -> tuple[bool, str]:
    with snapshot(cwd) as (_, code):
        return run_pytest(code, ["tests"])


def run_hidden(cwd: Path, issue_ids: list[str]) -> dict[str, list[str]]:
    """Run the hidden tests of these tickets against the code in `cwd`.

    The code and the hidden tests are copied into separate folders inside one temporary folder,
    with an empty pytest.ini so pytest treats the tests' folder as the project root. Results are
    read from pytest's JUnit XML report, which always has the full file name and failure message.
    Returns {ticket: [symptom, ...]}; an empty list means the ticket's checks all ran and passed."""
    with snapshot(cwd) as (tmp, code):
        checks = tmp / "checks"
        checks.mkdir()
        (checks / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        files = {}
        for issue_id in issue_ids:
            name = hidden_test_file(issue_id)
            shutil.copy(HIDDEN_TESTS / name, checks / name)
            files[issue_id] = name
        report = tmp / "report.xml"
        ok, out = run_pytest(code, [str(checks / f) for f in files.values()],
                             ["-c", str(checks / "pytest.ini"), "--rootdir", str(checks), "--assert=plain",
                              f"--junitxml={report}"])
        if not report.exists():
            return {iid: [last_lines(out, 3) or "the hidden checks could not run"] for iid in files}
        cases = list(ET.parse(report).getroot().iter("testcase"))

    found: dict[str, list[str]] = {iid: [] for iid in files}
    ran: set[str] = set()
    for case in cases:
        module = (case.get("classname") or "").split(".")[-1] + ".py"
        iid = next((i for i, f in files.items() if f == module), None)
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if iid is None and problem is not None:  # a collection error names the file differently
            iid = next((i for i, f in files.items() if f in (case.get("name", "") + (problem.text or ""))),
                       issue_ids[0])
        if iid is not None:
            ran.add(iid)
        if problem is not None:
            found[iid].append(symptom(problem.get("message") or problem.text or "failed", case.get("name", "")))
    # A ticket whose tests never ran (pytest stopped early, say on another file's import error) hasn't
    # passed anything, so it counts as failed rather than as fixed.
    for iid in files:
        if iid not in ran and not found[iid]:
            found[iid].append("its hidden checks did not run: " + (last_lines(out, 1) or "pytest stopped early"))
    if not ok and not any(found.values()):
        found[issue_ids[0]].append(last_lines(out, 3))
    return {iid: list(dict.fromkeys(p))[:6] for iid, p in found.items()}


def symptom(message: str, test_name: str) -> str:
    """Turn a failure message into something a developer would put in a bug report."""
    message = message.strip().splitlines()[0] if message.strip() else "failed"
    message = message.removeprefix("AssertionError: ")
    if message.startswith("Failed: DID NOT RAISE"):
        what = test_name.split("[")[-1].rstrip("]") if "[" in test_name else test_name
        return f"expected an error, but none was raised ({what})"
    return message


def hidden_checks(cwd: Path, issue_ids: list[str]) -> tuple[bool, list[str]]:
    found = run_hidden(cwd, issue_ids)
    problems = [p for iid in issue_ids for p in found[iid]]
    return not problems, problems


def score(cwd: Path, issue_ids: list[str]) -> dict[str, dict]:
    """Every ticket's hidden tests in one run, split back per ticket."""
    found = run_hidden(cwd, issue_ids)
    return {iid: {"ok": not found[iid], "problems": found[iid]} for iid in issue_ids}


def last_lines(text: str, n: int = 25) -> str:
    return "\n".join(text.splitlines()[-n:])
