"""How many copies of each book are on the shelf."""


class OutOfStock(Exception):
    """There aren't enough copies to reserve."""


class Inventory:
    def __init__(self, stock: dict[str, int]):
        self.stock = dict(stock)  # book id -> copies on the shelf

    def available(self, book_id: str) -> int:
        return self.stock.get(book_id, 0)

    def reserve(self, book_id: str, qty: int) -> None:
        """Take qty copies off the shelf for an order."""
        self.stock[book_id] = self.available(book_id) - qty
