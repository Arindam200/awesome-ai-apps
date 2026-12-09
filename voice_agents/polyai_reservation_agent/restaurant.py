"""The restaurant's booking book: opening hours, tables and reservations.

Plain Python with no voice code, so you can read it, test it and swap it for your own
booking system. Bookings live in data/bookings.json, created from bookings.sample.json on
first run. Delete bookings.json to start over.

Every public method returns a short sentence the agent can say out loud.

Several calls can run at once, each with its own Restaurant, even in separate processes.
So every method locks the bookings file, reads the latest bookings, and (for a change)
saves a new list before letting go. Two callers can never get the same table.
"""

from __future__ import annotations

import json
import random
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

from filelock import FileLock, Timeout

DATA_DIR = Path(__file__).parent / "data"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
ALL_CODES = [str(n) for n in range(1000, 10000)]  # four digits, easy to say on a call

# One lock for every Restaurant in this process; the file lock covers other processes.
_PROCESS_LOCK = threading.RLock()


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
        self._bookings_file = data_dir / "bookings.json"
        self._file_lock = FileLock(data_dir / "bookings.lock", timeout=10)
        self.info = json.loads((data_dir / "restaurant.json").read_text(encoding="utf-8"))
        self.name: str = self.info["name"]
        self.length = timedelta(minutes=self.info["booking_minutes"])
        self.tables: list[dict] = sorted(self.info["tables"], key=lambda t: t["seats"])
        with self._locked():
            if not self._bookings_file.exists():
                self._write(self._load_sample(data_dir / "bookings.sample.json"))
            self.bookings = self._read()  # the latest saved bookings, refreshed on every call

    # ---- what the caller can ask for ------------------------------------------------

    def check_availability(self, day: str, at: str, party_size: int) -> str:
        with self._locked():
            return self._availability(self._refresh(), day, at, party_size)

    def book_table(self, name: str, day: str, at: str, party_size: int, notes: str = "") -> str:
        name = name.strip()
        if not name:
            raise BookingError("I need a name for the booking.")
        with self._locked():
            bookings = self._refresh()
            start = self._validate(day, at, party_size)
            self._refuse_duplicate(bookings, name, start)
            table = self._free_table(bookings, start, party_size)
            if not table:
                raise BookingError(
                    f"That time was just taken. {self._availability(bookings, day, at, party_size)}"
                )
            booking = Booking(
                code=self._new_code(bookings),
                name=name,
                party_size=party_size,
                date=start.date().isoformat(),
                time=start.strftime("%H:%M"),
                table=table,
                notes=notes.strip(),
            )
            self._commit([*bookings, booking])
        return (
            f"Booked: {name}, {party_size} people, {_say(start)}. "
            f"Booking number {_spell(booking.code)}."
        )

    def find_booking(self, code: str = "", name: str = "") -> str:
        with self._locked():
            matches = self._find(self._refresh(), code, name)
        if not matches:
            return "I couldn't find a booking with that number or name."
        said = " ".join(
            f"Booking {_spell(b.code)}: {b.name}, {b.party_size} people, {_say(b.start)}."
            + (f" Notes: {b.notes}." if b.notes else "")
            for b in matches[:3]
        )
        if len(matches) > 3:
            said += f" There are {len(matches) - 3} more. Ask for the booking number."
        return said

    def change_booking(
        self, code: str, day: str = "", at: str = "", party_size: int = 0, notes: str = ""
    ) -> str:
        with self._locked():
            bookings = self._refresh()
            booking = self._one(bookings, code)
            new_day = day or booking.date
            new_time = at or booking.time
            new_size = party_size or booking.party_size
            start = self._validate(new_day, new_time, new_size)
            self._refuse_duplicate(bookings, booking.name, start, ignore=booking.code)
            table = self._free_table(bookings, start, new_size, ignore=booking.code)
            if not table:
                raise BookingError(
                    "I can't move it there. "
                    f"{self._availability(bookings, new_day, new_time, new_size)}"
                )
            changed = replace(
                booking,
                date=start.date().isoformat(),
                time=start.strftime("%H:%M"),
                party_size=new_size,
                table=table,
                notes=notes.strip() or booking.notes,
            )
            self._commit([changed if b.code == booking.code else b for b in bookings])
        return f"Changed. Booking {_spell(code)} is now {new_size} people, {_say(start)}."

    def cancel_booking(self, code: str) -> str:
        with self._locked():
            bookings = self._refresh()
            booking = self._one(bookings, code)
            self._commit([b for b in bookings if b.code != booking.code])
        return f"Cancelled booking {_spell(code)} for {booking.name} on {_say(booking.start)}."

    # ---- rules ----------------------------------------------------------------------

    def hours_for(self, d: date) -> tuple[time, time] | None:
        hours = self.info["hours"][WEEKDAYS[d.weekday()]]
        if not hours:
            return None
        return time.fromisoformat(hours[0]), time.fromisoformat(hours[1])

    def _availability(self, bookings: list[Booking], day: str, at: str, party_size: int) -> str:
        start = self._validate(day, at, party_size)
        if self._free_table(bookings, start, party_size):
            return f"Yes, a table for {party_size} is free on {_say(start)}."
        options = self._alternatives(bookings, start, party_size)
        if not options:
            return f"Sorry, {_say(start)} is fully booked for {party_size}, with nothing close."
        times = ", ".join(_say_time(o) for o in options)
        return f"{_say(start)} is fully booked for {party_size}. Free that day: {times}."

    def _validate(self, day: str, at: str, party_size: int) -> datetime:
        day, at = day.strip(), at.strip()
        # Plain local times only: "19:30" works, "19:30+00:00" or "7pm" doesn't.
        if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and re.fullmatch(r"\d{2}:\d{2}", at)):
            raise BookingError("I need the date as YYYY-MM-DD and the time as HH:MM, 24-hour.")
        try:
            start = datetime.fromisoformat(f"{day}T{at}")
        except ValueError:
            raise BookingError("That isn't a real date or time.") from None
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

    @staticmethod
    def _refuse_duplicate(
        bookings: list[Booking], name: str, start: datetime, ignore: str = ""
    ) -> None:
        """One party, one table: the same name can't hold two bookings at the same time."""
        for b in bookings:
            if b.code != ignore and b.name.lower() == name.lower() and b.start == start:
                raise BookingError(
                    f"{b.name} already has this table, booking number {_spell(b.code)}. "
                    "Use change_booking to update it."
                )

    def _free_table(
        self, bookings: list[Booking], start: datetime, party_size: int, ignore: str = ""
    ) -> str | None:
        """The smallest table that seats the party and is free for the whole booking."""
        end = start + self.length
        busy = {
            b.table
            for b in bookings
            if b.code != ignore and b.start < end and start < b.start + self.length
        }
        for table in self.tables:  # sorted smallest first
            if table["seats"] >= party_size and table["id"] not in busy:
                return table["id"]
        return None

    def _alternatives(
        self, bookings: list[Booking], wanted: datetime, party_size: int, limit: int = 3
    ) -> list[time]:
        """Free start times on the same day, closest to the one asked for first."""
        hours = self.hours_for(wanted.date())
        if not hours:
            return []
        step = timedelta(minutes=self.info["slot_minutes"])
        slot = datetime.combine(wanted.date(), hours[0])
        last = datetime.combine(wanted.date(), hours[1]) - self.length
        free = []
        while slot <= last:
            if slot >= self._now() and self._free_table(bookings, slot, party_size):
                free.append(slot)
            slot += step
        free.sort(key=lambda s: abs(s - wanted))
        return sorted(s.time() for s in free[:limit])

    def _find(self, bookings: list[Booking], code: str, name: str) -> list[Booking]:
        code = "".join(ch for ch in code if ch.isdigit())
        if code:
            return [b for b in bookings if b.code == code]
        name = name.strip().lower()
        if not name:
            return []
        matches = [b for b in bookings if name in b.name.lower()]
        # Upcoming bookings first, soonest first; then past ones, most recent first.
        now = self._now()
        upcoming = sorted((b for b in matches if b.start >= now), key=lambda b: b.start)
        past = sorted((b for b in matches if b.start < now), key=lambda b: b.start, reverse=True)
        return upcoming + past

    def _one(self, bookings: list[Booking], code: str) -> Booking:
        matches = self._find(bookings, code, "")
        if not matches:
            raise BookingError(f"I can't find booking number {_spell(code)}.")
        return matches[0]

    @staticmethod
    def _new_code(bookings: list[Booking]) -> str:
        taken = {b.code for b in bookings}
        free = [code for code in ALL_CODES if code not in taken]
        if not free:
            raise BookingError(
                "Our booking system is full, so I can't take a new booking right now. "
                "Please email the restaurant."
            )
        return random.choice(free)

    # ---- storage --------------------------------------------------------------------

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Hold the bookings, against this process and every other one using the file."""
        with _PROCESS_LOCK:
            try:
                self._file_lock.acquire()
            except Timeout:
                raise BookingError("The booking system is busy. Please try again.") from None
            try:
                yield
            finally:
                self._file_lock.release()

    def _refresh(self) -> list[Booking]:
        """Re-read the bookings, so this call sees what other calls saved. Hold the lock."""
        self.bookings = self._read()
        return self.bookings

    def _commit(self, bookings: list[Booking]) -> None:
        """Save a new list of bookings. `self.bookings` only changes once the save worked,
        so a failed save leaves memory and disk the same. Hold the lock."""
        try:
            self._write(bookings)
        except OSError:
            raise BookingError("Sorry, I couldn't save that. Nothing was changed.") from None
        self.bookings = bookings

    def _read(self) -> list[Booking]:
        raw = json.loads(self._bookings_file.read_text(encoding="utf-8"))
        return [Booking(**b) for b in raw]

    def _write(self, bookings: list[Booking]) -> None:
        tmp = self._bookings_file.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(b) for b in bookings], indent=2), "utf-8")
        tmp.replace(self._bookings_file)  # atomic: a crash never leaves half a file

    def _load_sample(self, path: Path) -> list[Booking]:
        today = self._now().date()
        bookings = []
        for b in json.loads(path.read_text(encoding="utf-8"))["bookings"]:
            ahead = (WEEKDAYS.index(b.pop("day")) - today.weekday()) % 7
            bookings.append(Booking(date=(today + timedelta(days=ahead)).isoformat(), **b))
        return bookings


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
