from shop.cart import Cart


def test_one_book_total():
    cart = Cart()
    cart.add("sapiens")
    assert cart.total() == 55.0


def test_remove():
    cart = Cart()
    cart.add("sapiens")
    cart.remove("sapiens")
    assert cart.items == {}
