"""Build the voice model for the AgentSession.

PolyAI Dialog-RSN-1 hears the caller, decides when they've finished, calls tools and writes
the reply in one model. It speaks the OpenAI Realtime protocol, so LiveKit's own OpenAI plugin
connects to it with just a URL and a key. A PolyAI key (POLY_API_KEY) is required.
"""

from __future__ import annotations

import asyncio
import os
import ssl
from typing import Any

import aiohttp
import certifi
from livekit.agents import inference
from livekit.plugins import openai

POLY_DEFAULT_URL = "wss://api.studio.poly.ai/v1"  # the plugin appends /realtime

# One LiveKit worker can run several calls in the same process, each on its own event loop.
# Sessions are kept per loop, so ending one call never closes another call's connection.
_sessions: dict[asyncio.AbstractEventLoop, list[aiohttp.ClientSession]] = {}


def _polyai_http_session() -> aiohttp.ClientSession:
    """An HTTP session whose TLS handshake offers ALPN "http/1.1".

    PolyAI's realtime endpoint sits behind a load balancer that refuses WebSocket handshakes
    without it (HTTP 403). Inside a LiveKit job, the OpenAI plugin would otherwise reuse the
    job's shared session, whose TLS context sets no ALPN. Must be called inside a running loop.
    """
    tls = ssl.create_default_context(cafile=certifi.where())
    tls.set_alpn_protocols(["http/1.1"])
    session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=tls))
    _sessions.setdefault(asyncio.get_running_loop(), []).append(session)
    return session


async def aclose() -> None:
    """Close the HTTP sessions this call created (only those on the current event loop)."""
    for session in _sessions.pop(asyncio.get_running_loop(), []):
        await session.close()


def _livekit_tts() -> inference.TTS:
    """LiveKit Inference TTS (billed to your LiveKit Cloud project, no extra key)."""
    model = os.getenv("TTS_MODEL", "cartesia/sonic-3")
    voice = os.getenv("TTS_VOICE")
    return inference.TTS(model, voice=voice) if voice else inference.TTS(model)


def dialog_rsn_1() -> dict[str, Any]:
    """AgentSession arguments for PolyAI Dialog-RSN-1.

    By default Dialog-RSN-1 also voices the reply (PolyAI's API speaks it), so no TTS is needed.
    Set POLY_VOICE_ID to pick a voice (a Cartesia voice id), or POLY_TTS=livekit to stream
    Dialog-RSN-1's text through a separate TTS instead.
    """
    kwargs: dict[str, Any] = {
        "base_url": os.getenv("DIALOG_REALTIME_URL", POLY_DEFAULT_URL),
        "api_key": os.environ["POLY_API_KEY"],
        "model": "dialog-rsn-1",
        "http_session": _polyai_http_session(),
    }
    if os.getenv("POLY_VOICE_ID"):
        kwargs["voice"] = os.environ["POLY_VOICE_ID"]

    if os.getenv("POLY_TTS", "dialog").lower() == "livekit":
        return {
            "llm": openai.realtime.RealtimeModel(**kwargs, modalities=["text"]),
            "tts": _livekit_tts(),
        }
    return {"llm": openai.realtime.RealtimeModel(**kwargs)}


def build_session_kwargs() -> dict[str, Any]:
    """AgentSession arguments. This project runs on PolyAI Dialog-RSN-1 only."""
    if not os.getenv("POLY_API_KEY"):
        raise RuntimeError(
            "POLY_API_KEY is not set. Create a key at https://studio.poly.ai (API Keys tab) "
            "and add it to .env."
        )
    return dialog_rsn_1()
