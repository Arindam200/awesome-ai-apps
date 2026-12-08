"""Project assistant with memory that learns from outcomes.

Three sessions of the same assistant, a few days apart:

  1. Monday    - the assistant writes down decisions made during a call.
  2. Thursday  - someone asks a question. The assistant recalls what it knows,
                 answers with a Nebius-hosted model, and shows the recall order.
  3. Thursday  - the person says which recalled note was the one that helped.
                 That report goes back to the memory service.
  4. Friday    - the same question is asked again. The recall order has moved.

The point of the example is step 3. Capture and recall are the easy half of
agent memory; the half that is usually missing is telling the memory layer how
a recalled item worked out, so the next recall is ordered by what helped rather
than by similarity alone.

Run it twice. The second run skips seeding and goes straight to the loop.
"""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv
from mnemoverse import MnemoAuthError, MnemoClient, MnemoError
from openai import OpenAI
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

load_dotenv()

console = Console()

# Every memory written here lives in its own namespace, so this example never
# mixes with anything else in the account. Set MNEMOVERSE_DEMO_DOMAIN to any
# other value to start the story from scratch.
DOMAIN = os.getenv("MNEMOVERSE_DEMO_DOMAIN", "project:release-assistant-demo")

QUESTION = "how do we ship a release?"

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
NEBIUS_MODEL = os.getenv("NEBIUS_MODEL") or "Qwen/Qwen3-30B-A3B-Instruct-2507"

# What the assistant heard on Monday.
DECISIONS = [
    (
        (
            "Release checklist: run migrations, then deploy, then smoke "
            "test the health endpoint"
        ),
        ["deploy", "release", "checklist"],
    ),
    (
        "Database migrations run with Alembic before every release",
        ["deploy", "database", "migrations"],
    ),
    (
        "Hotfixes skip the release train and deploy straight from a patch branch",
        ["deploy", "hotfix", "release"],
    ),
    (
        "Staging is reset every Monday, so nothing there survives the weekend",
        ["staging", "reset", "database"],
    ),
    (
        "The health endpoint is /healthz and must answer within 200 ms",
        ["health", "endpoint", "api"],
    ),
]


def require_memory_key() -> None:
    key = os.getenv("MNEMOVERSE_API_KEY", "")
    if not key or key.startswith("your_"):
        console.print(
            "[red]MNEMOVERSE_API_KEY is not set.[/red] Copy .env.example to .env "
            "and put a free key from https://console.mnemoverse.com in it."
        )
        sys.exit(1)


def seed_missing(client: MnemoClient) -> bool:
    """Write the Monday decisions that are not stored yet.

    A run that failed halfway leaves some decisions behind, so the next run
    checks each one by its text and writes only the missing ones.
    Returns True if it wrote anything.
    """
    page = client.recent(domain=DOMAIN, limit=50)
    stored_texts = {item.content for item in page.items}
    while page.next_cursor:
        page = client.recent(domain=DOMAIN, limit=50, cursor=page.next_cursor)
        stored_texts.update(item.content for item in page.items)
    missing = [
        (content, concepts)
        for content, concepts in DECISIONS
        if content not in stored_texts
    ]
    if not missing:
        console.print(
            f"[dim]Session 1 skipped: {DOMAIN} already holds all "
            f"{len(DECISIONS)} decisions from an earlier run.[/dim]\n"
        )
        return False

    written = [
        client.write(content, concepts=concepts, domain=DOMAIN)
        for content, concepts in missing
    ]
    stored = sum(1 for r in written if r.stored)
    console.print(
        f"[green]Session 1 (Monday):[/green] wrote {stored} of "
        f"{len(missing)} decisions to {DOMAIN}."
    )
    for refused in (r for r in written if not r.stored):
        console.print(f"[yellow]  refused: {refused.reason}[/yellow]")
    console.print()
    return True


def show_recall(title: str, items) -> None:
    table = Table(title=title, title_justify="left", header_style="bold")
    table.add_column("#", width=3)
    table.add_column("relevance", width=10)
    table.add_column("memory")
    for rank, item in enumerate(items, start=1):
        table.add_row(str(rank), f"{item.relevance:.4f}", Text(item.content))
    console.print(table)


