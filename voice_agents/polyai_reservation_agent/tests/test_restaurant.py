"""Booking rules, tested without any API keys. Run: uv run pytest"""

import shutil
from datetime import datetime
from pathlib import Path

import pytest

from restaurant import BookingError, Restaurant

DATA = Path(__file__).resolve().parents[1] / "data"
NOW = datetime(2026, 12, 9, 15, 0)  # a Wednesday afternoon
FRIDAY = "2026-12-11"
SATURDAY = "2026-12-12"


@pytest.fixture
def restaurant(tmp_path: Path) -> Restaurant:
    for name in ("restaurant.json", "bookings.sample.json"):
        shutil.copy(DATA / name, tmp_path / name)
    return Restaurant(tmp_path, now=lambda: NOW)


def test_sample_bookings_land_on_the_next_weekday(restaurant):
    sam = next(b for b in restaurant.bookings if b.code == "4821")
    assert sam.date == SATURDAY


def test_free_time_says_yes(restaurant):
    assert restaurant.check_availability(FRIDAY, "18:00", 2).startswith("Yes")


def test_full_time_offers_free_times_nearby(restaurant):
    answer = restaurant.check_availability(FRIDAY, "19:30", 4)
    assert "fully booked" in answer
    assert "6 PM" in answer and "8:30 PM" in answer


def test_booking_then_find_then_cancel(restaurant):
    answer = restaurant.book_table("Jordan", FRIDAY, "18:00", 2, "birthday")
    code = answer.split("Booking number ")[1].rstrip(".").replace(" ", "")
    assert "Jordan" in restaurant.find_booking(code=code)
    assert "Cancelled" in restaurant.cancel_booking(code)
    assert "couldn't find" in restaurant.find_booking(code=code)


def test_bookings_are_saved_to_disk(restaurant, tmp_path):
    restaurant.book_table("Jordan", FRIDAY, "18:00", 2)
    reloaded = Restaurant(tmp_path, now=lambda: NOW)
    assert any(b.name == "Jordan" for b in reloaded.bookings)


def test_change_booking_moves_it(restaurant):
    assert "8:30 PM" in restaurant.change_booking("4821", at="20:30")
    assert "Saturday" in restaurant.find_booking(code="4 8 2 1")


def test_find_by_name(restaurant):
    assert "4 8 2 1" in restaurant.find_booking(name="rivera")


@pytest.mark.parametrize(
    "day, at, size, reason",
    [
        ("2026-12-14", "19:00", 2, "closed on Mondays"),
        (FRIDAY, "16:00", 2, "seat from"),
        (FRIDAY, "22:00", 2, "seat from"),  # 90 minutes would run past closing
        (FRIDAY, "19:10", 2, "quarter hour"),
        (FRIDAY, "19:00", 12, "events@"),
        ("2026-12-01", "19:00", 2, "already passed"),
        ("next friday", "7pm", 2, "YYYY-MM-DD"),
    ],
)
def test_rule_breaks_explain_themselves(restaurant, day, at, size, reason):
    with pytest.raises(BookingError, match=reason):
        restaurant.check_availability(day, at, size)


def test_double_booking_is_impossible(restaurant):
    for i in range(3):  # three 2-seat tables, then the 4s and up
        restaurant.book_table(f"Guest {i}", SATURDAY, "13:00", 2)
    for b in restaurant.bookings:
        clashes = [
            o for o in restaurant.bookings
            if o is not b and o.table == b.table and o.date == b.date and o.time == b.time
        ]
        assert not clashes


def test_same_party_cannot_book_twice(restaurant):
    restaurant.book_table("Jordan", FRIDAY, "18:00", 2)
    with pytest.raises(BookingError, match="already has this table"):
        restaurant.book_table("jordan", FRIDAY, "18:00", 2, "birthday")


def test_change_booking_updates_notes(restaurant):
    restaurant.change_booking("4821", notes="window seat")
    assert "window seat" in restaurant.find_booking(code="4821")
