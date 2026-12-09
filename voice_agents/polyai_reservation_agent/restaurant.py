"""The restaurant's booking book: opening hours, tables and reservations.

Plain Python with no voice code, so you can read it, test it and swap it for your own
booking system. Bookings live in data/bookings.json, created from bookings.sample.json on
first run. Delete bookings.json to start over.

Every public method returns a short sentence the agent can say out loud.
"""

from __future__ import annotations

import json
import random
import threading
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


@dataclass
class Booking:
    code: str
    name: str
    party_size: int
    date: str  # YYYY-MM-DD
    time: str  # HH:MM, 24-hour
    table: str
    notes: str = ""

    @property
    def start(self) -> datetime:
        return datetime.fromisoformat(f"{self.date}T{self.time}")


class BookingError(ValueError):
    """A request the restaurant can't accept. The message is safe to say to the caller."""


class Restaurant:
    def __init__(self, data_dir: Path = DATA_DIR, now=datetime.now) -> None:
        self._now = now  # injectable clock, so tests don't depend on the real date
        self._lock = threading.Lock()
        self._bookings_file = data_dir / "bookings.json"
        self.info = json.loads((data_dir / "restaurant.json").read_text(encoding="utf-8"))
        self.name: str = self.info["name"]
        self.length = timedelta(minutes=self.info["booking_minutes"])
        self.tables: list[dict] = sorted(self.info["tables"], key=lambda t: t["seats"])
        if self._bookings_file.exists():
            raw = json.loads(self._bookings_file.read_text(encoding="utf-8"))
            self.bookings = [Booking(**b) for b in raw]
        else:
            self.bookings = self._load_sample(data_dir / "bookings.sample.json")
            self._save()

    # ---- what the caller can ask for ------------------------------------------------

    def check_availability(self, day: str, at: str, party_size: int) -> str:
        start = self._validate(day, at, party_size)
        if self._free_table(start, party_size):
            return f"Yes, a table for {party_size} is free on {_say(start)}."
        options = self._alternatives(start, party_size)
        if not options:
            return f"Sorry, {_say(start)} is fully booked for {party_size}, with nothing close."
        times = ", ".join(_say_time(o) for o in options)
        return f"{_say(start)} is fully booked for {party_size}. Free that day: {times}."

    def book_table(self, name: str, day: str, at: str, party_size: int, notes: str = "") -> str:
        name = name.strip()
        if not name:
            raise BookingError("I need a name for the booking.")
        with self._lock:
            start = self._validate(day, at, party_size)
            for b in self.bookings:
                if b.name.lower() == name.lower() and b.start == start:
                    raise BookingError(
                        f"{name} already has this table, booking number {_spell(b.code)}. "
                        "Use change_booking to update it."
                    )
            table = self._free_table(start, party_size)
            if not table:
                raise BookingError(
                    f"That time was just taken. {self.check_availability(day, at, party_size)}"
                )
            booking = Booking(
                code=self._new_code(),
                name=name,
                party_size=party_size,
                date=start.date().isoformat(),
                time=start.strftime("%H:%M"),
                table=table,
                notes=notes.strip(),
            )
            self.bookings.append(booking)
            self._save()
        return (
            f"Booked: {name}, {party_size} people, {_say(start)}. "
            f"Booking number {_spell(booking.code)}."
        )

    def find_booking(self, code: str = "", name: str = "") -> str:
        matches = self._find(code, name)
        if not matches:
            return "I couldn't find a booking with that number or name."
        return " ".join(
            f"Booking {_spell(b.code)}: {b.name}, {b.party_size} people, {_say(b.start)}."
            + (f" Notes: {b.notes}." if b.notes else "")
            for b in matches[:3]
        )

    def change_booking(
        self, code: str, day: str = "", at: str = "", party_size: int = 0, notes: str = ""
    ) -> str:
        with self._lock:
            booking = self._one(code)
            new_day = day or booking.date
            new_time = at or booking.time
            new_size = party_size or booking.party_size
            start = self._validate(new_day, new_time, new_size)
            table = self._free_table(start, new_size, ignore=booking.code)
            if not table:
                raise BookingError(
                    f"I can't move it there. "
                    f"{self.check_availability(new_day, new_time, new_size)}"
                )
            booking.date = start.date().isoformat()
            booking.time = start.strftime("%H:%M")
            booking.party_size = new_size
            booking.table = table
            if notes.strip():
                booking.notes = notes.strip()
            self._save()
        return f"Changed. Booking {_spell(code)} is now {new_size} people, {_say(start)}."

    def cancel_booking(self, code: str) -> str:
        with self._lock:
            booking = self._one(code)
            self.bookings.remove(booking)
            self._save()
        return f"Cancelled booking {_spell(code)} for {booking.name} on {_say(booking.start)}."

    # ---- rules ----------------------------------------------------------------------

    def hours_for(self, d: date) -> tuple[time, time] | None:
        hours = self.info["hours"][WEEKDAYS[d.weekday()]]
        if not hours:
            return None
        return time.fromisoformat(hours[0]), time.fromisoformat(hours[1])

    def _validate(self, day: str, at: str, party_size: int) -> datetime:
        try:
            start = datetime.fromisoformat(f"{day.strip()}T{at.strip()}")
        except ValueError:
            raise BookingError(
                "I need the date as YYYY-MM-DD and the time as HH:MM, 24-hour."
            ) from None
        if party_size < 1:
            raise BookingError("The party needs at least one person.")
        if party_size > self.info["max_party_size"]:
            raise BookingError(
                f"We book up to {self.info['max_party_size']} people by phone. For bigger "
                f"groups, email {self.info['large_party_contact']}."
            )
        if start < self._now():
            raise BookingError("That time has already passed.")
        hours = self.hours_for(start.date())
        if not hours:
            raise BookingError(f"We're closed on {start:%A}s.")
        opens, closes = hours
        last = (datetime.combine(start.date(), closes) - self.length).time()
        if not opens <= start.time() <= last:
            raise BookingError(
                f"On {start:%A}s we seat from {_say_time(opens)} to {_say_time(last)}."
            )
        if start.minute % self.info["slot_minutes"]:
            raise BookingError("We book on the quarter hour, like 7:00, 7:15 or 7:30.")
        return start

    def _free_table(self, start: datetime, party_size: int, ignore: str = "") -> str | None:
        """The smallest table that seats the party and is free for the whole booking."""
        end = start + self.length
        busy = {
            b.table
            for b in self.bookings
            if b.code != ignore and b.start < end and start < b.start + self.length
        }
        for table in self.tables:  # sorted smallest first
            if table["seats"] >= party_size and table["id"] not in busy:
                return table["id"]
        return None

    def _alternatives(self, wanted: datetime, party_size: int, limit: int = 3) -> list[time]:
        """Free start times on the same day, closest to the one asked for first."""
        hours = self.hours_for(wanted.date())
        if not hours:
            return []
        step = timedelta(minutes=self.info["slot_minutes"])
        slot = datetime.combine(wanted.date(), hours[0])
        last = datetime.combine(wanted.date(), hours[1]) - self.length
        free = []
        while slot <= last:
            if slot >= self._now() and self._free_table(slot, party_size):
                free.append(slot)
            slot += step
        free.sort(key=lambda s: abs(s - wanted))
        return sorted(s.time() for s in free[:limit])

    def _find(self, code: str, name: str) -> list[Booking]:
        code = "".join(ch for ch in code if ch.isdigit())
        if code:
            return [b for b in self.bookings if b.code == code]
        name = name.strip().lower()
        if name:
            return [b for b in self.bookings if name in b.name.lower()]
        return []

    def _one(self, code: str) -> Booking:
        matches = self._find(code, "")
        if not matches:
            raise BookingError(f"I can't find booking number {_spell(code)}.")
        return matches[0]

    # ---- storage --------------------------------------------------------------------

    def _new_code(self) -> str:
        taken = {b.code for b in self.bookings}
        while (code := f"{random.randint(1000, 9999)}") in taken:
            pass
        return code

    def _load_sample(self, path: Path) -> list[Booking]:
        today = self._now().date()
        bookings = []
        for b in json.loads(path.read_text(encoding="utf-8"))["bookings"]:
            ahead = (WEEKDAYS.index(b.pop("day")) - today.weekday()) % 7
            bookings.append(Booking(date=(today + timedelta(days=ahead)).isoformat(), **b))
        return bookings

    def _save(self) -> None:
        tmp = self._bookings_file.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(b) for b in self.bookings], indent=2), "utf-8")
        tmp.replace(self._bookings_file)  # atomic: a crash never leaves half a file


# ---- speaking helpers ------------------------------------------------------------------


def _say_time(t: time | datetime) -> str:
    """19:30 -> '7:30 PM', 12:00 -> '12 PM'."""
    hour = t.hour % 12 or 12
    suffix = "AM" if t.hour < 12 else "PM"
    return f"{hour} {suffix}" if t.minute == 0 else f"{hour}:{t.minute:02d} {suffix}"


def _say(dt: datetime) -> str:
    """'Friday December 11 at 7:30 PM'."""
    return f"{dt:%A %B} {dt.day} at {_say_time(dt)}"


def _spell(code: str) -> str:
    """'4821' -> '4 8 2 1', so the voice reads digits, not 'four thousand...'."""
    return " ".join(code)
