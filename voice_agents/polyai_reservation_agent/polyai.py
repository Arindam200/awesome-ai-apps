"""Connect LiveKit to PolyAI Dialog-RSN-1.

Dialog-RSN-1 hears the caller, decides when they've finished, calls tools and speaks the
reply, all in one model. It speaks the OpenAI Realtime protocol, so LiveKit's OpenAI plugin
connects to it with a URL and a key. Nothing else is needed: no separate STT, LLM or TTS.
"""

from __future__ import annotations

import asyncio
import os
import ssl

import aiohttp
import certifi
from livekit.plugins import openai

POLY_REALTIME_URL = "wss://api.studio.poly.ai/v1"  # the plugin adds /realtime

# One LiveKit worker can run several calls in one process, each on its own event loop.
# Sessions are tracked per loop, so ending one call never closes another call's connection.
_sessions: dict[asyncio.AbstractEventLoop, list[aiohttp.ClientSession]] = {}

# PolyAI's load balancer refuses WebSocket handshakes that don't offer ALPN (HTTP 403).
# Built once at import: loading certificates takes ~0.4 s and would stall a live call.
_TLS = ssl.create_default_context(cafile=certifi.where())
_TLS.set_alpn_protocols(["http/1.1"])


def _http_session() -> aiohttp.ClientSession:
    """An HTTP session whose TLS handshake offers ALPN "http/1.1".

    Inside a LiveKit job, the OpenAI plugin would otherwise reuse a shared session that sets
    no ALPN, so we hand it this one. Must be called inside a running event loop.
    """
    session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=_TLS))
    _sessions.setdefault(asyncio.get_running_loop(), []).append(session)
    return session


async def aclose() -> None:
    """Close the HTTP sessions this call opened."""
    for session in _sessions.pop(asyncio.get_running_loop(), []):
        await session.close()


def dialog_rsn_1() -> openai.realtime.RealtimeModel:
    """The Dialog-RSN-1 realtime model, ready to pass to AgentSession(llm=...)."""
    api_key = os.getenv("POLY_API_KEY")
    if not api_key:
        raise RuntimeError(
            "POLY_API_KEY is not set. Create a key at https://studio.poly.ai "
            "(API Keys tab) and add it to .env."
        )

    options: dict = {
        "base_url": os.getenv("DIALOG_REALTIME_URL", POLY_REALTIME_URL),
        "api_key": api_key,
        "model": "dialog-rsn-1",
        "http_session": _http_session(),
    }
    if voice := os.getenv("POLY_VOICE_ID"):
        options["voice"] = voice
    return openai.realtime.RealtimeModel(**options)
