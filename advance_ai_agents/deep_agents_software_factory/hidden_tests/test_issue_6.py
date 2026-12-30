"""ISSUE-6: catalog.by_author(name): part of the name is enough, case doesn't matter, sorted by title."""
from shop import catalog

TOLKIEN = ["The Hobbit", "The Lord of the Rings", "The Silmarillion"]


def check(name, expected):
    try:
        got = [b["title"] for b in catalog.by_author(name)]
    except Exception as exc:  # noqa: BLE001
        got = f"{type(exc).__name__}: {exc}"
    assert got == expected, f"by_author({name!r}) returned {got!r}, expected {expected!r}"


def test_by_author_sorted():
    check("Tolkien", TOLKIEN)


def test_by_author_ignores_case():
    check("tolkien", TOLKIEN)


def test_unknown_author():
    check("Agatha Christie", [])
