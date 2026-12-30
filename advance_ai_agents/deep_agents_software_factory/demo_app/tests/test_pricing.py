from shop.pricing import apply_discount


def test_save10():
    assert apply_discount(100.0, "SAVE10") == 90.0
