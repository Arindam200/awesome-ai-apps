"""Run the software factory from the terminal.

uv run main.py                                 # build the default seed
uv run main.py seeds/bookmarks.md              # build another seed
uv run main.py --idea "A CLI that ..."         # or describe one inline
uv run main.py --approve-spec                  # pause after the spec so you can edit it (level 4)
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from factory import BLUEPRINT, run_factory
from models import LEDGER, EmptyReply, label
from sandbox import SandboxUnavailable, mode

console = Console()
HERE = Path(__file__).parent
ICON = {"done": "[green]✓[/]", "failed": "[red]✗[/]", "loop": "[yellow]↺[/]", "waiting": "[cyan]…[/]"}


def show_blueprint() -> None:
    t = Table(title="Blueprint", title_justify="left", show_edge=False, header_style="bold")
    t.add_column("Station")
    t.add_column("Kind")
    t.add_column("Model")
    t.add_column("Does")
    for s in BLUEPRINT:
        kind = "[magenta]agent[/]" if s.kind == "agent" else "[cyan]code[/]"
        t.add_row(s.name, kind, label(s.model) if s.model else "[dim]no model[/]", s.does)
    console.print(t)
    try:
        console.print(f"[dim]model-written code runs in the [bold]{mode()}[/] sandbox[/]")
    except SandboxUnavailable as e:
        console.print(f"[red]{e}[/]")
    console.print()


class Printer:
    def __init__(self) -> None:
        self.status = None

    def __call__(self, e: dict) -> None:
        kind = e["type"]
        if kind == "round":
            self._stop()
            console.rule(f"[bold]round {e['round']}")
        elif kind == "station" and e["status"] == "running":
            self._stop()
            who = f" [dim]{label(e['model'])}[/]" if e.get("model") else ""
            self.status = console.status(f"[bold]{e['station']}[/]{who}")
            self.status.start()
        elif kind == "station":
            self._stop()
            spend = f"[dim]${e['spend']:.4f}[/]" if e.get("spend") else ""
            console.print(f" {ICON.get(e['status'], '·')} [bold]{e['station']:<10}[/] {e.get('detail', '')}  {spend}")
            if e["station"] == "judge":
                for v in e.get("verdicts", []):
                    mark = "[yellow]?[/]" if v["bad_scenario"] else ("[green]✓[/]" if v["satisfied"] else "[red]✗[/]")
                    sealed = " [dim](sealed)[/]" if v["sealed"] else ""
                    console.print(f"     {mark} {v['id']} {v['title']}{sealed}", highlight=False)
            if e.get("notes"):
                console.print(Panel(e["notes"], title="QA notes to the builder", border_style="yellow"))
        elif kind == "tool" and self.status:
            self.status.update(f"[bold]build[/] [dim]{e['detail'][:90]}[/]")
        elif kind == "gate":
            self._stop()

    def _stop(self) -> None:
        if self.status:
            self.status.stop()
            self.status = None


def approve(spec_path: Path) -> bool:
    console.print(Panel(spec_path.read_text(), title=str(spec_path), border_style="cyan"))
    answer = console.input(
        "Edit SPEC.md if you want, then press [bold]Enter[/] to continue or type [bold]q[/] to stop: "
    )
    return answer.strip().lower() != "q"


def main() -> None:
    ap = argparse.ArgumentParser(description="A small software factory on Nebius Token Factory")
    ap.add_argument("seed", nargs="?", default=str(HERE / "seeds" / "expense_splitter.md"), help="seed file")
    ap.add_argument("--idea", help="describe the program inline instead of a seed file")
    ap.add_argument("--target", type=float, default=0.9, help="satisfaction needed to ship (default 0.9)")
    ap.add_argument("--rounds", type=int, default=3, help="max build rounds before handing back (default 3)")
    ap.add_argument("--scenarios", type=int, default=10, help="hidden scenarios to write (default 10)")
    ap.add_argument("--approve-spec", action="store_true", help="pause for a human after the spec")
    args = ap.parse_args()

    seed = args.idea or Path(args.seed).read_text()
    console.print(Panel(seed.strip(), title="seed", border_style="magenta"))
    show_blueprint()

    printer = Printer()
    try:
        state = run_factory(
            seed,
            target=args.target,
            max_rounds=args.rounds,
            n_scenarios=args.scenarios,
            approve_spec=approve if args.approve_spec else None,
            on_event=printer,
        )
    except (EmptyReply, SandboxUnavailable, ValueError) as e:
        printer._stop()
        console.print(Panel(f"[bold red]The line stopped[/]\n{e}", border_style="red"))
        raise SystemExit(1) from e
    finally:
        printer._stop()

    console.print()
    t = Table(title="Spend by station", title_justify="left", show_edge=False, header_style="bold")
    for col in ("Station", "Model", "Calls", "Input", "Cached", "Output", "Cost"):
        t.add_column(col, justify="right" if col not in ("Station", "Model") else "left")
    for name, row in LEDGER.by_station().items():
        t.add_row(
            name, label(row["model"]), str(row["calls"]), f"{row['input']:,}", f"{row['cached']:,}",
            f"{row['output']:,}", f"${row['cost']:.4f}",
        )  # fmt: skip
    console.print(t)
    color = {"shipped": "green", "handed back": "yellow"}.get(state["status"], "red")
    rounds = " → ".join(f"{r['satisfaction']:.2f}" for r in state["rounds"])
    console.print(
        Panel(
            f"[bold {color}]{state['status']}[/]   satisfaction {rounds}   total ${LEDGER.total():.4f}\n"
            f"[dim]{state['run_dir']}[/]",
            border_style=color,
        )
    )


if __name__ == "__main__":
    main()
