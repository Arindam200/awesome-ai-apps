"""Everything the factory does becomes an event. The terminal, the browser and replays all read them."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler

from config import cost_usd


class EventLog:
    def __init__(self, path: Path | None = None):
        self.lock = threading.Lock()
        # Usage totals are cumulative, so they must be published in the order they were added.
        # A separate lock covers "add, then publish" as one step (emit takes self.lock on its own).
        self.usage_lock = threading.Lock()
        self.t0 = time.perf_counter()
        self.path = path
        self.listeners: list = []
        self.tokens = {"input": 0, "cached": 0, "output": 0}
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")

    def elapsed(self) -> float:
        return round(time.perf_counter() - self.t0, 2)

    def emit(self, type: str, **data) -> dict:
        with self.lock:
            event = {"t": self.elapsed(), "type": type, **data}
            if self.path:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(event, ensure_ascii=False) + "\n")
            listeners = list(self.listeners)
        for listener in listeners:
            listener(event)
        return event

    def add_usage(self, inp: int, cached: int, out: int, **where) -> None:
        with self.usage_lock:
            with self.lock:
                self.tokens["input"] += inp
                self.tokens["cached"] += cached
                self.tokens["output"] += out
                totals = dict(self.tokens)
            self.emit("usage", input=inp, cached=cached, output=out,
                      total_tokens=totals["input"] + totals["output"],
                      cost=round(cost_usd(totals["input"], totals["cached"], totals["output"]), 5), **where)

    def cost(self) -> float:
        return round(cost_usd(self.tokens["input"], self.tokens["cached"], self.tokens["output"]), 5)


class ModelUsage(BaseCallbackHandler):
    """LangChain callback: counts tokens and passes on what the model says between tool calls."""

    def __init__(self, log: EventLog, **where):
        self.log, self.where = log, where

    def on_llm_end(self, response, **kw):
        for gens in response.generations:
            for g in gens:
                msg = getattr(g, "message", None)
                if msg is None:
                    continue
                usage = getattr(msg, "usage_metadata", None) or {}
                if usage:
                    cached = (usage.get("input_token_details") or {}).get("cache_read", 0) or 0
                    self.log.add_usage(usage.get("input_tokens", 0), cached, usage.get("output_tokens", 0),
                                       **self.where)
                text = msg.content if isinstance(msg.content, str) else ""
                if text.strip():
                    self.log.emit("think", text=text.strip()[:600], **self.where)
