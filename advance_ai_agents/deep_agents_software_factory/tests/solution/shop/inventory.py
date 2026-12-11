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
        if qty <= 0:
            raise ValueError("qty must be at least 1")
        if self.available(book_id) < qty:
            raise OutOfStock(book_id)
        self.stock[book_id] = self.available(book_id) - qty
