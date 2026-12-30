"""Run one routine headless with OpenCode and read back what happened.

- The prompt goes in through stdin (no command-line length limits).
- `opencode run --format json` prints one JSON event per line; we take the session id from it.
- `opencode export <session>` gives the full session with token counts per step.
- OpenCode exits with 0 even when the model call fails, so errors are read from the events.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import stop
from .config import KIT_DIR

AGENT_NAME = "proactive"

# OpenCode only takes its settings from the kit's config (OPENCODE_CONFIG). It ignores the project's
# opencode.json / .opencode/ (which could otherwise override the routine's permissions), external
# plugins and skills, and Claude Code files. Checked in OpenCode 1.4.0: with a planted opencode.json
# that allows every command, the kit's rules still apply.
LOCKDOWN_ENV = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_PURE": "1",
    "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_AUTOUPDATE": "1",
    "OPENCODE_DISABLE_SHARE": "1",
}
RESULT_RE = re.compile(r"<proactive-result>\s*(.*?)\s*</proactive-result>", re.S)
RESULTS = {"acted", "quiet", "failed"}


class AgentError(Exception):
    def __init__(self, message: str, tokens: dict | None = None, transcript: str = ""):
        super().__init__(message)
        self.tokens = tokens or {"input": 0, "cached": 0, "output": 0}
        self.transcript = transcript


@dataclass
class AgentOutcome:
    result: str
    summary: str
    details: str = ""
    outputs: list[dict] = field(default_factory=list)
    tokens: dict = field(default_factory=lambda: {"input": 0, "cached": 0, "output": 0})
    session_id: str = ""


def opencode_bin() -> str:
    path = shutil.which("opencode")
    if not path:
        raise AgentError("OpenCode is not installed (npm install -g opencode-ai)")
    return path


def write_config(model: str, permission: dict, max_steps: int, directory: Path) -> Path:
    """opencode.json from the kit + a 'proactive' agent with this routine's limits."""
    config = json.loads((KIT_DIR / "opencode.json").read_text(encoding="utf-8"))
    config["model"] = model
    config["autoupdate"] = False
    config["share"] = "disabled"
    config.setdefault("agent", {})[AGENT_NAME] = {
        "description": "Proactive routine running unattended in CI",
        "mode": "primary",
        "steps": max_steps,
        "permission": permission,
    }
    path = directory / "opencode.json"
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return path


class Terminated(AgentError):
    """The job was stopped from outside (cancelled or out of time) while a routine was running."""


def describe_event(event: dict) -> str | None:
    """One log line per finished agent step, so the Actions log shows what the agent did."""
    if event.get("type") == "error":
        error = event.get("error") or {}
        return f"    ✗ error: {(error.get('data') or {}).get('message') or error.get('name')}"
    part = event.get("part") or {}
    if part.get("type") != "tool":
        return None
    state = part.get("state") or {}
    if state.get("status") not in ("completed", "error"):
        return None
    args = state.get("input") or {}
    target = args.get("command") or args.get("filePath") or args.get("pattern") or args.get("path") or ""
    line = f"    · {part.get('tool')}: {str(target).splitlines()[0][:160] if target else ''}"
    if state.get("status") == "error":
        line += f"  ✗ {str(state.get('error', '')).strip()[:200]}"
    return line


def _run(cmd: list[str], prompt: str, env: dict, cwd: Path, timeout_s: int) -> tuple[str, bool]:
    """Run OpenCode, print each step as it happens, kill the process tree on timeout or stop.

    Returns (stdout, timed_out). If a stop comes in, the process is killed and the caller checks
    `stop.requested()`.
    """
    # Own process group (so a timeout kills everything it started); unblock the stop signals we block.
    kwargs: dict = {"start_new_session": True, "preexec_fn": stop.child_preexec} if os.name == "posix" else {}
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=cwd, env=env, text=True, encoding="utf-8", errors="replace", bufsize=1, **kwargs,
    )
    stop.set_child(proc)  # kills it at once if a stop already came in
    out_lines: list[str] = []
    err_lines: list[str] = []

    def read_stdout():
        for line in proc.stdout:
            out_lines.append(line)
            try:
                message = describe_event(json.loads(line))
            except ValueError:
                continue
            if message:
                print(message, flush=True)

    def read_stderr():
        for line in proc.stderr:
            err_lines.append(line)

    readers = [threading.Thread(target=read_stdout, daemon=True), threading.Thread(target=read_stderr, daemon=True)]
    for t in readers:
        t.start()
    try:
        proc.stdin.write(prompt)
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass

    timed_out = False
    try:
        proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        stop.kill_tree(proc)
        proc.wait()
        timed_out = True
    finally:
        stop.set_child(None)
        # OpenCode can leave background processes behind. Left running, they keep the job open
        # ("Cleaning up orphan processes") and block the next run.
        stop.kill_tree(proc)
        stop.kill_leftovers()
    for t in readers:
        t.join(timeout=5)
    err = "".join(err_lines).strip()
    if err:
        print(err[-2000:], flush=True)
    return "".join(out_lines), timed_out


