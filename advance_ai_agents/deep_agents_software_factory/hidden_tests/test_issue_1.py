"""ISSUE-1: search ignores case and stray spaces, and a blank search finds nothing."""
from shop.catalog import search


def check(query, expected):
    got = [b["id"] for b in search(query)]
    assert got == expected, f"search({query!r}) returned {got}, expected {expected}"


def test_lowercase_query():
    check("dune", ["dune"])


def test_uppercase_query():
    check("DUNE", ["dune"])


def test_spaces_around_query():
    check("  the hobbit ", ["hobbit"])


def test_exact_title_still_works():
    check("Dune", ["dune"])


def test_blank_query_finds_nothing():
    check("   ", [])
