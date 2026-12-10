"""Run a typed phone call through the real agent. No microphone or LiveKit room needed.

    uv run python scripts/text_check.py
    uv run python scripts/text_check.py "Do you have vegan options?" "Where do I park?"

Same agent, prompt and tools as agent.py, on a throwaway copy of the bookings, so your
data/bookings.json isn't touched. Needs POLY_API_KEY.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import AgentSession

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # import the agent from the project root
load_dotenv(ROOT / ".env")

import polyai
from agent import ReservationAgent
from restaurant import Restaurant

DEFAULT_TURNS = [
    "Hi, can I get a table for four this Friday at 7:30?",
    "8:30 works. It's under Jordan.",
    "No allergies, but it's my mom's birthday.",
    "Also, I have another booking under Rivera. Can you cancel that one?",
    "Yes, cancel it.",
]


async def main(turns: list[str]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("restaurant.json", "bookings.sample.json"):
            shutil.copy(ROOT / "data" / name, Path(tmp) / name)
        restaurant = await asyncio.to_thread(Restaurant, Path(tmp))
        try:
            async with AgentSession(llm=polyai.dialog_rsn_1()) as session:
                await session.start(ReservationAgent(restaurant))
                for text in turns:
                    print(f"\nCALLER: {text}")
                    result = await session.run(user_input=text)
                    for event in result.events:
                        kind = type(event).__name__
                        if kind == "FunctionCallEvent":
                            print(f"  tool > {event.item.name}({event.item.arguments})")
                        elif kind == "FunctionCallOutputEvent":
                            print(f"  tool < {event.item.output}")
                        elif kind == "ChatMessageEvent" and event.item.role == "assistant":
                            print(f"AVA   : {event.item.text_content}")
        finally:
            await polyai.aclose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or DEFAULT_TURNS))
