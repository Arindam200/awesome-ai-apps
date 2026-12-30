"""Build the voice model for the AgentSession.

PolyAI Dialog-RSN-1 hears the caller, decides when they've finished, calls tools and writes
the reply in one model. It speaks the OpenAI Realtime protocol, so LiveKit's own OpenAI plugin
connects to it with just a URL and a key. A PolyAI key (POLY_API_KEY) is required.
"""

from __future__ import annotations

import asyncio
import logging
import os
import ssl
from typing import Any

import aiohttp
import certifi
from livekit.agents import inference, llm
from livekit.plugins import openai

try:  # private LiveKit module, used only by _guard_failed_generations below
    from livekit.agents.llm._realtime import openai as _realtime_impl
except ImportError:
    _realtime_impl = None

logger = logging.getLogger("polyai-sandbox")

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


def _guard_failed_generations() -> None:
    """Recover from a Dialog-RSN-1 reply that fails halfway through.

    Sometimes PolyAI ends a response with "generation_failed" right after starting a tool
    call. That call is left "incomplete" with empty arguments. LiveKit would still run it and
    send back a result for an item PolyAI already dropped, which fails again in a loop until
    LiveKit's tool-step limit sends a tool_choice that PolyAI rejects. Here we skip such calls
    and ask for the reply again (at most twice in a row).
    """
    session_cls = getattr(_realtime_impl, "RealtimeSession", None) if _realtime_impl else None
    if session_cls is None or getattr(session_cls, "_polyai_guarded", False):
        return
    run_call = getattr(session_cls, "_handle_function_call", None)
    on_done = getattr(session_cls, "_handle_response_done", None)
    build_sync = getattr(session_cls, "_create_update_chat_ctx_events", None)
    needed = ("ResponseCreateEvent", "RealtimeResponseCreateParams")
    if None in (run_call, on_done, build_sync) or not all(hasattr(_realtime_impl, n) for n in needed):
        # a newer LiveKit changed its internals: run without the guard
        logger.warning("LiveKit internals changed; the Dialog-RSN-1 failed-reply guard is off")
        return

    def handle_function_call(self, item) -> None:
        if getattr(item, "status", None) == "incomplete" or not (item.arguments or "").strip():
            logger.warning("skipping an incomplete %s call from Dialog-RSN-1", item.name)
            # PolyAI dropped this item, so forget it too: otherwise the next tool result is
            # inserted after it, PolyAI rejects that update and the model never sees the result
            remote = getattr(self, "_remote_chat_ctx", None)
            if remote is not None and item.id and remote.get(item.id):
                remote.delete(item.id)
            # The agent's local chat context still holds a placeholder for this call. Remember
            # the id so a later full-context sync (e.g. after an interruption) can't re-send it.
            if item.id:
                if not hasattr(self, "_polyai_skipped"):
                    self._polyai_skipped = set()
                self._polyai_skipped.add(item.id)
            return
        run_call(self, item)

    def create_update_events(self, chat_ctx):
        skipped = getattr(self, "_polyai_skipped", None)
        if skipped:
            chat_ctx = llm.ChatContext([i for i in chat_ctx.items if i.id not in skipped])
        return build_sync(self, chat_ctx)

    def handle_response_done(self, event) -> None:
        on_done(self, event)
        error = getattr(event.response.status_details, "error", None)
        if getattr(error, "type", None) != "generation_failed":
            if event.response.status == "completed":
                self._polyai_retries = 0
            return
        if getattr(self, "_polyai_retries", 0) >= 2:
            logger.warning("Dialog-RSN-1 could not generate a reply after 2 retries")
            return
        self._polyai_retries = getattr(self, "_polyai_retries", 0) + 1
        logger.warning("Dialog-RSN-1 reply failed, asking again (%d/2)", self._polyai_retries)
        # A plain response.create, not generate_reply(): generate_reply tags the reply as
        # user-initiated, and the AgentSession only plays those through its own awaiting
        # path, so a successful retry would be dropped. An untagged reply is handled like
        # any server-started one: its audio is played and its tool calls run.
        self.send_event(
            _realtime_impl.ResponseCreateEvent(
                type="response.create", response=_realtime_impl.RealtimeResponseCreateParams()
            )
        )

    session_cls._handle_function_call = handle_function_call
    session_cls._handle_response_done = handle_response_done
    session_cls._create_update_chat_ctx_events = create_update_events
    session_cls._polyai_guarded = True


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
    _guard_failed_generations()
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
