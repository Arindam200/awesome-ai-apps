"""The model stylesheet: which Token Factory model works at which station, and what it costs.

StrongDM's Attractor spec gives every pipeline a "model stylesheet" so each node
can run on a different model. This is the same idea as a plain dict. Every call
goes through `complete()`, which records tokens and cost in the ledger, so the
factory can show what each station spent.
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import asdict, dataclass
from functools import lru_cache

import httpx
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
CATALOG_URL = "https://tokenfactory.nebius.com/api/public/models_info"

# One model per station. Override any of them in .env.
STYLESHEET: dict[str, str] = {
    # One careful call. A vague spec makes every later station worse, so use the strongest reasoner.
    "spec": os.getenv("SPEC_MODEL", "moonshotai/Kimi-K3.1-Pro"),
    # Writes the hidden scenarios. A different lab from the builder, so it doesn't share its blind spots.
    "scenarios": os.getenv("SCENARIO_MODEL", "zai-org/GLM-5.3"),
    # The agent loop: dozens of tool calls that resend the whole history, so speed and cached-input price matter.
    "build": os.getenv("BUILD_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash-1017"),
    # Many short, parallel calls with the same spec as prefix. Cheap and fast.
    "judge": os.getenv("JUDGE_MODEL", "zai-org/GLM-5.3-Flash"),
}

# How long each station's model may think before answering. Thinking models need a leash:
# left unbounded, Kimi spent a 16k-token budget reasoning about the spec and returned nothing
# (at "low" it writes a ~230-line spec in about 45 s), and DeepSeek V4.1 Flash reasoned through
# 16k tokens at "low" and "minimal". The builder thinks by running code, so it gets "none".
REASONING: dict[str, str] = {
    "spec": os.getenv("SPEC_REASONING", "low"),
    "scenarios": os.getenv("SCENARIO_REASONING", "low"),
    "build": os.getenv("BUILD_REASONING", "none"),
    "judge": os.getenv("JUDGE_REASONING", "medium"),
}

LABELS = {
    "moonshotai/Kimi-K3.1-Pro": "Kimi K3.1 Pro",
    "zai-org/GLM-5.3": "GLM-5.3",
    "zai-org/GLM-5.3-Flash": "GLM-5.3 Flash",
    "deepseek-ai/DeepSeek-V4.1-Flash-1017": "DeepSeek V4.1 Flash",
    "MiniMaxAI/MiniMax-M3": "MiniMax M3",
    "nvidia/Nemotron-3_5-Lightning": "Nemotron 3.5 Lightning",
    "Qwen/Qwen3.8-27B": "Qwen3.8 27B",
}

# USD per 1M tokens: (input, cached input, output). Token Factory list prices on 2026-11-17.
# Only used when the live catalog can't be reached.
FALLBACK_PRICES = {
    "moonshotai/Kimi-K3.1-Pro": (2.00, 0.20, 10.00),
    "zai-org/GLM-5.3": (1.40, 0.26, 4.40),
    "zai-org/GLM-5.3-Flash": (0.15, 0.03, 0.50),
    "deepseek-ai/DeepSeek-V4.1-Flash-1017": (0.30, 0.006, 1.20),
    "MiniMaxAI/MiniMax-M3": (0.30, 0.06, 1.20),
    "nvidia/Nemotron-3_5-Lightning": (0.06, 0.03, 0.24),
    "Qwen/Qwen3.8-27B": (0.45, 0.10, 3.00),
}


def label(model_id: str) -> str:
    return LABELS.get(model_id, model_id.split("/")[-1])


@lru_cache(maxsize=1)
def client() -> OpenAI:
    key = os.getenv("NEBIUS_API_KEY")
    if not key:
        raise RuntimeError("NEBIUS_API_KEY is not set. Copy .env.example to .env and add your key.")
    # No station call should take more than about 70 s. A request that runs much longer has stalled,
    # so fail it and retry rather than wait out a five-minute default.
    return OpenAI(base_url=BASE_URL, api_key=key, timeout=150, max_retries=2)


@lru_cache(maxsize=1)
def prices() -> dict[str, tuple[float, float, float]]:
    """Live (input, cached input, output) prices per 1M tokens from the public catalog."""
    try:
        r = httpx.get(CATALOG_URL, timeout=15)
        r.raise_for_status()
        out = {}
        for model in r.json():
            for f in model.get("flavors", []):
                p_in = float(f.get("input_price_per_million_tokens") or 0)
                p_cached = float(f.get("input_cached_price_per_million_tokens") or p_in)
                p_out = float(f.get("output_price_per_million_tokens") or 0)
                out[f["model_id"]] = (p_in, p_cached, p_out)
        return out
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {}


def price(model: str) -> tuple[float, float, float]:
    return prices().get(model) or FALLBACK_PRICES.get(model, (0.0, 0.0, 0.0))


@dataclass
class Call:
    station: str
    model: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost: float


class Ledger:
    """Every model call the factory makes, with its cost. Thread-safe: the judge runs in parallel."""

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self._lock = threading.Lock()

    def record(self, station: str, model: str, usage) -> Call:
        prompt = getattr(usage, "prompt_tokens", 0) or 0
        completion = getattr(usage, "completion_tokens", 0) or 0
        details = getattr(usage, "prompt_tokens_details", None)
        cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
        p_in, p_cached, p_out = price(model)
        cost = ((prompt - cached) * p_in + cached * p_cached + completion * p_out) / 1e6
        call = Call(station, model, prompt, cached, completion, cost)
        with self._lock:
            self.calls.append(call)
        return call

    def reset(self) -> None:
        with self._lock:
            self.calls.clear()

    def total(self, station: str | None = None) -> float:
        return sum(c.cost for c in self.calls if station is None or c.station == station)

    def by_station(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for c in self.calls:
            row = out.setdefault(
                c.station, {"model": c.model, "calls": 0, "input": 0, "cached": 0, "output": 0, "cost": 0.0}
            )
            row["calls"] += 1
            row["input"] += c.input_tokens
            row["cached"] += c.cached_tokens
            row["output"] += c.output_tokens
            row["cost"] += c.cost
        return out

    def to_json(self) -> list[dict]:
        return [asdict(c) for c in self.calls]


LEDGER = Ledger()

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class EmptyReply(RuntimeError):
    """The model stopped without content: usually it spent max_tokens reasoning."""


def complete(
    station: str,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 16000,
    allow_truncated: bool = False,
    reasoning: str | None = None,
):
    """One chat completion on the station's model. Returns the assistant message.

    With allow_truncated, a reply cut off by max_tokens comes back as None instead of a half-written message.
    """
    model = STYLESHEET[station]
    kwargs: dict = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    effort = reasoning or REASONING.get(station)
    if effort:
        kwargs["reasoning_effort"] = effort
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = client().chat.completions.create(**kwargs)
    LEDGER.record(station, model, resp.usage)
    choice = resp.choices[0]
    msg = choice.message
    if msg.content:
        msg.content = _THINK.sub("", msg.content).strip()
    if choice.finish_reason == "length" and allow_truncated:
        return None  # the caller handles a cut-off reply itself
    if not msg.content and not msg.tool_calls:
        raise EmptyReply(
            f"{label(model)} returned no content at the {station} station "
            f"(finish_reason={choice.finish_reason}, {resp.usage.completion_tokens} output tokens). "
            f"Lower its reasoning effort or raise max_tokens."
        )
    return msg


def parse_json(text: str) -> dict:
    """Parse a JSON object from a model reply, tolerating code fences and stray prose."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start : end + 1])
