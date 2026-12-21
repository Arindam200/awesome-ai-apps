"""A customer's shopping cart."""
from shop.catalog import get_book


class Cart:
    def __init__(self):
        self.items: dict[str, int] = {}  # book id -> quantity

    def add(self, book_id: str, qty: int = 1) -> None:
        get_book(book_id)  # raises KeyError for an unknown book
        self.items[book_id] = self.items.get(book_id, 0) + qty

    def remove(self, book_id: str) -> None:
        self.items.pop(book_id, None)

    def total(self) -> float:
        """What the customer pays, in dollars."""
        return sum(get_book(book_id)["price"] for book_id in self.items)
