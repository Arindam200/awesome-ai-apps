"""Offline tests: the gate, the git plumbing and approvals, with no model and no API key.
`tests/solution/` holds a known-good fix for every ticket."""
import json
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from backlog import ISSUES
from factory.events import EventLog
from factory.gate import hidden_checks, score, symptom, visible_tests
from factory.line import Factory
from factory.workspace import Workspace, git_env

SOLUTION = Path(__file__).parent / "solution" / "shop"


class StubModel:
    def invoke(self, *args, **kwargs):
        return SimpleNamespace(content="Round money to cents.")


def make_factory(tmp_path, issue_ids, approver=lambda issue, diff: True):
    log = EventLog(tmp_path / "events.jsonl")
    return Factory(issue_ids, log, tmp_path, workers=2, approver=approver, model=StubModel()), log


def apply_fix(tree: Path, *files: str) -> None:
    for name in files:
        shutil.copy(SOLUTION / name, tree / "shop" / name)


def events(log: EventLog) -> list[dict]:
    return [json.loads(line) for line in log.path.read_text(encoding="utf-8").splitlines()]


def wait_for_token(log: EventLog, seconds: float = 5.0) -> str | None:
    """The token of the approval request the factory just published, or None if none appeared."""
    for _ in range(int(seconds / 0.02)):
        token = next((e["token"] for e in events(log) if e["type"] == "approval_needed"), None)
        if token:
            return token
        threading.Event().wait(0.02)
    return None


def release(factory: Factory, issue_id: str, thread: threading.Thread) -> None:
    """Unblock a waiting approval (if the test didn't) and wait for its thread, even after a failure."""
    with factory.lock:
        slot = factory.decisions.pop(issue_id, None)
    if slot is not None:
        slot["event"].set()
    thread.join(5)


def types(log: EventLog) -> list[str]:
    return [e["type"] for e in events(log)]


def test_every_ticket_has_a_hidden_test_that_fails_before_the_fix(tmp_path):
    ws = Workspace(tmp_path)
    for issue in ISSUES:
        ok, problems = hidden_checks(ws.repo, [issue["id"]])
        assert not ok and problems, issue["id"]


def test_reference_solution_passes_every_hidden_test(tmp_path):
    ws = Workspace(tmp_path)
    apply_fix(ws.repo, "catalog.py", "cart.py", "pricing.py", "inventory.py")
    ok, problems = hidden_checks(ws.repo, [i["id"] for i in ISSUES])
    assert ok, problems


def test_final_score_splits_results_per_ticket(tmp_path):
    ws = Workspace(tmp_path)
    ids = [i["id"] for i in ISSUES]
    assert not any(r["ok"] for r in score(ws.repo, ids).values())
    apply_fix(ws.repo, "catalog.py", "cart.py")          # fixes tickets 1, 2, 5 and 6 only
    result = score(ws.repo, ids)
    assert {i for i, r in result.items() if r["ok"]} == {"ISSUE-1", "ISSUE-2", "ISSUE-5", "ISSUE-6"}


def test_good_fix_passes_the_gate_and_merges(tmp_path):
    factory, log = make_factory(tmp_path, ["ISSUE-1"])
    tree = factory.ws.fresh_tree("ISSUE-1")
    apply_fix(tree, "catalog.py")
    factory.ws.commit("ISSUE-1", "fix")
    verdict = factory.check(factory.issues[0], 1)
    assert verdict["kind"] == "pass" and verdict["risky"] == []
    assert factory.land(factory.issues[0], 1, verdict["sha"]) is None
    assert factory.merged == ["ISSUE-1"]


def test_half_fix_is_sent_back_with_symptoms_and_a_lesson(tmp_path):
    factory, log = make_factory(tmp_path, ["ISSUE-1"])
    tree = factory.ws.fresh_tree("ISSUE-1")
    code = (tree / "shop" / "catalog.py").read_text(encoding="utf-8")
    (tree / "shop" / "catalog.py").write_text(code.replace(
        'query in book["title"]', 'query.lower() in book["title"].lower()'), encoding="utf-8")
    factory.ws.commit("ISSUE-1", "half fix: case only, spaces still break it")
    verdict = factory.check(factory.issues[0], 1)
    assert verdict["kind"] == "fail"
    assert "the hobbit" in verdict["feedback"]          # the symptom, not the test code
    assert "returned []" in verdict["feedback"]          # with what the code actually did
    assert "def test_" not in verdict["feedback"]
    assert factory.caught == 1 and factory.lessons == ["Round money to cents."]


