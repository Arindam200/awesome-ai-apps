"""Booking rules, tested without any API keys. Run: uv run pytest"""

import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from restaurant import ALL_CODES, Booking, BookingError, Restaurant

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
            o
            for o in restaurant.bookings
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


# ---- review fixes ----------------------------------------------------------------------


def test_two_calls_never_get_the_same_table(restaurant, tmp_path):
    other_call = Restaurant(tmp_path, now=lambda: NOW)  # loaded before either books
    for i in range(3):
        restaurant.book_table(f"Guest {i}", SATURDAY, "13:00", 2)
    other_call.book_table("Late caller", SATURDAY, "13:00", 2)
    saved = Restaurant(tmp_path, now=lambda: NOW).bookings
    at_one = [b for b in saved if b.date == SATURDAY and b.time == "13:00"]
    assert len(at_one) == 4  # nobody's booking was overwritten
    assert len({b.table for b in at_one}) == 4  # and every party has its own table


def test_failed_save_changes_nothing(restaurant, monkeypatch):
    def disk_full(bookings):
        raise OSError("disk full")

    monkeypatch.setattr(restaurant, "_write", disk_full)
    with pytest.raises(BookingError, match="Nothing was changed"):
        restaurant.cancel_booking("4821")
    assert any(b.code == "4821" for b in restaurant.bookings)
    monkeypatch.undo()
    assert "Sam Rivera" in restaurant.find_booking(code="4821")


def test_name_lookup_puts_upcoming_bookings_first(restaurant, tmp_path):
    past = [
        {
            "code": f"10{i}0",
            "name": "Jordan",
            "party_size": 2,
            "date": f"2026-11-0{i}",
            "time": "19:00",
            "table": "T1",
            "notes": "",
        }
        for i in range(1, 5)
    ]
    file = tmp_path / "bookings.json"
    file.write_text(json.dumps(json.loads(file.read_text("utf-8")) + past), "utf-8")
    restaurant.book_table("Jordan", FRIDAY, "18:00", 2)
    answer = restaurant.find_booking(name="jordan")
    assert answer.startswith("Booking") and "Friday December 11" in answer.split(".")[0]
    assert "There are 2 more" in answer


@pytest.mark.parametrize("at", ["18:00+00:00", "18:00Z", "6pm", "18:00:00"])
def test_only_plain_24_hour_times_are_accepted(restaurant, at):
    with pytest.raises(BookingError, match="HH:MM"):
        restaurant.check_availability(FRIDAY, at, 2)


def test_change_cannot_create_a_duplicate_party(restaurant):
    restaurant.book_table("Jordan", FRIDAY, "18:00", 2)
    second = restaurant.book_table("Jordan", FRIDAY, "20:30", 2)
    code = "".join(ch for ch in second.split("Booking number")[1] if ch.isdigit())
    with pytest.raises(BookingError, match="already has this table"):
        restaurant.change_booking(code, at="18:00")


def test_no_endless_loop_when_every_code_is_taken():
    taken = [Booking(code, "x", 2, FRIDAY, "18:00", "T1") for code in ALL_CODES]
    with pytest.raises(BookingError, match="full"):
        Restaurant._new_code(taken)


def test_failed_move_suggests_times_next_to_its_own_slot(restaurant):
    first = restaurant.book_table("Jordan", SATURDAY, "13:00", 8)  # the only 8-seat table
    restaurant.book_table("Casey", SATURDAY, "15:00", 8)
    code = "".join(ch for ch in first.split("Booking number")[1] if ch.isdigit())
    with pytest.raises(BookingError, match="I can't move it there") as refused:
        restaurant.change_booking(code, at="14:30")
    assert "1:30 PM" in str(refused.value)  # its own 13:00 slot counts as free
