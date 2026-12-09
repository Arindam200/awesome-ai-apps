"""30-second check that your PolyAI key works, tool call included. No LiveKit, no mic.

    uv run python scripts/check_polyai.py

It sends one typed message ("a table for 2 tomorrow at 8") to Dialog-RSN-1 over WebSocket,
answers the check_availability tool call it makes, and prints the spoken-style reply.
If it passes, `uv run agent.py console` will work too.
"""

from __future__ import annotations

import asyncio
import json
import os
import ssl
import sys
import time
from pathlib import Path

import aiohttp
import certifi
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

TOOL = {
    "type": "function",
    "name": "check_availability",
    "description": "Check if a table is free.",
    "parameters": {
        "type": "object",
        "properties": {
            "date": {"type": "string", "description": "YYYY-MM-DD"},
            "time": {"type": "string", "description": "24-hour HH:MM"},
            "party_size": {"type": "integer"},
        },
        "required": ["date", "time", "party_size"],
    },
}


async def main() -> int:
    key = os.getenv("POLY_API_KEY")
    if not key:
        print("POLY_API_KEY is not set. Copy .env.example to .env and add your key.")
        return 1
    url = os.getenv("DIALOG_REALTIME_URL", "wss://api.studio.poly.ai/v1").rstrip("/")
    url += "/realtime"

    tls = ssl.create_default_context(cafile=certifi.where())
    tls.set_alpn_protocols(["http/1.1"])  # PolyAI refuses handshakes without ALPN
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=tls)) as http:
        try:
            ws = await http.ws_connect(url, headers={"x-api-key": key}, heartbeat=15)
        except aiohttp.WSServerHandshakeError as exc:
            hint = {
                401: "Wrong key, or a studio.us.poly.ai key (set DIALOG_REALTIME_URL).",
                402: "No balance left on the PolyAI account.",
                403: "Refused at the load balancer.",
                429: "Too many open sessions. Close other agents and retry.",
            }.get(exc.status, "")
            print(f"Connection refused: HTTP {exc.status}. {hint}")
            return 1
        print(f"[1/3] connected to {url}")

        await ws.send_json(
            {
                "type": "session.update",
                "session": {
                    "type": "realtime",
                    "instructions": "You take restaurant bookings. Today is "
                    f"{time.strftime('%A %Y-%m-%d')}. Always check availability first.",
                    "output_modalities": ["text"],
                    "tools": [TOOL],
                },
            }
        )
        await ws.send_json(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "Can I get a table for 2 tomorrow at 8pm?"}
                    ],
                },
            }
        )
        await ws.send_json({"type": "response.create"})
        started, reply, tool_called = time.monotonic(), "", False

        while True:
            remaining = 30 - (time.monotonic() - started)
            try:
                msg = await asyncio.wait_for(ws.receive(), timeout=max(remaining, 0.01))
            except asyncio.TimeoutError:
                print("Timed out after 30 seconds.")
                return 1
            if msg.type != aiohttp.WSMsgType.TEXT:
                if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR):
                    print("Dialog-RSN-1 closed the connection early.")
                    return 1
                continue
            event = json.loads(msg.data)
            kind = event.get("type", "")
            if kind == "error":
                print("Error from Dialog-RSN-1:", json.dumps(event.get("error"), indent=2))
                return 1
            if kind == "response.function_call_arguments.done":
                tool_called = True
                print(f"[2/3] tool call: {event['name']}({event['arguments']})")
                await ws.send_json(
                    {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": event["call_id"],
                            "output": "Yes, a table for 2 is free at 8 PM.",
                        },
                    }
                )
                await ws.send_json({"type": "response.create"})
                reply = ""
            elif kind == "response.output_text.delta":
                reply += event.get("delta", "")
            elif kind == "response.done" and tool_called and reply:
                print(f"[3/3] reply: {reply.strip()}")
                print("\nYour PolyAI key works. Run: uv run agent.py console")
                await ws.close()
                return 0
            elif kind == "response.done" and not tool_called:
                print(f"The model answered without calling the tool: {reply!r}")
                return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
