"""Kit-wide settings from .proactive/config.yml, with environment variable overrides."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# The .proactive folder this code runs from. In GitHub Actions that's a read-only copy outside the
# workspace (see the workflow), so nothing the agent or the project's code does can change it.
KIT_DIR = Path(__file__).resolve().parent.parent
ROUTINES_DIR = KIT_DIR / "routines"
TOOLS_DIR = KIT_DIR / "tools"
WORKFLOW_NAME = "proactive-agent.yml"
IN_ACTIONS = os.getenv("GITHUB_ACTIONS") == "true"
PREFIX_RE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*/$")


class ConfigError(Exception):
    pass


def repo_dir() -> Path:
    """Root of the git repo the agent works on (the current directory's repo)."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
        return Path(out)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return Path.cwd()


def workflow_file() -> Path:
    """The kit's workflow: next to .proactive (this repo's layout), or in the repo being worked on."""
    beside = KIT_DIR.parent / ".github" / "workflows" / WORKFLOW_NAME
    return beside if beside.exists() else repo_dir() / ".github" / "workflows" / WORKFLOW_NAME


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
    tests_image: str = "python:3.12-slim"
    tests_setup: str = ""
    tests_timeout: int = 600


def load_config() -> Config:
    path = KIT_DIR / "config.yml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    raw = raw or {}
    prices = raw.get("prices_usd_per_1m_tokens") or {}
    tests = raw.get("tests") or {}

    def env(name: str, default):
        value = os.environ.get(name)
        return default if value is None else value

    prefix = str(raw.get("branch_prefix", "proactive/"))
    if not PREFIX_RE.match(prefix):
        raise ConfigError(
            f"config.yml: branch_prefix {prefix!r} must be a folder-like name ending in '/', e.g. 'proactive/'. "
            "Without the '/', a prefix like 'm' would also match 'main'."
        )

    return Config(
        model=env("PROACTIVE_MODEL", raw.get("model", "nebius/moonshotai/Kimi-K3.1-Pro")),
        provider_name=raw.get("provider_name", "Nebius Token Factory"),
        prices={
            "input": float(env("PRICE_INPUT", prices.get("input", 2.00))),
            "cached_input": float(env("PRICE_CACHED", prices.get("cached_input", 0.20))),
            "output": float(env("PRICE_OUTPUT", prices.get("output", 10.00))),
        },
        label=raw.get("label", "proactive-agent"),
        branch_prefix=prefix,
        log_branch=env("PROACTIVE_LOG_BRANCH", raw.get("log_branch", "proactive-log")) or "",
        timeout_minutes=int(raw.get("timeout_minutes", 15)),
        max_steps=int(raw.get("max_steps", 40)),
        commands={k: list(v or []) for k, v in (raw.get("commands") or {}).items()},
        tests_image=str(tests.get("image") or "python:3.12-slim"),
        tests_setup=str(tests.get("setup") or ""),
        tests_timeout=int(tests.get("timeout_seconds", 600)),
    )
