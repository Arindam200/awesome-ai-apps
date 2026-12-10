"""A restaurant reservation voice agent on PolyAI Dialog-RSN-1 and LiveKit.

Callers book, move or cancel a table, and ask about hours, menu, parking and so on.

    uv run agent.py console           # talk from your terminal (mic + speakers)
    uv run agent.py console --text    # type instead of talking
    uv run agent.py dev               # join rooms on your LiveKit project
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, RunContext, cli
from livekit.agents.llm import function_tool

import polyai
from restaurant import BookingError, Restaurant

load_dotenv(Path(__file__).parent / ".env")
logger = logging.getLogger("reservation-agent")

INSTRUCTIONS = """\
You are Ava, the host who answers the phone at {name}, a {cuisine} restaurant.
You take table bookings and answer questions about the restaurant.

Booking a table:
- You need four things: the day, the time, the number of people, and a name.
  Ask only for what's missing, one question at a time.
- First check the time with check_availability. If it's full, offer the other times the
  tool gave you. Never invent a free time.
- Once the time is free, ask for the name if you don't have it, and ask once if anyone has
  allergies or it's a special occasion. Then call book_table once, with that in notes.
- After booking, say the booking number digit by digit and the day and time back.
- To add or fix details on a booking that already exists, use change_booking. Never call
  book_table twice for the same party.

Changing or cancelling:
- If they give a booking number, use it. If they give a name instead, call find_booking
  with the name straight away. Don't ask for a number they haven't offered.
- A name given while making a new booking is for book_table, not find_booking.
- Read the booking back and get a yes before you cancel it.

Dates and times:
- Today is {today}. The next seven days are: {week}.
- Turn "tonight", "this Friday" or "tomorrow at half seven" into a date (YYYY-MM-DD) and a
  24-hour time (HH:MM) yourself before calling a tool. "Seven" for dinner means 19:00.

How to speak (this is a phone call):
- One or two short sentences per turn. Warm, calm, no filler.
- Say times like "7:30 PM", never "19:30". Never read out dates in YYYY-MM-DD form.
- If a tool result starts with "Problem:", explain it kindly in plain words.
- Only answer from the facts below or tool results. If you don't know, say so and offer
  the email {contact}.

About {name}:
- Address: {address}.
- Opening hours: {hours}.
- Phone bookings are for up to {max_party} people. Bigger groups email {contact}.
{facts}
"""


def build_instructions(restaurant: Restaurant, now: datetime) -> str:
    """Fill the prompt with today's date and the restaurant's facts (a few hundred tokens)."""
    info = restaurant.info
    week = ", ".join(
        f"{d:%A} {d.date().isoformat()}" for d in (now + timedelta(days=i) for i in range(1, 8))
    )
    hours = "; ".join(
        f"{day.title()} {h[0]}-{h[1]}" if h else f"{day.title()} closed"
        for day, h in info["hours"].items()
    )
    return INSTRUCTIONS.format(
        name=info["name"],
        cuisine=info["cuisine"],
        today=f"{now:%A} {now.date().isoformat()}, and it's {now:%H:%M}",
        week=week,
        contact=info["large_party_contact"],
        address=info["address"],
        hours=hours,
        max_party=info["max_party_size"],
        facts="\n".join(f"- {fact}" for fact in info["facts"]),
    )


class ReservationAgent(Agent):
    def __init__(self, restaurant: Restaurant) -> None:
        super().__init__(instructions=build_instructions(restaurant, datetime.now()))
        self.restaurant = restaurant

    @function_tool
    async def check_availability(
        self, context: RunContext, date: str, time: str, party_size: int
    ) -> str:
        """Check if a table is free. Returns nearby free times when it isn't.

        Args:
            date: The day, as YYYY-MM-DD.
            time: The start time, as 24-hour HH:MM, e.g. 19:30.
            party_size: Number of people, including the caller.
        """
        return await _run(self.restaurant.check_availability, date, time, party_size)

    @function_tool
    async def book_table(
        self,
        context: RunContext,
        name: str,
        date: str,
        time: str,
        party_size: int,
        notes: str = "",
    ) -> str:
        """Book a table. Check availability first.

        Args:
            name: The name the booking is under.
            date: The day, as YYYY-MM-DD.
            time: The start time, as 24-hour HH:MM.
            party_size: Number of people.
            notes: Allergies or occasions, e.g. "nut allergy, birthday". Empty if none.
        """
        return await _run(self.restaurant.book_table, name, date, time, party_size, notes)

    @function_tool
    async def find_booking(self, context: RunContext, code: str = "", name: str = "") -> str:
        """Look up a booking by its 4-digit booking number, or by the caller's name.

        Args:
            code: The booking number, e.g. 4821. Empty to search by name.
            name: The name on the booking. Used when there's no booking number.
        """
        return await _run(self.restaurant.find_booking, code, name)

    @function_tool
    async def change_booking(
        self,
        context: RunContext,
        code: str,
        date: str = "",
        time: str = "",
        party_size: int = 0,
        notes: str = "",
    ) -> str:
        """Change a booking's day, time, number of people or notes.

        Args:
            code: The 4-digit booking number.
            date: The new day as YYYY-MM-DD, or empty to keep the same day.
            time: The new time as 24-hour HH:MM, or empty to keep the same time.
            party_size: The new number of people, or 0 to keep it.
            notes: New allergies or occasion notes, or empty to keep them.
        """
        return await _run(self.restaurant.change_booking, code, date, time, party_size, notes)

    @function_tool
    async def cancel_booking(self, context: RunContext, code: str) -> str:
        """Cancel a booking. Confirm with the caller first.

        Args:
            code: The 4-digit booking number.
        """
        return await _run(self.restaurant.cancel_booking, code)


async def _run(method, *args) -> str:
    """Call a Restaurant method and log it. Rule breaks become a sentence for the agent.

    Restaurant methods lock and read a file, so they run in a worker thread: the voice
    keeps flowing even if another call holds the lock for a moment.
    """
    try:
        result = await asyncio.to_thread(method, *args)
    except BookingError as exc:
        result = f"Problem: {exc}"
    logger.info("%s%s -> %s", method.__name__, args, result)
    return result


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    ctx.add_shutdown_callback(polyai.aclose)
    restaurant = await asyncio.to_thread(Restaurant)  # takes the file lock, so off the loop

    session = AgentSession(llm=polyai.dialog_rsn_1())
    await session.start(agent=ReservationAgent(restaurant), room=ctx.room)
    await session.generate_reply(
        instructions=f"Answer the phone: thank them for calling {restaurant.name}, say "
        "you're Ava, and ask how you can help. One short sentence."
    )


if __name__ == "__main__":
    cli.run_app(server)
