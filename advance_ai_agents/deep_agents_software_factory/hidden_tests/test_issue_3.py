"""ISSUE-3: unknown codes leave the total alone, codes ignore case and stray spaces, results are in cents."""
from shop.pricing import apply_discount


def check(total, code, expected):
    try:
        got = apply_discount(total, code)
    except Exception as exc:  # noqa: BLE001
        got = f"{type(exc).__name__}: {exc}"
    assert isinstance(got, (int, float, str)), (
        f"apply_discount({total}, {code!r}) returned {got!r}, a {type(got).__name__}; it must return a float")
    assert got == expected, f"apply_discount({total}, {code!r}) should give {expected}, got {got!r}"


def test_unknown_code():
    check(40.0, "FREE", 40.0)


def test_lowercase_code():
    check(40.0, "save10", 36.0)


def test_spaces_around_code():
    check(40.0, " SAVE10 ", 36.0)


def test_rounded_to_cents():
    check(19.99, "SAVE10", 17.99)


def test_known_code_still_works():
    check(30.0, "HALF", 15.0)
