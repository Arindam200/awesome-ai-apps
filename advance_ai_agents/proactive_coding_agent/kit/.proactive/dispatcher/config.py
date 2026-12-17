"""Kit-wide settings from .proactive/config.yml, with environment variable overrides."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

KIT_DIR = Path(__file__).resolve().parent.parent  # the .proactive folder
ROUTINES_DIR = KIT_DIR / "routines"
WORKFLOW_FILE = KIT_DIR.parent / ".github" / "workflows" / "proactive-agent.yml"
IN_ACTIONS = os.getenv("GITHUB_ACTIONS") == "true"


def repo_dir() -> Path:
    """Root of the git repo the agent works on (the current directory's repo)."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
        return Path(out)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return Path.cwd()


@dataclass
class Config:
    model: str
    provider_name: str
    prices: dict
    label: str
    branch_prefix: str
    log_branch: str
    timeout_minutes: int
    max_steps: int
    commands: dict[str, list[str]] = field(default_factory=dict)


def load_config() -> Config:
    path = KIT_DIR / "config.yml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    raw = raw or {}
    prices = raw.get("prices_usd_per_1m_tokens") or {}

    def env(name: str, default):
        value = os.environ.get(name)
        return default if value is None else value

    return Config(
        model=env("PROACTIVE_MODEL", raw.get("model", "nebius/moonshotai/Kimi-K3.1-Pro")),
        provider_name=raw.get("provider_name", "Nebius Token Factory"),
        prices={
            "input": float(env("PRICE_INPUT", prices.get("input", 2.00))),
            "cached_input": float(env("PRICE_CACHED", prices.get("cached_input", 0.20))),
            "output": float(env("PRICE_OUTPUT", prices.get("output", 10.00))),
        },
        label=raw.get("label", "proactive-agent"),
        branch_prefix=raw.get("branch_prefix", "proactive/"),
        log_branch=env("PROACTIVE_LOG_BRANCH", raw.get("log_branch", "proactive-log")) or "",
        timeout_minutes=int(raw.get("timeout_minutes", 15)),
        max_steps=int(raw.get("max_steps", 40)),
        commands={k: list(v or []) for k, v in (raw.get("commands") or {}).items()},
    )