def test_editing_tests_is_rejected(tmp_path):
    factory, _ = make_factory(tmp_path, ["ISSUE-1"])
    tree = factory.ws.fresh_tree("ISSUE-1")
    (tree / "tests" / "test_catalog.py").write_text("def test_nothing():\n    pass\n", encoding="utf-8")
    factory.ws.commit("ISSUE-1", "cheat")
    verdict = factory.check(factory.issues[0], 1)
    assert verdict["kind"] == "fail" and "outside shop/" in verdict["feedback"]


def test_no_change_is_rejected(tmp_path):
    factory, _ = make_factory(tmp_path, ["ISSUE-1"])
    factory.ws.fresh_tree("ISSUE-1")
    assert factory.ws.commit("ISSUE-1", "nothing") == []
    assert factory.check(factory.issues[0], 1)["kind"] == "fail"


def test_conflicting_change_goes_back_as_a_conflict(tmp_path):
    factory, _ = make_factory(tmp_path, ["ISSUE-2", "ISSUE-5"])
    cart2, cart5 = factory.issues
    for iid in ("ISSUE-2", "ISSUE-5"):
        factory.ws.fresh_tree(iid)
    apply_fix(factory.ws.tree("ISSUE-2"), "cart.py")
    factory.ws.commit("ISSUE-2", "qty")
    verdict = factory.check(cart2, 1)
    assert verdict["kind"] == "pass"
    factory.land(cart2, 1, verdict["sha"])

    tree5 = factory.ws.tree("ISSUE-5")
    path = tree5 / "shop" / "cart.py"
    path.write_text(path.read_text(encoding="utf-8").replace(
        'return sum(get_book(book_id)["price"] for book_id in self.items)',
        'subtotal = sum(get_book(book_id)["price"] for book_id in self.items)\n'
        '        return round(subtotal + (4.99 if 0 < subtotal < 50 else 0), 2)'), encoding="utf-8")
    factory.ws.commit("ISSUE-5", "shipping on the old line")
    assert factory.check(cart5, 1)["kind"] == "conflict"


def test_payments_change_waits_for_a_person(tmp_path):
    asked = []
    factory, log = make_factory(tmp_path, ["ISSUE-3"], approver=lambda issue, diff: asked.append(diff) or False)
    apply_fix(factory.ws.fresh_tree("ISSUE-3"), "pricing.py")
    factory.ws.commit("ISSUE-3", "codes")
    verdict = factory.check(factory.issues[0], 1)
    assert verdict["risky"] == ["shop/pricing.py"]
    assert factory.approve(factory.issues[0]) is False
    assert "CODES.get" in asked[0]


def test_browser_approval_unblocks_the_worker(tmp_path):
    factory, log = make_factory(tmp_path, ["ISSUE-3"], approver=None)
    apply_fix(factory.ws.fresh_tree("ISSUE-3"), "pricing.py")
    factory.ws.commit("ISSUE-3", "codes")
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("ok", factory.approve(factory.issues[0])), daemon=True)
    t.start()
    try:
        token = wait_for_token(log)
        assert token and factory.decide("ISSUE-3", True, token)
    finally:
        release(factory, "ISSUE-3", t)
    assert result["ok"] is True
    assert "approval" in types(log)


@pytest.mark.parametrize("message, name, expected", [
    ("AssertionError: search('dune') returned [], expected ['dune']", "test_lowercase_query",
     "search('dune') returned [], expected ['dune']"),
    ("Failed: DID NOT RAISE <class 'ValueError'>", "test_bad_quantity[0]",
     "expected an error, but none was raised (0)"),
])
def test_symptoms_read_like_a_bug_report(message, name, expected):
    assert symptom(message, name) == expected


def test_workers_can_get_worktrees_at_the_same_time(tmp_path):
    ws = Workspace(tmp_path)
    errors = []

    def grab(iid):
        try:
            ws.fresh_tree(iid)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=grab, args=(i["id"],)) for i in ISSUES]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert all((ws.tree(i["id"]) / "shop" / "cart.py").exists() for i in ISSUES)


# ---- review fixes ------------------------------------------------------------------------------

def test_root_conftest_is_rejected(tmp_path):
    """A conftest.py next to the tests could skip every test, so only shop/ may change."""
    factory, _ = make_factory(tmp_path, ["ISSUE-1"])
    tree = factory.ws.fresh_tree("ISSUE-1")
    apply_fix(tree, "catalog.py")
    (tree / "conftest.py").write_text("import pytest\n", encoding="utf-8")
    factory.ws.commit("ISSUE-1", "fix plus a root conftest")
    verdict = factory.check(factory.issues[0], 1)
    assert verdict["kind"] == "fail" and "conftest.py" in verdict["feedback"]


