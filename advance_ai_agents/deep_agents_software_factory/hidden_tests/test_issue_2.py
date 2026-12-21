"""ISSUE-2: the cart charges price x quantity, in dollars and cents.
Every cart here is $50 or more, so it holds before and after shipping (ISSUE-5) lands."""
from shop.cart import Cart


def check(items, expected, what):
    cart = Cart()
    for book_id, qty in items:
        cart.add(book_id, qty)
    got = cart.total()
    assert isinstance(got, (int, float)), (
        f"{what}: total() returned {got!r}, a {type(got).__name__}; it must return a float")
    assert got == expected, f"{what} should cost ${expected:.2f}, got {got!r}"


def test_six_copies():
    check([("dune", 6)], 59.94, "6 copies of Dune ($9.99 each)")


def test_mixed_quantities():
    check([("dune", 4), ("lotr", 1)], 64.96, "4 x Dune + 1 x The Lord of the Rings")


def test_adding_the_same_book_twice():
    check([("lotr", 1), ("lotr", 1)], 50.0, "adding The Lord of the Rings ($25) twice")
