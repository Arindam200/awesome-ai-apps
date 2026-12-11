"""Connect Pipecat to PolyAI Dialog-RSN-1.

Dialog-RSN-1 speaks the OpenAI Realtime protocol, so Pipecat's own OpenAIRealtimeLLMService
works with a different URL, key and model name. One extra step is needed: see ALPN below.
"""

from __future__ import annotations

import os
import ssl

import certifi
import pipecat.services.openai.realtime.llm as realtime_llm
from pipecat.services.openai.realtime.events import SessionProperties
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService

DIALOG_REALTIME_URL = "wss://api.studio.poly.ai/v1/realtime"

# ALPN: PolyAI's load balancer refuses WebSocket handshakes that don't offer ALPN "http/1.1"
# (you get HTTP 403). Pipecat opens the connection itself and has no option for TLS
# settings, so we wrap the function it calls and add an SSL context that offers ALPN.
TLS = ssl.create_default_context(cafile=certifi.where())
TLS.set_alpn_protocols(["http/1.1"])

_pipecat_connect = realtime_llm.websocket_connect


def _connect_with_alpn(uri: str, **kwargs):
    if uri.startswith("wss://"):
        kwargs.setdefault("ssl", TLS)
    return _pipecat_connect(uri, **kwargs)


realtime_llm.websocket_connect = _connect_with_alpn


def dialog_rsn_1(instructions: str, session: SessionProperties) -> OpenAIRealtimeLLMService:
    """Pipecat's OpenAI Realtime service, pointed at Dialog-RSN-1."""
    api_key = os.getenv("POLY_API_KEY")
    if not api_key:
        raise RuntimeError(
            "POLY_API_KEY is not set. Create a key at https://studio.poly.ai "
            "(API Keys tab) and add it to .env."
        )
    return OpenAIRealtimeLLMService(
        api_key=api_key,
        base_url=os.getenv("DIALOG_REALTIME_URL", DIALOG_REALTIME_URL),  # no query string
        settings=OpenAIRealtimeLLMService.Settings(
            model="dialog-rsn-1",
            system_instruction=instructions,
            session_properties=session,
        ),
    )