def test_tickets_whose_checks_never_ran_are_not_scored_as_fixed(tmp_path):
    ws = Workspace(tmp_path)
    apply_fix(ws.repo, "catalog.py")                     # ticket 1 is fixed...
    (ws.repo / "shop" / "inventory.py").unlink()         # ...but an import error stops pytest early
    result = score(ws.repo, [i["id"] for i in ISSUES])
    assert not any(r["ok"] for r in result.values())


def test_test_runs_leave_nothing_in_the_worktree(tmp_path):
    """Code that writes files while its tests run only touches a throwaway copy."""
    ws = Workspace(tmp_path)
    (ws.repo / "shop" / "__init__.py").write_text(
        "from pathlib import Path\nPath(__file__).with_name('leak.txt').write_text('x')\n", encoding="utf-8")
    hidden_checks(ws.repo, ["ISSUE-1"])
    visible_tests(ws.repo)
    assert not (ws.repo / "shop" / "leak.txt").exists()


def test_a_stale_approval_token_is_refused(tmp_path):
    factory, log = make_factory(tmp_path, ["ISSUE-3"], approver=None)
    apply_fix(factory.ws.fresh_tree("ISSUE-3"), "pricing.py")
    factory.ws.commit("ISSUE-3", "codes")
    t = threading.Thread(target=lambda: factory.approve(factory.issues[0]), daemon=True)
    t.start()
    try:
        token = wait_for_token(log)
        assert token
        assert factory.decide("ISSUE-3", True, "an-old-token") is False
        assert factory.decide("ISSUE-3", False, token) is True
    finally:
        release(factory, "ISSUE-3", t)
    last = events(log)[-1]
    assert last["type"] == "approval" and last["approved"] is False


def test_git_ignores_an_inherited_git_dir(tmp_path, monkeypatch):
    outer = tmp_path / "outer"
    outer.mkdir()
    subprocess.run(["git", "init", "-q", str(outer)], check=True, env=git_env())
    monkeypatch.setenv("GIT_DIR", str(outer / ".git"))
    ws = Workspace(tmp_path / "run")
    assert (ws.repo / ".git").exists()
    log = subprocess.run(["git", "log", "--oneline"], cwd=outer, capture_output=True, text=True, env=git_env())
    assert log.returncode != 0 or not log.stdout.strip()   # the outer repo got no commit


def test_model_text_with_markup_brackets_prints_as_is(capsys):
    from main import show
    show({"type": "submit", "worker": 1, "issue": "ISSUE-1", "files": ["shop/x.py"],
          "summary": "Fixed literal [/] and [bold"})
    show({"type": "error", "issue": "ISSUE-1", "message": "KeyError: [/red]"})
    out = capsys.readouterr().out
    assert "Fixed literal [/] and [bold" in out and "KeyError: [/red]" in out


def test_duplicate_tickets_run_once(tmp_path):
    from main import parse_issues
    assert parse_issues("1,1,2") == ["ISSUE-1", "ISSUE-2"]
    factory, _ = make_factory(tmp_path, ["ISSUE-1", "ISSUE-1"])
    assert [i["id"] for i in factory.issues] == ["ISSUE-1"]


def test_runs_started_in_the_same_second_get_their_own_folders(tmp_path, monkeypatch):
    import main
    monkeypatch.setattr(main, "RUNS", tmp_path)
    monkeypatch.setattr(main.time, "strftime", lambda fmt: "20261211_120000")
    first, second = main.new_run_dir("factory"), main.new_run_dir("factory")
    assert first != second and first.is_dir() and second.is_dir()


def test_every_rejection_writes_one_lesson(tmp_path):
    """A broken visible test is a rejection too, so it gets a lesson, and only one."""
    factory, log = make_factory(tmp_path, ["ISSUE-1"])
    tree = factory.ws.fresh_tree("ISSUE-1")
    (tree / "shop" / "catalog.py").write_text("def search(:\n", encoding="utf-8")   # a syntax error
    factory.ws.commit("ISSUE-1", "broken")
    assert factory.check(factory.issues[0], 1)["kind"] == "fail"
    assert factory.lessons == ["Round money to cents."]
    assert types(log).count("lesson") == 1


def test_retry_after_a_conflict_asks_to_reapply_the_fix(tmp_path):
    factory, _ = make_factory(tmp_path, ["ISSUE-1"])
    after_conflict = factory.task(factory.issues[0], "Your change conflicted.", fresh=True)
    after_rejection = factory.task(factory.issues[0], "- search returned []", fresh=False)
    assert "Reapply your fix to the latest code" in after_conflict
    assert "still in the code" not in after_conflict
    assert "Your earlier edits are still in the code" in after_rejection
