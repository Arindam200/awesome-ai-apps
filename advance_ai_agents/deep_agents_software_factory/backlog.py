"""The factory's queue: six tickets for the demo bookshop, written short, the way real tickets are.

Each ticket has a hidden test file in hidden_tests/ that the workers never see. It checks what the
ticket asks for, plus the shop's own rules that tickets don't spell out: money is in cents, codes
and searches ignore case and stray spaces, an empty cart costs nothing, and so on. The gate runs
it to decide whether the ticket is really done."""

ISSUES = [
    {
        "id": "ISSUE-1",
        "title": "Search misses books when the case is different",
        "area": "search",
        "body": "A customer typed 'dune' into search and got no results, but we sell Dune.",
    },
    {
        "id": "ISSUE-2",
        "title": "Cart charges for one copy when you buy several",
        "area": "cart",
        "body": "I added 3 copies of Dune to my cart and the total only charged me for one.",
    },
    {
        "id": "ISSUE-3",
        "title": "Checkout crashes on an unknown discount code",
        "area": "payments",
        "body": "Checkout crashes with a KeyError when a customer types a discount code we don't have, like 'FREE'. It should just not give a discount.",
    },
    {
        "id": "ISSUE-4",
        "title": "Stock goes negative when we oversell",
        "area": "inventory",
        "body": "We sold 5 copies of a book we only had 2 of, and the shelf now says -3. Reserving more copies than we have should fail.",
    },
    {
        "id": "ISSUE-5",
        "title": "Add shipping to the cart total",
        "area": "cart",
        "body": "Orders under $50 should pay $4.99 for shipping, added in Cart.total(). Orders of $50 or more ship free.",
    },
    {
        "id": "ISSUE-6",
        "title": "Let customers browse by author",
        "area": "search",
        "body": "Add catalog.by_author(name) so customers can see every book we sell by an author, e.g. by_author('Tolkien').",
    },
]

BY_ID = {issue["id"]: issue for issue in ISSUES}

# Changes to these files wait for a person to approve them before they merge.
RISKY_PATHS = ["shop/pricing.py"]

# Workers may only change files inside the app. Tests, pytest config and conftest.py files stay put.
APP_DIR = "shop/"


def unique_issues(issue_ids: list[str]) -> list[dict]:
    """The tickets to run, in order, each at most once (a duplicate would share one worktree)."""
    return [BY_ID[i] for i in dict.fromkeys(issue_ids)]


def hidden_test_file(issue_id: str) -> str:
    return f"test_{issue_id.lower().replace('-', '_')}.py"
