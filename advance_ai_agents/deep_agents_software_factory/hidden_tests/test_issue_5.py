"""ISSUE-5: $4.99 shipping under $50, free from $50, nothing for an empty cart, in dollars and cents.
Every cart here has one copy per book, so it holds before and after ISSUE-2 lands."""
from shop.cart import Cart


def check(book_ids, expected, what):
    cart = Cart()
    for book_id in book_ids:
        cart.add(book_id)
    got = cart.total()
    assert isinstance(got, (int, float)), (
        f"{what}: total() returned {got!r}, a {type(got).__name__}; it must return a float")
    assert got == expected, f"{what} should cost ${expected:.2f}, got {got!r}"


def test_small_order_pays_shipping():
    check(["dune"], 14.98, "Dune ($9.99) plus shipping")


def test_exactly_fifty_ships_free():
    check(["atlas"], 50.0, "a $50.00 order (free shipping)")


def test_big_order_ships_free():
    check(["sapiens"], 55.0, "a $55.00 order (free shipping)")


def test_two_small_books():
    check(["dune", "hobbit"], 27.48, "Dune + The Hobbit ($22.49) plus shipping")


def test_empty_cart():
    check([], 0, "an empty cart")
