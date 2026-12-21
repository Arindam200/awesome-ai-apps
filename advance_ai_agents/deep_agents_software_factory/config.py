"""Model, prices, paths and the factory's limits."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
DEMO_APP = ROOT / "demo_app"          # the codebase template, copied fresh for every run
HIDDEN_TESTS = ROOT / "hidden_tests"  # the gate's tests: never inside a worker's workspace
RUNS = ROOT / "runs"
load_dotenv(ROOT / ".env")

BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
MODEL = os.getenv("MODEL_ID", "deepseek-ai/DeepSeek-V4.1-Flash-1017")
# USD per 1M tokens (input, cached input, output). Nebius Token Factory list prices for the default model.
PRICE = {"input": float(os.getenv("PRICE_INPUT", 0.30)),
         "cached": float(os.getenv("PRICE_CACHED", 0.006)),
         "output": float(os.getenv("PRICE_OUTPUT", 1.20))}

# DeepSeek V4.1 Flash reasons before every step. Workers check their ideas by running tests,
# so long hidden reasoning mostly adds waiting time. "none" keeps each step quick.
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "none")

WORKERS = int(os.getenv("WORKERS", 3))  # agents working at the same time
MAX_ATTEMPTS = 3                        # gate rejections before a person takes over
MAX_CONFLICTS = 3                       # merge conflicts before a person takes over
MAX_AGENT_STEPS = 80                    # LangGraph recursion limit for one attempt


def cost_usd(inp: int, cached: int, out: int) -> float:
    return ((inp - cached) * PRICE["input"] + cached * PRICE["cached"] + out * PRICE["output"]) / 1_000_000


def api_key() -> str:
    key = os.getenv("NEBIUS_API_KEY", "")
    if not key or key.startswith("your_"):
        raise SystemExit("Set NEBIUS_API_KEY in .env first (copy .env.example to .env).")
    return key


def make_model():
    from langchain_nebius import ChatNebius

    key = api_key()
    extra = {"reasoning_effort": REASONING_EFFORT} if REASONING_EFFORT else {}
    # ChatNebius defaults to Nebius's older endpoint, so pass the Token Factory URL explicitly.
    return ChatNebius(model=MODEL, base_url=BASE_URL, api_key=key, temperature=0,
                      max_tokens=8192, timeout=60, max_retries=3, **extra)
