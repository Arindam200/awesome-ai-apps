"""What an interview should produce, and a fallback that writes it after the call.

The interviewer normally fills in INSIGHTS_FIELDS itself, live, by calling the
`wrap_up_interview` tool before it says goodbye. If the participant hangs up first, the
fallback sends the transcript to Dialog-RSN-1 in text mode and asks for the same tool call.
PolyAI does both jobs, so there's no second model or key.

Run it by hand to (re)write the insights for any saved call:

    uv run insights.py calls/2026-12-09_14-32-05
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

from polyai import DIALOG_REALTIME_URL, TLS
from recorder import write_insights

load_dotenv(Path(__file__).parent / ".env")

TOOL_NAME = "wrap_up_interview"
TOOL_DESCRIPTION = (
    "Save what you learned in this interview. Call it once, at the end, before saying goodbye."
)
_TEXT_LIST = {"type": "array", "items": {"type": "string"}}
INSIGHTS_FIELDS: dict[str, dict] = {
    "summary": {
        "type": "string",
        "description": "Two or three sentences: who they are and what they told you.",
    },
    "tools_they_use": {**_TEXT_LIST, "description": "Products and tools they mentioned."},
    "pain_points": {
        **_TEXT_LIST,
        "description": "Specific problems, each in their own words where possible.",
    },
    "wishes": {**_TEXT_LIST, "description": "What they'd change or want built."},
    "best_quote": {
        "type": "string",
        "description": "The single most telling sentence they said, word for word.",
    },
    "sentiment": {
        "type": "string",
        "enum": ["positive", "neutral", "mixed", "negative"],
        "description": "Their overall feeling about the topic.",
    },
    "how_they_sounded": {
        "type": "string",
        "description": "One line on their tone of voice: energy, hesitation, frustration.",
    },
    "follow_up": {
        "type": "string",
        "description": "One thing worth asking them next time.",
    },
}
REQUIRED = ["summary", "pain_points", "best_quote", "sentiment"]

SUMMARY_PROMPT = """\
You are a user researcher. Below is the transcript of a user interview that ended before
the interviewer could wrap up. Read it, then call wrap_up_interview with what was learned.
Rules:
- Every item must be something the participant actually said. Never infer, combine or add.
- Only name a product in a pain point if the participant named it for that point.
- Leave a list empty rather than guessing.
- You only have text, so how_they_sounded must be exactly "unknown (transcript only)"."""


async def summarize_transcript(transcript: str, timeout: float = 60) -> dict:
    """Ask Dialog-RSN-1 (text in, text out) to turn a transcript into insights."""
    url = os.getenv("DIALOG_REALTIME_URL", DIALOG_REALTIME_URL)
    tool = {
        "type": "function",
        "name": TOOL_NAME,
        "description": TOOL_DESCRIPTION,
        "parameters": {"type": "object", "properties": INSIGHTS_FIELDS, "required": REQUIRED},
    }
    events = [
        {
            "type": "session.update",
            "session": {
                "type": "realtime",
                "instructions": SUMMARY_PROMPT,
                "output_modalities": ["text"],  # text in, text out: no audio needed
                "tools": [tool],
            },
        },
        {
            "type": "conversation.item.create",
            "item": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": transcript}],
            },
        },
        {"type": "response.create"},
    ]
    headers = {"Authorization": f"Bearer {os.environ['POLY_API_KEY']}"}
    async with (
        aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=TLS)) as http,
        http.ws_connect(url, headers=headers) as ws,
        asyncio.timeout(timeout),
    ):
        for event in events:
            await ws.send_json(event)
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                break
            event = json.loads(msg.data)
            if event.get("type") == "error":
                raise RuntimeError(f"Dialog-RSN-1: {event.get('error')}")
            if event.get("type") == "response.function_call_arguments.done":
                return json.loads(event["arguments"])
            if event.get("type") == "response.done":
                raise RuntimeError("Dialog-RSN-1 answered without calling the tool.")
    raise RuntimeError("The connection closed before the summary arrived.")


async def _main(folder: Path) -> None:
    transcript = (folder / "transcript.md").read_text(encoding="utf-8")
    insights = await summarize_transcript(transcript)
    path = write_insights(folder, insights, source="transcript (after the call)")
    print(json.dumps(insights, indent=2, ensure_ascii=False))
    print(f"\nSaved {path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: uv run insights.py calls/<call folder>")
    asyncio.run(_main(Path(sys.argv[1])))
