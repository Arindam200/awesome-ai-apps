from shop.catalog import get_book, search


def test_get_book():
    assert get_book("dune")["title"] == "Dune"


def test_search_finds_exact_title():
    assert [b["id"] for b in search("Dune")] == ["dune"]
