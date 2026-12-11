"""Watch the factory work in your browser.

    uv run app.py                 # open the factory floor, pick tickets, press Run
    uv run app.py --port 8900

The page can also replay the recorded run in sample_run/, which needs no API key.
Runs started here are saved in runs/ exactly like terminal runs."""
from __future__ import annotations

import argparse
import json
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from backlog import ISSUES, RISKY_PATHS
from config import MODEL, ROOT, WORKERS, api_key
from factory.events import EventLog
from factory.line import Factory, run_plain
from main import new_run_dir

PAGE = ROOT / "ui" / "index.html"
SAMPLE = ROOT / "sample_run" / "events.jsonl"


class Run:
    """The current run: its events, whether it's going, and the factory (for approvals)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.id = 0
        self.events: list[dict] = []
        self.running = False
        self.factory: Factory | None = None

    def start(self, target) -> int | None:
        with self.lock:
            if self.running:
                return None
            self.id += 1
            self.events, self.running, self.factory = [], True, None
            run_id = self.id
        threading.Thread(target=self._go, args=(run_id, target), daemon=True).start()
        return run_id

    def add(self, run_id: int, event: dict) -> None:
        with self.lock:
            if run_id == self.id:
                self.events.append(event)

    def _go(self, run_id: int, target) -> None:
        try:
            target(run_id)
        except BaseException as exc:  # noqa: BLE001 - show any failure on the page (SystemExit too)
            self.add(run_id, {"t": 0, "type": "crash", "message": str(exc) or type(exc).__name__})
        finally:
            with self.lock:
                self.running = False


RUN = Run()


def live(mode: str, issue_ids: list[str], workers: int):
    def target(run_id: int):
        run_dir = new_run_dir(mode)
        log = EventLog(run_dir / "events.jsonl")
        log.listeners.append(lambda e: RUN.add(run_id, e))
        if mode == "plain":
            run_plain(issue_ids, log, run_dir)
        else:
            factory = Factory(issue_ids, log, run_dir, workers=workers)
            RUN.factory = factory
            factory.run()
    return target


def replay(speed: float):
    def target(run_id: int):
        events = [json.loads(line) for line in SAMPLE.read_text(encoding="utf-8").splitlines() if line.strip()]
        start = time.perf_counter()
        for e in events:
            time.sleep(max(0.0, e["t"] / speed - (time.perf_counter() - start)))
            RUN.add(run_id, {**e, "replay": True})
    return target


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0)
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self):
        if self.path == "/":
            data = PAGE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/info":
            self._json({"issues": ISSUES, "risky_paths": RISKY_PATHS, "model": MODEL, "workers": WORKERS,
                        "sample": SAMPLE.exists(), "running": RUN.running})
        elif self.path.startswith("/api/stream"):
            self._stream()
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        body = self._body()
        if self.path == "/api/run":
            mode = body.get("mode", "factory")
            if mode == "replay":
                if not SAMPLE.exists():
                    return self._json({"error": "no recorded run in sample_run/"}, 400)
                run_id = RUN.start(replay(float(body.get("speed", 1)) or 1))
            else:
                known = {i["id"] for i in ISSUES}
                issue_ids = [i for i in body.get("issues", []) if i in known] or sorted(known)
                if mode not in ("factory", "plain"):
                    return self._json({"error": "unknown mode"}, 400)
                try:
                    api_key()
                except SystemExit as exc:
                    return self._json({"error": f"{exc} Or press Replay recorded run."}, 400)
                workers = max(1, min(int(body.get("workers", WORKERS)), 5))
                run_id = RUN.start(live(mode, issue_ids, workers))
            if run_id is None:
                return self._json({"error": "a run is already in progress"}, 409)
            return self._json({"run": run_id})
        if self.path == "/api/approve":
            factory = RUN.factory
            ok = bool(factory and factory.decide(str(body.get("issue")), bool(body.get("approved")),
                                                 str(body.get("token", ""))))
            return self._json({"ok": ok}, 200 if ok else 409)
        self._json({"error": "not found"}, 404)

    def _stream(self):
        """Server-sent events: the current run from the start, then new events as they arrive.
        A reconnecting browser sends the last id it saw and the stream resumes after it."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        run_id, sent = RUN.id, 0
        last = self.headers.get("Last-Event-ID", "")
        if ":" in last:
            last_run, last_index = last.split(":", 1)
            if last_run == str(run_id) and last_index.isdigit():
                sent = int(last_index) + 1
        try:
            while True:
                with RUN.lock:
                    if RUN.id != run_id:
                        break
                    batch, running = RUN.events[sent:], RUN.running
                for i, e in enumerate(batch, start=sent):
                    self.wfile.write(f"id: {run_id}:{i}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n".encode())
                sent += len(batch)
                self.wfile.flush()
                if not running and not batch:
                    self.wfile.write(b"event: end\ndata: {}\n\n")
                    self.wfile.flush()
                    break
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8810)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}"
    print(f"Factory floor on {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
