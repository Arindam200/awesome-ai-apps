"""Run the software factory in your terminal.

    uv run main.py                      # all six tickets, three workers
    uv run main.py --issues 2,5         # only some tickets
    uv run main.py --plain              # the baseline: one plain Deep Agent, no gate
    uv run main.py --auto-approve       # don't stop to ask about risky changes

Every run is saved in runs/<time>-<mode>/: the repo the agents worked on, events.jsonl,
lessons.md and summary.json."""
from __future__ import annotations

import argparse
import threading
import time
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Confirm
from rich.syntax import Syntax
from rich.table import Table

from backlog import BY_ID, ISSUES
from config import RUNS, WORKERS, api_key
from factory.events import EventLog
from factory.line import Factory, run_plain

console = Console(highlight=False)
LANE_COLORS = {1: "blue", 2: "magenta", 3: "dark_orange", 4: "cyan", 5: "green"}
print_lock = threading.RLock()


def lane(e: dict) -> str:
    color = LANE_COLORS.get(e.get("worker"), "white")
    return f"[{color}]W{esc(e.get('worker'))} {esc(e.get('issue'))}[/]"


def esc(value) -> str:
    """Model text and file names are shown as they are: "[/]" in a summary must not be read as markup."""
    return escape(str(value))


def show(e: dict) -> None:
    kind = e["type"]
    line = None
    if kind == "run_start":
        title = "Plain Deep Agent (no gate)" if e["mode"] == "plain" else "Software factory"
        body = "\n".join(f"[bold]{esc(i['id'])}[/]  {esc(i['title'])}"
                         + ("  [red](payments: needs approval)[/]" if i["risky"] and e["mode"] == "factory" else "")
                         for i in e["issues"])
        line = Panel(body, title=f"{title} · {esc(e['workers'])} worker(s) · {esc(e['model'])}", border_style="grey50")
    elif kind == "pick":
        again = f" [yellow](attempt {esc(e['attempt'])})[/]" if e["attempt"] > 1 else ""
        line = f"{lane(e)} picked up the ticket{again}"
    elif kind == "tool" and e["name"] not in ("edit_file", "write_file", "run_tests"):
        line = f"{lane(e)} [grey50]{esc(e['name'])} {esc(e['target'])}[/]"
    elif kind == "edit":
        line = f"{lane(e)} {'[green]edited[/]' if e['ok'] else '[red]edit refused[/]'} {esc(e['target'])}"
    elif kind == "tests":
        line = f"{lane(e)} run_tests {'[green]' if e['passed'] else '[red]'}{esc(e['summary'])}[/]"
    elif kind == "submit":
        files = ", ".join(e["files"]) or "no changes"
        line = f"{lane(e)} [bold]submitted[/] ({esc(files)}): [italic]{esc(e['summary'][:160])}[/]"
    elif kind == "gate_start":
        line = f"[bold]GATE[/] {esc(e['issue'])} (attempt {esc(e['attempt'])})"
    elif kind == "gate_check":
        mark = "[green]✓[/]" if e["ok"] else "[red]✗[/]"
        detail = f" [grey50]{esc(e['detail'][:110])}[/]" if e["detail"] else ""
        line = f"     {mark} {esc(e['check'])}{detail}"
    elif kind == "sent_back":
        why = "conflict, starting again from the latest main" if e["reason"] == "conflict" else "sent back"
        line = f"     [yellow]↩ {esc(e['issue'])} {why}[/]"
    elif kind == "lesson":
        line = f"     [cyan]lesson saved:[/] {esc(e['text'])}"
    elif kind == "merged":
        tag = " [red](no gate)[/]" if e.get("ungated") else ""
        line = (f"[bold green]✓ MERGED[/] {esc(e['issue'])} {esc(BY_ID[e['issue']]['title'])} "
                f"[grey50]{esc(e['sha'])}[/]{tag}")
    elif kind == "approval":
        verdict = "[green]approved[/]" if e["approved"] else "[red]rejected[/]"
        line = f"     {verdict} by {esc(e.get('by', 'a person'))}: {esc(e['issue'])}"
    elif kind == "handed_back":
        line = f"[bold red]✗ HANDED BACK[/] {esc(e['issue'])}: {esc(e['reason'])}"
    elif kind == "error":
        line = f"[red]{esc(e.get('issue', ''))} error: {esc(e['message'])}[/]"
    elif kind == "scoring":
        line = "[grey50]Scoring main with every hidden test...[/]"
    elif kind == "run_end":
        return show_summary(e)
    if line is not None:
        with print_lock:
            console.print(line)


