"""30-second check that your PolyAI key works with Dialog-RSN-1, including a tool call.

    uv run python scripts/check_polyai.py

It talks to the realtime endpoint directly over WebSocket (no LiveKit), using the same
OpenAI Realtime events the LiveKit plugin sends:
  1. connect with POLY_API_KEY
  2. session.update with instructions and one function tool, text output
  3. send a typed user message and ask for a response
  4. answer the tool call and print the model's final reply
If all four steps pass, `uv run agent.py console` will work too.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

TOOL = {
    "type": "function",
    "name": "get_status",
    "description": "Get the HTTP status code of an endpoint.",
    "parameters": {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
}


def step(n: int, text: str) -> None:
    print(f"[{n}/4] {text}", flush=True)


async def main() -> int:
    key = os.getenv("POLY_API_KEY")
    if not key:
        print("POLY_API_KEY is not set. Add it to .env first.")
        return 1
    base = os.getenv("DIALOG_REALTIME_URL", "wss://api.studio.poly.ai/v1").rstrip("/")
    url = f"{base}/realtime"

    async with aiohttp.ClientSession() as http:
        try:
            ws = await http.ws_connect(
                url, headers={"Authorization": f"Bearer {key}"}, heartbeat=15
            )
        except aiohttp.WSServerHandshakeError as exc:
            hint = {
                401: "wrong key, or the key belongs to another region "
                "(studio.us.poly.ai keys need DIALOG_REALTIME_URL=wss://api.us.poly.ai/v1)",
                402: "no balance left on the account",
                429: "too many open sessions",
            }.get(exc.status, "")
            print(f"Connection refused: HTTP {exc.status}. {hint}")
            return 1
        step(1, f"connected to {url}")

        await ws.send_json(
            {
                "type": "session.update",
                "session": {
                    "type": "realtime",
                    "instructions": "You help test APIs. Use get_status when asked about an endpoint.",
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
                        {"type": "input_text", "text": "What status does /api/health return?"}
                    ],
                },
            }
        )
        await ws.send_json({"type": "response.create"})
        started, reply, tool_called = time.monotonic(), "", False

        while True:
            # The deadline holds even when the server goes quiet.
            remaining = 30 - (time.monotonic() - started)
            try:
                msg = await asyncio.wait_for(ws.receive(), timeout=max(remaining, 0.01))
            except asyncio.TimeoutError:
                print("Timed out after 30s without a full tool round trip.")
                return 1
            if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                print("Dialog-RSN-1 closed the connection before the check finished.")
                return 1
            if msg.type == aiohttp.WSMsgType.ERROR:
                print(f"Connection error: {ws.exception()}")
                return 1
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            event = json.loads(msg.data)
            kind = event.get("type", "")
            if kind == "session.updated":
                step(2, f"session ready, model {event['session'].get('model', '?')}")
            elif kind == "error":
                print("Error from Dialog-RSN-1:", json.dumps(event.get("error"), indent=2))
                return 1
            elif kind == "response.function_call_arguments.done":
                tool_called = True
                step(
                    3,
                    f"tool call: {event['name']}({event['arguments']}) after "
                    f"{time.monotonic() - started:.2f}s",
                )
                await ws.send_json(
                    {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": event["call_id"],
                            "output": json.dumps({"status": 200, "latency_ms": 42}),
                        },
                    }
                )
                await ws.send_json({"type": "response.create"})
                reply = ""  # step 4 must be the reply to the tool's result, not earlier text
            elif kind == "response.output_text.delta":
                reply += event.get("delta", "")
            elif kind == "response.done" and tool_called and reply:
                step(4, f"reply: {reply.strip()}")
                print("\nDialog-RSN-1 is working, tool calls included. You can run the agent now.")
                await ws.close()
                return 0
            elif kind == "response.done" and not tool_called:
                status = event.get("response", {}).get("status")
                print(f"Response finished ({status}) without calling the tool. Reply: {reply!r}")
                return 1
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
