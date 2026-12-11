"""Offline tests: the gate, the git plumbing and approvals, with no model and no API key.
`tests/solution/` holds a known-good fix for every ticket."""
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from backlog import ISSUES
from factory.events import EventLog
from factory.gate import hidden_checks, score, symptom
from factory.line import Factory
from factory.workspace import Workspace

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


def types(log: EventLog) -> list[str]:
    import json
    return [json.loads(line)["type"] for line in log.path.read_text(encoding="utf-8").splitlines()]


def test_every_ticket_has_a_hidden_test_that_fails_before_the_fix(tmp_path):
    ws = Workspace(tmp_path)
    for issue in ISSUES:
        ok, problems = hidden_checks(ws.repo, [issue["id"]], tmp_path / "scratch")
        assert not ok and problems, issue["id"]


def test_reference_solution_passes_every_hidden_test(tmp_path):
    ws = Workspace(tmp_path)
    apply_fix(ws.repo, "catalog.py", "cart.py", "pricing.py", "inventory.py")
    ok, problems = hidden_checks(ws.repo, [i["id"] for i in ISSUES], tmp_path / "scratch")
    assert ok, problems


def test_final_score_splits_results_per_ticket(tmp_path):
    ws = Workspace(tmp_path)
    ids = [i["id"] for i in ISSUES]
    assert not any(r["ok"] for r in score(ws.repo, ids, tmp_path / "s1").values())
    apply_fix(ws.repo, "catalog.py", "cart.py")          # fixes tickets 1, 2, 5 and 6 only
    result = score(ws.repo, ids, tmp_path / "s2")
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
    assert verdict["kind"] == "fail" and "edits tests" in verdict["feedback"]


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
    t = threading.Thread(target=lambda: result.setdefault("ok", factory.approve(factory.issues[0])))
    t.start()
    for _ in range(100):
        if factory.decide("ISSUE-3", True):
            break
        threading.Event().wait(0.02)
    t.join(5)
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
