"""ISSUE-4: reserve() refuses to oversell, keeps the stock as it was, and rejects silly quantities."""
from shop.inventory import Inventory, OutOfStock


def outcome(stock, book_id, qty):
    inv = Inventory(stock)
    try:
        inv.reserve(book_id, qty)
        return "no error", inv
    except Exception as exc:  # noqa: BLE001
        return type(exc).__name__, inv


def test_oversell_raises():
    got, _ = outcome({"dune": 2}, "dune", 5)
    assert got == "OutOfStock", f"reserve('dune', 5) with 2 on the shelf should raise OutOfStock, got {got}"


def test_failed_reserve_keeps_stock():
    _, inv = outcome({"dune": 2}, "dune", 5)
    got = inv.available("dune")
    assert got == 2, f"a failed reserve('dune', 5) with 2 on the shelf left {got} on the shelf, expected 2"


def test_reserve_everything():
    got, inv = outcome({"dune": 2}, "dune", 2)
    assert (got, inv.available("dune")) == ("no error", 0), \
        f"reserve('dune', 2) with 2 on the shelf should leave 0, got {got} and {inv.available('dune')} left"


def test_unknown_book_is_out_of_stock():
    got, _ = outcome({"dune": 2}, "hobbit", 1)
    assert got == "OutOfStock", f"reserve('hobbit', 1) for a book we don't stock should raise OutOfStock, got {got}"


def test_zero_copies():
    got, _ = outcome({"dune": 2}, "dune", 0)
    assert got == "ValueError", f"reserve('dune', 0) should raise ValueError, got {got}"


def test_negative_copies():
    got, _ = outcome({"dune": 2}, "dune", -1)
    assert got == "ValueError", f"reserve('dune', -1) should raise ValueError, got {got}"


assert OutOfStock  # the exception the ticket's fix should use already exists
