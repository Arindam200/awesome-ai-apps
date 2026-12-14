"""The builder's hands. Every tool is confined to the workspace folder.

The holdout scenarios live outside the workspace, so the builder has no path to
read them, however it phrases the request. The separation is structural, not a
line in the prompt.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from sandbox import run_python, sync_code

MAX_FILE_BYTES = 200_000

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List every file in your workspace.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file from your workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Path relative to the workspace"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file in your workspace with the full new content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to the workspace, e.g. app.py"},
                    "content": {"type": "string", "description": "The complete file content"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Run your unit tests: python -m unittest discover -s tests",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_app",
            "description": (
                "Play a sequence of commands against your program, in order, in a fresh empty folder: "
                "each entry is what follows `python app.py`, shell-quoted. Data files carry over between "
                "the commands in one call, never between calls."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "commands": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": 'e.g. ["add --name a", "list"]',
                    }
                },
                "required": ["commands"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Call when the spec is fully implemented and your tests pass.",
            "parameters": {
                "type": "object",
                "properties": {"summary": {"type": "string", "description": "What you built, in a few lines"}},
                "required": ["summary"],
            },
        },
    },
]


def parse_unittest(result) -> tuple[int, int]:
    """(tests run, failures + errors) from unittest output."""
    out = result.stderr + result.stdout
    ran = re.search(r"Ran (\d+) tests?", out)
    bad = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", out))
    return (int(ran.group(1)) if ran else 0), bad


def run_unit_tests(workspace: Path, scratch: Path):
    """Run the builder's tests on a fresh copy of the workspace, so test data never lands in it."""
    if scratch.exists():
        shutil.rmtree(scratch)
    sync_code(workspace, scratch)
    return run_python(["-m", "unittest", "discover", "-s", "tests"], scratch, timeout=60)


class Workspace:
    def __init__(self, root: Path, scratch: Path):
        self.root = root.resolve()
        self.scratch = scratch
        self.root.mkdir(parents=True, exist_ok=True)
        self.files_written: set[str] = set()

    def _path(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise ValueError(f"{rel} is outside the workspace")
        if any(part.startswith(".") for part in p.relative_to(self.root).parts):
            raise ValueError("hidden files are not allowed")
        return p

    def list_files(self) -> str:
        files = [
            str(f.relative_to(self.root))
            for f in sorted(self.root.rglob("*"))
            if f.is_file() and "__pycache__" not in f.parts
        ]
        return "\n".join(files) or "(workspace is empty)"

    def read_file(self, path: str) -> str:
        p = self._path(path)
        return p.read_text() if p.is_file() else f"error: {path} does not exist"

    def write_file(self, path: str, content: str) -> str:
        if len(content.encode()) > MAX_FILE_BYTES:
            return "error: file too large"
        p = self._path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        self.files_written.add(path)
        return f"wrote {path} ({len(content.splitlines())} lines)"

    def run_tests(self) -> str:
        r = run_unit_tests(self.root, self.scratch / "tests-run")
        return f"exit code {r.code}\n{r.stderr}\n{r.stdout}".strip()

    def run_app(self, commands: list[str]) -> str:
        import shlex

        play = self.scratch / "play"
        if play.exists():
            shutil.rmtree(play)
        sync_code(self.root, play)
        shutil.rmtree(play / "tests", ignore_errors=True)
        out = []
        for cmd in commands[:20]:
            try:
                argv = shlex.split(cmd)
            except ValueError as e:
                out.append(f"$ python app.py {cmd}\nerror: could not parse: {e}")
                continue
            r = run_python(["app.py", *argv], play)
            out.append(f"$ python app.py {cmd}\nexit code {r.code}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
            if r.timed_out:
                out.append("(stopped here: that command hung, so the rest were not run)")
                break
        return "\n\n".join(out) or 'error: no commands given. Pass {"commands": ["list", ...]}'

    def call(self, name: str, raw_args: str) -> str:
        try:
            args = json.loads(raw_args or "{}")
        except json.JSONDecodeError:
            return "error: arguments were not valid JSON"
        try:
            if name == "list_files":
                return self.list_files()
            if name == "read_file":
                return self.read_file(args["path"])
            if name == "write_file":
                return self.write_file(args["path"], args["content"])
            if name == "run_tests":
                return self.run_tests()
            if name == "run_app":
                cmds = args.get("commands") or args.get("command") or args.get("args") or []
                if isinstance(cmds, str):
                    cmds = [cmds]
                return self.run_app([str(c) for c in cmds])
            return f"error: unknown tool {name}"
        except (KeyError, ValueError, OSError) as e:
            return f"error: {e}"