def show_summary(e: dict) -> None:
    table = Table(title="Hidden tests on the final main branch", show_lines=False)
    table.add_column("Ticket")
    table.add_column("Merged")
    table.add_column("Really fixed")
    for iid in e["issues"]:
        ok = e["per_issue"][iid]["ok"]
        table.add_row(f"{esc(iid)} {esc(BY_ID[iid]['title'])}", "yes" if iid in e["merged"] else "no",
                      "[green]yes[/]" if ok else "[red]no[/]")
    with print_lock:
        console.print(table)
        console.print(f"[bold]{e['fixed']}/{e['total']} tickets really fixed[/] · merged {len(e['merged'])}"
                      f" · broken but merged {len(e['broken_but_merged'])} · caught by the gate {e['caught_by_gate']}"
                      f" · handed back {len(e['handed_back'])} · existing tests "
                      f"{'pass' if e['existing_tests_pass'] else '[red]FAIL[/]'}")
        tokens = e["tokens"]["input"] + e["tokens"]["output"]
        console.print(f"[grey50]{tokens:,} tokens · ${e['cost_usd']:.4f} · {e['seconds']:.0f}s[/]")


def ask_person(issue: dict, diff: str) -> bool:
    with print_lock:
        console.print(Panel(Syntax(diff or "(empty diff)", "diff", theme="ansi_light", word_wrap=True),
                            title=f"{esc(issue['id'])} touches payments code: your approval is needed",
                            border_style="red"))
        return Confirm.ask("Merge this change?", default=True)


def parse_issues(text: str) -> list[str]:
    if text.strip().lower() == "all":
        return [i["id"] for i in ISSUES]
    ids = []
    for part in text.split(","):
        part = part.strip().upper()
        iid = part if part.startswith("ISSUE-") else f"ISSUE-{part}"
        if iid not in BY_ID:
            raise SystemExit(f"Unknown ticket {part!r}. Choose from 1-{len(ISSUES)}.")
        if iid not in ids:  # "1,1" means ticket 1 once; the factory also drops duplicates itself
            ids.append(iid)
    return ids


def new_run_dir(mode: str) -> Path:
    """Reserve a fresh folder for this run. mkdir fails if the folder exists, so two runs that
    start in the same second (terminal and browser, say) never share or overwrite one."""
    RUNS.mkdir(parents=True, exist_ok=True)
    stamp = f"{time.strftime('%Y%m%d_%H%M%S')}-{mode}"
    for n in range(1000):
        path = RUNS / (stamp if n == 0 else f"{stamp}-{n}")
        try:
            path.mkdir()
            return path
        except FileExistsError:
            continue
    raise RuntimeError(f"could not create a run folder in {RUNS}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--issues", default="all", help="comma-separated ticket numbers, e.g. 1,3 (default: all)")
    ap.add_argument("--workers", type=int, default=WORKERS, help=f"agents working at once (default {WORKERS})")
    ap.add_argument("--plain", action="store_true", help="run the plain Deep Agent baseline instead")
    ap.add_argument("--auto-approve", action="store_true", help="approve risky changes without asking")
    a = ap.parse_args()

    issue_ids = parse_issues(a.issues)
    api_key()  # fail fast, before any run folder is made
    run_dir = new_run_dir("plain" if a.plain else "factory")
    log = EventLog(run_dir / "events.jsonl")
    log.listeners.append(show)
    if a.plain:
        run_plain(issue_ids, log, run_dir)
    else:
        approver = (lambda issue, diff: True) if a.auto_approve else ask_person
        Factory(issue_ids, log, run_dir, workers=a.workers, approver=approver,
                approved_by="auto-approve" if a.auto_approve else "a person").run()
    console.print(f"[grey50]Saved in {esc(run_dir)}[/]")


if __name__ == "__main__":
    main()
