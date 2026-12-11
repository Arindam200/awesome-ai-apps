"""The gate decides what merges. It is plain code, not a model, so a worker can't talk its way past it.

Checks, in order:
  1. tests untouched   - the change edits app code only
  2. up to date        - the latest main merges into the branch without a conflict
  3. existing tests    - the codebase's own test suite still passes
  4. hidden checks     - this ticket's hidden tests, plus those of every ticket already merged
A failed hidden check goes back to the worker as a short symptom ("searching 'DUNE' did not find
Dune"), never as the test itself."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from backlog import hidden_test_file
from config import HIDDEN_TESTS


def run_pytest(cwd: Path, targets: list[str], extra: list[str] | None = None) -> tuple[bool, str]:
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", *(extra or [])]
    env = {**os.environ, "PYTHONPATH": str(cwd), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run(args + targets, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              env=env, timeout=120)
    except subprocess.TimeoutExpired:
        return False, "the tests took longer than 2 minutes (an endless loop?)"
    return proc.returncode == 0, (proc.stdout + proc.stderr).strip()


def visible_tests(cwd: Path) -> tuple[bool, str]:
    return run_pytest(cwd, ["tests"])


def run_hidden(cwd: Path, issue_ids: list[str], scratch: Path) -> dict[str, list[str]]:
    """Run the hidden tests of these tickets against the code in `cwd`.

    The tests are copied to a scratch folder next to (not into) the code, with an empty
    pytest.ini so pytest treats that folder as the project root. Results are read from pytest's
    JUnit XML report, which always has the full file name and failure message.
    Returns {ticket: [symptom, ...]}; an empty list means the ticket's checks all pass."""
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    (scratch / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    files = {}
    for issue_id in issue_ids:
        name = hidden_test_file(issue_id)
        shutil.copy(HIDDEN_TESTS / name, scratch / name)
        files[issue_id] = name
    report = scratch / "report.xml"
    ok, out = run_pytest(cwd, [str(scratch / f) for f in files.values()],
                         ["-c", str(scratch / "pytest.ini"), "--rootdir", str(scratch), "--assert=plain",
                          f"--junitxml={report}"])
    found: dict[str, list[str]] = {iid: [] for iid in files}
    if not report.exists():
        return {iid: [last_lines(out, 3) or "the hidden checks could not run"] for iid in files}
    for case in ET.parse(report).getroot().iter("testcase"):
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is None:
            continue
        module = (case.get("classname") or "").split(".")[-1] + ".py"
        iid = next((i for i, f in files.items() if f == module), None)
        if iid is None:  # a collection error names the file differently: match on the text
            iid = next((i for i, f in files.items() if f in (case.get("name", "") + (problem.text or ""))),
                       issue_ids[0])
        found[iid].append(symptom(problem.get("message") or problem.text or "failed", case.get("name", "")))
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


def hidden_checks(cwd: Path, issue_ids: list[str], scratch: Path) -> tuple[bool, list[str]]:
    found = run_hidden(cwd, issue_ids, scratch)
    problems = [p for iid in issue_ids for p in found[iid]]
    return not problems, problems


def score(cwd: Path, issue_ids: list[str], scratch: Path) -> dict[str, dict]:
    """Every ticket's hidden tests in one run, split back per ticket."""
    found = run_hidden(cwd, issue_ids, scratch)
    return {iid: {"ok": not found[iid], "problems": found[iid]} for iid in issue_ids}


def last_lines(text: str, n: int = 25) -> str:
    return "\n".join(text.splitlines()[-n:])
