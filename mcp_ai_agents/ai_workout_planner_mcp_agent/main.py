"""AI Workout Planner MCP Agent: rich terminal walkthrough over MoveKit MCP."""

from __future__ import annotations

import argparse
import asyncio
import builtins
import json
import logging
import os
import sys
from typing import Any

from dotenv import load_dotenv
from planner import (
    DEFAULT_MCP_URL,
    DEFAULT_OPENAI_MODEL,
    GOAL_PRESCRIPTIONS,
    WEEKLY_SPLITS,
    UnavailableSlot,
    WeeklyPlanResult,
    build_weekly_plan,
    connect_catalog,
    generate_coaching_brief,
)
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

logging.getLogger("mcp").setLevel(logging.CRITICAL)


def format_error(exc: BaseException) -> str:
    """Flatten nested ExceptionGroup errors safely on Python 3.10+."""
    group_cls = getattr(builtins, "BaseExceptionGroup", None)
    if group_cls is not None and isinstance(exc, group_cls):
        parts = [format_error(child) for child in exc.exceptions]
        return "; ".join(part for part in parts if part)
    return str(exc) or exc.__class__.__name__


def render_plan(
    console: Console,
    plan: WeeklyPlanResult,
    brief: str | None,
    brief_notice: str | None,
) -> None:
    """Render the live MCP discovery, weekly split, form cues, and swaps."""
    equip_label = plan.equipment or "Any equipment"
    header = (
        f"[bold cyan]MoveKit Keyless MCP Workout Planner[/bold cyan]\n"
        f"Split: [bold]{plan.split}[/bold] | Goal: [bold]{plan.goal}[/bold] | "
        f"Filter: [bold]{equip_label}[/bold]\n"
        f"Catalog taxonomy: {plan.muscle_groups_count} muscles, "
        f"{plan.equipment_types_count} equipment types | "
        f"MCP tools discovered: {len(plan.discovered_tools)}"
    )
    console.print(Panel(header, border_style="cyan"))

    table = Table(title="Weekly Training Schedule (MoveKit Live MCP)", show_lines=True)
    table.add_column("Day", style="bold magenta", no_wrap=True)
    table.add_column("Exercise", style="bold white")
    table.add_column("Muscles", style="green")
    table.add_column("Equipment", style="yellow")
    table.add_column("Sets x Reps", style="cyan", no_wrap=True)
    table.add_column("Preview Slug", style="dim")

    for day in plan.schedule:
        row_idx = 0
        for ex in day.exercises:
            table.add_row(
                day.day if row_idx == 0 else "",
                ex.name,
                ", ".join(ex.muscles),
                ", ".join(ex.equipment) or "Bodyweight",
                f"{ex.sets} x {ex.reps} ({ex.rest_seconds}s)",
                ex.slug,
            )
            row_idx += 1
        missing_slots = day.unavailable_slots or tuple(
            UnavailableSlot(muscle=muscle, reason="no_match")
            for muscle in day.unavailable_muscles
        )
        for missing in missing_slots:
            if missing.reason == "exhausted":
                status_label = "[dim]No unused exercise[/dim]"
                detail_label = "[dim]no unused match[/dim]"
            else:
                status_label = "[dim]Unavailable for filter[/dim]"
                detail_label = "[dim]no matching exercise[/dim]"
            table.add_row(
                day.day if row_idx == 0 else "",
                status_label,
                missing.muscle,
                equip_label,
                "[dim]n/a[/dim]",
                detail_label,
            )
            row_idx += 1

    console.print(table)

    if plan.spotlight:
        cue_lines = [f"[bold]{plan.spotlight.name}[/bold]"]
        if plan.spotlight.instructions:
            cue_lines.append(
                "\n[bold green]Form cues (get_exercise_cues):[/bold green]"
            )
            for step in plan.spotlight.instructions:
                cue_lines.append(f"  - {step}")
        if plan.spotlight.common_mistakes:
            cue_lines.append("\n[bold yellow]Common mistakes to avoid:[/bold yellow]")
            for mistake in plan.spotlight.common_mistakes:
                cue_lines.append(f"  - {mistake}")
        if plan.spotlight.alternatives:
            cue_lines.append(
                "\n[bold cyan]Same-muscle swaps (find_alternatives):[/bold cyan]"
            )
            for alt in plan.spotlight.alternatives:
                alt_equip = ", ".join(alt["equipment"]) or "Bodyweight"
                cue_lines.append(f"  - {alt['name']} ({alt_equip})")
        console.print(
            Panel(
                "\n".join(cue_lines),
                title="Anchor Lift Spotlight",
                border_style="green",
            )
        )

    if brief:
        console.print(Panel(brief, title="LLM Progression Brief", border_style="blue"))
    elif brief_notice:
        console.print(f"[dim]{brief_notice}[/dim]")

    console.print(
        "[dim]Previews at previews.movekit.com are watermarked looping H.264 MP4s for "
        "development and evaluation. Informational only, not medical advice.[/dim]"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build a weekly workout plan using MoveKit's keyless remote MCP server."
    )
    parser.add_argument(
        "--split",
        choices=sorted(WEEKLY_SPLITS),
        default="push-pull-legs",
        help="Weekly split template (default: push-pull-legs).",
    )
    parser.add_argument(
        "--goal",
        choices=sorted(GOAL_PRESCRIPTIONS),
        default="hypertrophy",
        help="Training prescription goal (default: hypertrophy).",
    )
    parser.add_argument(
        "--equipment",
        default="Dumbbell",
        help="Equipment filter (pass 'any' for unfiltered catalog; default: Dumbbell).",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip the optional OpenAI coaching brief step.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print structured JSON instead of Rich tables.",
    )
    parser.add_argument(
        "--server-url",
        default=os.getenv("MOVEKIT_MCP_URL") or DEFAULT_MCP_URL,
        help="MoveKit MCP Streamable HTTP endpoint.",
    )
    parser.add_argument(
        "--model",
        default=os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL,
        help="Optional LLM model ID (env: OPENAI_MODEL).",
    )
    parser.add_argument(
        "--save-svg",
        default=None,
        help=argparse.SUPPRESS,
    )
    return parser


async def _run(args: argparse.Namespace) -> int:
    equipment = (
        None
        if str(args.equipment).strip().lower() in {"", "any", "all"}
        else args.equipment
    )

    async with connect_catalog(args.server_url) as catalog:
        plan = await build_weekly_plan(
            catalog,
            split=args.split,
            goal=args.goal,
            equipment=equipment,
        )

    brief: str | None = None
    brief_notice: str | None = None
    if args.no_llm:
        brief_notice = "Skipped optional LLM coaching brief (--no-llm)."
    else:
        brief, brief_notice = generate_coaching_brief(
            plan,
            api_key=os.getenv("OPENAI_API_KEY"),
            model=args.model,
            base_url=os.getenv("OPENAI_BASE_URL"),
        )

    if args.as_json:
        payload: dict[str, Any] = {
            "plan": plan.to_dict(),
            "coaching_brief": brief,
            "coaching_notice": brief_notice,
        }
        print(json.dumps(payload, indent=2))
        return 0

    record = bool(args.save_svg)
    console = (
        Console(record=record, width=112, force_terminal=True) if record else Console()
    )
    render_plan(console, plan, brief, brief_notice)
    if args.save_svg:
        console.save_svg(args.save_svg, title="AI Workout Planner MCP Agent")
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {format_error(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
