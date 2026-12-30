"""A worker is a LangChain Deep Agent that fixes one ticket inside its own worktree.

Deep Agents gives it the agent loop and file tools (ls, read_file, edit_file, write_file, glob,
grep). We add one tool, run_tests, and two rules: it can't edit tests, and it can't see anything
outside its own folder, which is why the hidden tests stay hidden."""
from __future__ import annotations

from pathlib import Path

from deepagents import (FilesystemPermission, GeneralPurposeSubagentProfile, HarnessProfile,
                        create_deep_agent, register_harness_profile)
from deepagents.backends import FilesystemBackend
from langchain.agents.middleware import AgentMiddleware
from langchain_core.tools import tool

from config import MAX_AGENT_STEPS
from factory.events import EventLog, ModelUsage
from factory.gate import last_lines, visible_tests

WORKER_PROMPT = """You are a developer on a small Python bookshop codebase: the package is in
/shop and its tests are in /tests. You get one ticket. Fix it completely, then stop.

1. Read the code the ticket is about (start with ls /shop).
2. Make the smallest change in /shop that does everything the ticket asks. Read the ticket
   twice: every sentence in it is a requirement.
3. Call run_tests. The existing tests must still pass. You can't edit or add tests.
4. Finish with one or two sentences: what was wrong and what you changed.

Your change goes through a QA gate with checks you can't see. If it comes back, you get the
symptoms the gate found. Fix those without breaking what already works."""

PLAIN_PROMPT = """You are a developer on a small Python bookshop codebase: the package is in /shop
and its tests are in /tests. Work through every ticket in the backlog you are given, one by one.
Use the file tools to read and edit the code, and run_tests to check your work.
When every ticket is done, finish with one line per ticket saying what you changed."""

# Workers may read anything in their folder, write only inside /shop (no tests, no pytest config,
# no root conftest.py), and never touch .git. The first rule that matches a path wins.
WORKER_PERMISSIONS = [
    FilesystemPermission(operations=["read", "write"], mode="deny", paths=["/.git", "/.git/**"]),
    FilesystemPermission(operations=["write"], mode="allow", paths=["/shop/**"]),
    FilesystemPermission(operations=["write"], mode="deny", paths=["/**"]),
    FilesystemPermission(operations=["read"], mode="allow", paths=["/**"]),
]
# The plain baseline gets Deep Agents' defaults: it can edit anything in the repo except .git.
PLAIN_PERMISSIONS = [
    FilesystemPermission(operations=["read", "write"], mode="deny", paths=["/.git", "/.git/**"]),
    FilesystemPermission(operations=["read", "write"], mode="allow", paths=["/**"]),
]

# One worker, one ticket: no to-do list, no general-purpose sub-agent, no shell.
# Registered under "nebius", the provider name ChatNebius reports to Deep Agents.
register_harness_profile("nebius", HarnessProfile(
    general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
    excluded_tools=frozenset({"execute", "write_todos"}),
))

FILE_TOOLS = {"ls": "path", "read_file": "file_path", "edit_file": "file_path", "write_file": "file_path",
              "glob": "pattern", "grep": "pattern"}


class ToolEvents(AgentMiddleware):
    """Deep Agents middleware: reports every tool call the worker makes."""

    def __init__(self, log: EventLog, **where):
        super().__init__()
        self.log, self.where = log, where

    def wrap_tool_call(self, request, handler):
        call = request.tool_call
        name, args = call["name"], call.get("args") or {}
        target = str(args.get(FILE_TOOLS.get(name, ""), "")) if name in FILE_TOOLS else ""
        self.log.emit("tool", name=name, target=target, **self.where)
        out = handler(request)
        text = str(getattr(out, "content", out))
        if name == "run_tests":
            self.log.emit("tests", passed=text.startswith("PASSED"), summary=text.splitlines()[0][:160],
                          **self.where)
        elif name in ("edit_file", "write_file"):
            denied = "denied" in text.lower() or "not allowed" in text.lower() or "permission" in text.lower()
            self.log.emit("edit", target=target, ok=not denied, note=text[:160], **self.where)
        return out


def make_run_tests(folder: Path):
    @tool
    def run_tests() -> str:
        """Run the codebase's existing test suite (tests/) and return the result."""
        ok, out = visible_tests(folder)
        summary = out.splitlines()[-1] if out else ""
        return f"PASSED: {summary}" if ok else f"FAILED: {summary}\n{last_lines(out, 30)}"
    return run_tests


def build_agent(model, folder: Path, log: EventLog, plain: bool = False, **where):
    return create_deep_agent(
        model=model,
        tools=[make_run_tests(folder)],
        system_prompt=PLAIN_PROMPT if plain else WORKER_PROMPT,
        middleware=[ToolEvents(log, **where)],
        backend=FilesystemBackend(root_dir=folder, virtual_mode=True),
        permissions=PLAIN_PERMISSIONS if plain else WORKER_PERMISSIONS,
        name="plain-agent" if plain else f"worker-{where.get('worker', '')}",
    )


def run_agent(agent, task: str, log: EventLog, run_name: str, **where) -> str:
    """One attempt. Returns the agent's last message."""
    result = agent.invoke(
        {"messages": [{"role": "user", "content": task}]},
        config={"recursion_limit": MAX_AGENT_STEPS, "callbacks": [ModelUsage(log, **where)],
                "run_name": run_name, "tags": ["software-factory"], "metadata": where},
    )
    last = result["messages"][-1]
    return last.content if isinstance(last.content, str) else str(last.content)
