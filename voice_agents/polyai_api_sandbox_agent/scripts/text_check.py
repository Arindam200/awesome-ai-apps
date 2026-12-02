"""Drive the real agent with typed turns, no microphone or LiveKit room needed.

Useful for checking prompts and tool calls quickly, and for CI-style smoke tests.

    uv run python scripts/text_check.py
    uv run python scripts/text_check.py "Is checkout fast? Measure it."

It uses the same Agent, instructions and tools as agent.py, with Dialog-RSN-1 in text mode
(text in, text out). Needs POLY_API_KEY.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import AgentSession

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


DEFAULT_TURNS = [
    (
        "Test the checkout endpoint with an expired token and an empty cart, "
        "and tell me the latency."
    ),
    "Now try checkout with the coupon SPRING25.",
    "How fast is product search? Measure it a few times.",
]


async def main(turns: list[str]) -> None:
    sys.path.insert(0, str(ROOT))  # so the script can import the agent from the project root
    import providers
    from agent import ApiTesterAgent
    from providers import build_session_kwargs
    from tester.runner import ApiTester

    tester = ApiTester()
    try:
        llm = build_session_kwargs()["llm"]
        async with AgentSession(llm=llm) as session:
            await session.start(ApiTesterAgent(tester))
            for text in turns:
                print(f"\nYOU   : {text}")
                result = await session.run(user_input=text)
                for event in result.events:
                    kind = type(event).__name__
                    if kind == "FunctionCallEvent":
                        print(f"TOOL  > {event.item.name}({event.item.arguments})")
                    elif kind == "FunctionCallOutputEvent":
                        print("RESULT< " + event.item.output.replace("\n", "\n        "))
                    elif kind == "ChatMessageEvent" and event.item.role == "assistant":
                        print(f"AGENT : {event.item.text_content}")
    finally:  # close the clients even when a turn fails
        await tester.aclose()
        await providers.aclose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or DEFAULT_TURNS))