def _parse_events(stdout: str) -> tuple[str, list[str], list[str], dict]:
    """(session id, error messages, texts, tokens) from the JSON event stream."""
    session_id, errors, texts = "", [], []
    tokens = {"input": 0, "cached": 0, "output": 0}
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        session_id = session_id or event.get("sessionID", "")
        if event.get("type") == "error":
            error = event.get("error") or {}
            errors.append((error.get("data") or {}).get("message") or error.get("name") or "unknown error")
        part = event.get("part") or {}
        if part.get("type") == "text" and part.get("text"):
            texts.append(part["text"])
        if part.get("type") == "step-finish" and part.get("tokens"):
            _add_tokens(tokens, part["tokens"])
    return session_id, errors, texts, tokens


def _add_tokens(total: dict, t: dict) -> None:
    cache = t.get("cache") or {}
    # OpenCode reports cached input separately from `input`; we count all of it as input.
    total["input"] += (t.get("input") or 0) + (cache.get("read") or 0) + (cache.get("write") or 0)
    total["cached"] += cache.get("read") or 0
    total["output"] += (t.get("output") or 0) + (t.get("reasoning") or 0)


def _export(binary: str, session_id: str, env: dict, cwd: Path) -> tuple[list[str], dict] | None:
    """Texts and token totals from `opencode export`. None if it fails."""
    try:
        out = subprocess.run(
            [binary, "export", session_id], capture_output=True, text=True, encoding="utf-8",
            errors="replace", env=env, cwd=cwd, timeout=60,
            **({"preexec_fn": stop.child_preexec} if os.name == "posix" else {}),
        ).stdout
        data = json.loads(out[out.index("{"):])
    except (subprocess.SubprocessError, ValueError, OSError):
        return None
    texts, tokens = [], {"input": 0, "cached": 0, "output": 0}
    for message in data.get("messages") or []:
        info = message.get("info") or {}
        if info.get("role") != "assistant":
            continue
        if info.get("tokens"):
            _add_tokens(tokens, info["tokens"])
        texts += [p["text"] for p in message.get("parts") or [] if p.get("type") == "text" and p.get("text")]
    return texts, tokens


def parse_result(texts: list[str]) -> dict | None:
    """The last <proactive-result> JSON block the agent wrote."""
    blocks = RESULT_RE.findall("\n".join(texts))
    if not blocks:
        return None
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", blocks[-1].strip())
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or data.get("result") not in RESULTS:
        return None
    outputs = []
    for item in data.get("outputs") or []:
        if isinstance(item, dict) and str(item.get("url", "")).startswith("https://"):
            outputs.append({"kind": str(item.get("kind", "link")), "title": str(item.get("title", "")),
                            "url": item["url"]})
    data["outputs"] = outputs
    return data


def run_agent(prompt: str, model: str, permission: dict, max_steps: int, timeout_minutes: int,
              cwd: Path, extra_env: dict[str, str] | None = None) -> AgentOutcome:
    if stop.requested():
        raise Terminated(stop.message())
    binary = opencode_bin()
    with tempfile.TemporaryDirectory(prefix="proactive-") as tmp:
        config_path = write_config(model, permission, max_steps, Path(tmp))
        env = {**os.environ, **(extra_env or {}), **LOCKDOWN_ENV, "OPENCODE_CONFIG": str(config_path)}
        cmd = [binary, "run", "--format", "json", "--agent", AGENT_NAME, "--model", model]
        stdout, timed_out = _run(cmd, prompt, env, cwd, timeout_minutes * 60)

        session_id, errors, texts, tokens = _parse_events(stdout)
        exported = _export(binary, session_id, env, cwd) if session_id and not stop.requested() else None
        if exported:
            texts, tokens = exported[0] or texts, exported[1]

    transcript = "\n".join(texts)[-4000:]
    result = parse_result(texts)
    if result is None and stop.requested():  # killed before it could report; a finished report still counts
        raise Terminated(stop.message(), tokens, transcript)
    if timed_out:
        raise AgentError(f"Timed out after {timeout_minutes} min", tokens, transcript)
    if errors and not texts:
        raise AgentError(errors[-1], tokens, transcript)

    if result is None:
        reason = errors[-1] if errors else "The agent finished without a <proactive-result> report"
        raise AgentError(reason, tokens, transcript)
    return AgentOutcome(
        result=result["result"],
        summary=str(result.get("summary", "")).strip(),
        details=str(result.get("details", "")).strip(),
        outputs=result["outputs"],
        tokens=tokens,
        session_id=session_id,
    )
