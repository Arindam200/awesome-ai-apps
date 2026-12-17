"""Graceful stop: what happens when the job is cancelled or runs out of time.

GitHub Actions stops a job by sending SIGINT, then SIGTERM, then killing it a few seconds later.
Nothing here raises in the middle of whatever line happens to be running (that used to crash the
record save half-way). A stop only:

1. remembers that a stop was requested, and who sent it,
2. kills the running OpenCode process tree, if any (registered with `set_child`),

and the normal code paths take it from there: the current routine is recorded as failed, its
record is still saved (network calls switch to short timeouts), and no further routine starts.

On Linux (the GitHub runner) the signal is received with `sigwaitinfo` in a small thread, which
also tells us which process sent it. That goes into the log and the run record, so an unexpected
stop names its cause. Elsewhere a normal signal handler is used.

Locally, pressing Ctrl+C a second time quits immediately.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading

_state: dict = {"signal": None, "sender": "", "child": None}
_SIGNALS = {getattr(signal, n) for n in ("SIGTERM", "SIGINT") if hasattr(signal, n)}
_WATCHER = sys.platform.startswith("linux") and hasattr(signal, "sigwaitinfo")


def requested() -> int | None:
    """The signal number that asked us to stop, or None."""
    return _state["signal"]


def message() -> str:
    sig = _state["signal"]
    name = signal.Signals(sig).name if sig else "signal"
    sender = f" from {_state['sender']}" if _state["sender"] else ""
    return f"Stopped from outside by {name}{sender} (the job was cancelled or ran out of time)"


def kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def kill_leftovers() -> None:
    """In GitHub Actions, kill any OpenCode process still running, e.g. a background server it started
    in its own process group. Only on the CI runner, never on your machine.

    Matches the OpenCode program itself (".../opencode" as a whole word), not any command line that
    merely contains "opencode", e.g. a repo path like /work/my-opencode-app/... running this dispatcher."""
    if os.name == "posix" and os.getenv("GITHUB_ACTIONS") == "true":
        try:
            subprocess.run(["pkill", "-9", "-f", "(^|/)opencode( |$)"], capture_output=True, timeout=10,
                           preexec_fn=child_preexec)
        except (subprocess.SubprocessError, OSError):
            pass


def set_child(proc: subprocess.Popen | None) -> None:
    """Register the running agent process. If a stop already came in, kill it right away."""
    _state["child"] = proc
    if proc is not None and _state["signal"] is not None and proc.poll() is None:
        kill_tree(proc)


def network_timeout(normal: float = 120) -> float:
    """Timeout for git/gh network calls: normal, or short once we're stopping (the runner kills us soon)."""
    return 8 if _state["signal"] is not None else normal


def child_preexec() -> None:
    """Pass as `preexec_fn` to subprocesses: they must not inherit our blocked stop signals."""
    if _WATCHER:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)


def _note(text: str) -> None:
    try:  # os.write is safe inside a signal handler; print() can fail if the main thread is printing
        os.write(sys.stderr.fileno(), text.encode("utf-8", "replace"))
    except (OSError, ValueError, AttributeError):
        pass


def _proc_name(pid: int) -> str:
    """Command line of a process, or its short name if it already exited."""
    for name in ("cmdline", "comm"):
        try:
            with open(f"/proc/{pid}/{name}", "rb") as fh:
                text = fh.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            if text:
                return text[:160]
        except OSError:
            pass
    return "already gone"


def _parent_pid(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/stat", "rb") as fh:
            return int(fh.read().rsplit(b")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def _describe_sender(pid: int) -> str:
    """Who sent the signal, and who started that process (a short-lived `kill` says little alone)."""
    if not pid:
        return "the kernel or an unknown process"
    if pid == os.getppid():
        return f"pid {pid} (our parent, the Actions step shell: {_proc_name(pid)})"
    parent = _parent_pid(pid)
    via = f", started by pid {parent} ({_proc_name(parent)})" if parent else ""
    return f"pid {pid} ({_proc_name(pid)}{via})"


def _on_stop(signum: int, sender: str = "") -> None:
    if _state["signal"] is not None and signum == getattr(signal, "SIGINT", None) and not os.getenv("GITHUB_ACTIONS"):
        _note("\nStopping now.\n")
        os._exit(130)  # second Ctrl+C on a local run: quit now
    first = _state["signal"] is None
    if first:
        _state["signal"], _state["sender"] = signum, sender
    child = _state["child"]
    if child is not None and child.poll() is None:
        kill_tree(child)
    kill_leftovers()
    if first:
        _note(f"\n{message()}. Finishing up: recording this run and starting no new routines.\n")
    elif sender:
        _note(f"\nAlso got {signal.Signals(signum).name} from {sender}.\n")


def _watch() -> None:
    while True:
        info = signal.sigwaitinfo(_SIGNALS)
        _on_stop(info.si_signo, _describe_sender(info.si_pid))


def install() -> None:
    """Call once at startup, before any other thread is started."""
    if _WATCHER:
        signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)  # threads started later inherit this
        threading.Thread(target=_watch, name="stop-watcher", daemon=True).start()
        return
    for sig in _SIGNALS:
        signal.signal(sig, lambda signum, _frame: _on_stop(signum))
