"""The books we sell."""

BOOKS = [
    {"id": "dune", "title": "Dune", "author": "Frank Herbert", "price": 9.99},
    {"id": "hobbit", "title": "The Hobbit", "author": "J.R.R. Tolkien", "price": 12.50},
    {"id": "lotr", "title": "The Lord of the Rings", "author": "J.R.R. Tolkien", "price": 25.00},
    {"id": "silmarillion", "title": "The Silmarillion", "author": "J.R.R. Tolkien", "price": 14.99},
    {"id": "atlas", "title": "Atlas of Remote Islands", "author": "Judith Schalansky", "price": 50.00},
    {"id": "sapiens", "title": "Sapiens", "author": "Yuval Noah Harari", "price": 55.00},
]

_BY_ID = {book["id"]: book for book in BOOKS}


def get_book(book_id: str) -> dict:
    """One book by its id. Raises KeyError for an unknown id."""
    return _BY_ID[book_id]


def search(query: str) -> list[dict]:
    """Books whose title contains the query."""
    query = query.strip().lower()
    if not query:
        return []
    return [book for book in BOOKS if query in book["title"].lower()]


def by_author(name: str) -> list[dict]:
    name = name.strip().lower()
    return sorted((b for b in BOOKS if name in b["author"].lower()), key=lambda b: b["title"])