def answer_with_model(question: str, items) -> None:
    """Answer the question from the recalled memories, if a Nebius key is set."""
    nebius_key = os.getenv("NEBIUS_API_KEY")
    if not nebius_key:
        console.print(
            "[yellow]NEBIUS_API_KEY is not set, so the model step is skipped.[/yellow] "
            "The memory loop below still runs.\n"
        )
        return

    recalled = "\n".join(f"- {item.content}" for item in items)
    client = OpenAI(api_key=nebius_key, base_url=NEBIUS_BASE_URL)
    try:
        completion = client.chat.completions.create(
            model=NEBIUS_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a project assistant. Answer only from the "
                        "notes given to you. If the notes do not cover the "
                        "question, say so instead of guessing."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Notes:\n{recalled}\n\nQuestion: {question}",
                },
            ],
        )
    except Exception as exc:  # noqa: BLE001 - the memory loop must survive
        console.print(
            f"[yellow]The model step failed ({exc.__class__.__name__}), so it "
            f"is skipped.[/yellow] The memory loop below still runs.\n"
        )
        return
    answer = (completion.choices[0].message.content or "").strip()
    console.print(Panel(Text(answer), title="Answer", border_style="blue"))
    console.print()


def main() -> None:
    require_memory_key()

    with MnemoClient() as client:
        seed_missing(client)

        console.rule("Session 2 (Thursday)")
        console.print(f'Question: [bold]"{QUESTION}"[/bold]\n')
        before = client.read(QUESTION, domain=DOMAIN, top_k=5)
        if not before.items:
            console.print(
                "[red]Nothing was recalled, so there is nothing to rank.[/red]"
            )
            return
        console.print(
            f"Concepts extracted from the question: "
            f"{', '.join(before.query_concepts)}"
        )
        console.print(
            f"After expansion over learned associations: "
            f"{', '.join(before.expanded_concepts)}\n"
        )
        show_recall("Recall before feedback", before.items)
        console.print()
        answer_with_model(QUESTION, before.items)

        # The person says the checklist note was the one that actually helped.
        # In a real app this is a thumbs-up, an accepted suggestion, or a task
        # that ended up passing.
        helpful = next(
            (i for i in before.items if i.content.startswith("Release checklist")),
            None,
        )
        if helpful is None:
            helpful = before.items[0]
            console.print(
                "[dim]The checklist note was not recalled this time, so the "
                "top result is marked instead.[/dim]"
            )
        console.rule("Reporting the outcome")
        console.print(f'Marking as helpful: [bold]"{helpful.content}"[/bold]')
        result = client.feedback(
            atom_ids=[helpful.atom_id],
            outcome=1.0,
            query_concepts=before.query_concepts,
            domain=DOMAIN,
        )
        console.print(
            f"Service updated {result.updated_count} memory, valence "
            f"{result.avg_valence}, co-activation edges {result.coactivation_edges}.\n"
        )

        console.rule("Session 3 (Friday)")
        console.print(f'The same question again: [bold]"{QUESTION}"[/bold]\n')
        after = client.read(QUESTION, domain=DOMAIN, top_k=5)
        show_recall("Recall after feedback", after.items)

        before_scores = {item.atom_id: item.relevance for item in before.items}
        moved = Table(title="What changed", title_justify="left", header_style="bold")
        moved.add_column("memory")
        moved.add_column("before", width=8)
        moved.add_column("after", width=8)
        # A recall counts as changed if the set or order of memories differs,
        # or if a memory present in both has a different score.
        changed = [i.atom_id for i in after.items] != [i.atom_id for i in before.items]
        for item in after.items:
            was = before_scores.get(item.atom_id)
            if was is not None and abs(was - item.relevance) > 1e-6:
                changed = True
            moved.add_row(
                item.content,
                "-" if was is None else f"{was:.4f}",
                f"{item.relevance:.4f}",
            )
        console.print()
        console.print(moved)

        if not changed:
            console.print(
                "\n[dim]Nothing moved this time. On a namespace that has "
                "already received this outcome the order is usually in place "
                "already. To watch the first move again, set "
                "MNEMOVERSE_DEMO_DOMAIN to a fresh value and run it once "
                "more.[/dim]"
            )


if __name__ == "__main__":
    try:
        main()
    except MnemoAuthError as exc:
        console.print(f"[red]{exc}[/red]")
        sys.exit(1)
    except MnemoError as exc:
        console.print(f"[red]The memory service could not be reached: {exc}[/red]")
        sys.exit(1)
