from shop.inventory import Inventory


def test_reserve_takes_copies_off_the_shelf():
    inv = Inventory({"dune": 2})
    inv.reserve("dune", 1)
    assert inv.available("dune") == 1
