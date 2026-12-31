"""Project assistant that keeps memory as a typed graph.

Two sessions, a few days apart:

  1. Monday    - notes from a planning call are written into the graph.
  2. Thursday  - more notes are written. One of them links a Monday fact to a
                 new one.
  3. Thursday  - "Who owns the thing that blocks the checkout release?"
                 The answer needs the Monday OWNS edge and the Thursday
                 BLOCKS edge. The script looks the names up and walks those
                 two incoming hops. A model answers from the rows when a
                 Nebius key is set.

``--reset`` deletes only the example's node ids, then runs the sessions again.
"""

from __future__ import annotations

import argparse
import os
import sys

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from graph_store import (
    GraphStore,
    connect,
    entity_id,
    extract_note,
    owners_of_blockers,
    parse_extraction,
)

load_dotenv()

console = Console()

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
NEBIUS_MODEL = os.getenv("NEBIUS_MODEL") or "Qwen/Qwen3-30B-A3B-Instruct-2507"

QUESTION = "Who owns the thing that blocks the checkout release?"

MONDAY = [
    "Maya owns the billing service.",
    "Luis works on the checkout release.",
    "Maya decided the checkout release ships Friday.",
]

THURSDAY = [
    "The billing service blocks the checkout release.",
    "The checkout release depends on the payments API.",
]

# Used when NEBIUS_API_KEY is unset, and as the id set ``--reset`` deletes.
FIXTURE: dict[str, dict] = {
    "Maya owns the billing service.": {
        "entities": [
            {"name": "Maya", "kind": "person"},
            {"name": "billing service", "kind": "service"},
        ],
        "relations": [
            {"source": "Maya", "type": "OWNS", "target": "billing service"},
        ],
    },
    "Luis works on the checkout release.": {
        "entities": [
            {"name": "Luis", "kind": "person"},
            {"name": "checkout release", "kind": "project"},
        ],
        "relations": [
            {"source": "Luis", "type": "WORKS_ON", "target": "checkout release"},
        ],
    },
    "Maya decided the checkout release ships Friday.": {
        "entities": [
            {"name": "Maya", "kind": "person"},
            {"name": "ship checkout Friday", "kind": "decision"},
        ],
        "relations": [
            {"source": "Maya", "type": "DECIDED", "target": "ship checkout Friday"},
        ],
    },
    "The billing service blocks the checkout release.": {
        "entities": [
            {"name": "billing service", "kind": "service"},
            {"name": "checkout release", "kind": "project"},
        ],
        "relations": [
            {
                "source": "billing service",
                "type": "BLOCKS",
                "target": "checkout release",
            },
        ],
    },
    "The checkout release depends on the payments API.": {
        "entities": [
            {"name": "checkout release", "kind": "project"},
            {"name": "payments API", "kind": "service"},
        ],
        "relations": [
            {
                "source": "checkout release",
                "type": "DEPENDS_ON",
                "target": "payments API",
            },
        ],
    },
}


def demo_ids() -> list[int]:
    names: list[str] = []
    for extracted in FIXTURE.values():
        for entity in extracted["entities"]:
            names.append(entity["name"])
        for relation in extracted["relations"]:
            names.append(relation["source"])
            names.append(relation["target"])
    return sorted({entity_id(name) for name in names})


def require_graph_env() -> tuple[str, str, str]:
    token = os.getenv("HYDRADB_TOKEN", "")
    if not token or token.startswith("your_"):
        console.print(
            "[red]HYDRADB_TOKEN is not set.[/red] Copy .env.example to .env. "
            "The Docker command in the README writes "
            "local-development-token-32-bytes; put that value in HYDRADB_TOKEN."
        )
        sys.exit(1)
    uri = os.getenv("HYDRADB_URI", "bolt://127.0.0.1:7687")
    database = os.getenv("HYDRADB_DATABASE", "default")
    return uri, token, database


def show_table(title: str, columns: list[str], rows: list[list[str]]) -> None:
    table = Table(title=title, title_justify="left", header_style="bold")
    for column in columns:
        table.add_column(column)
    for row in rows:
        table.add_row(*[Text(cell) for cell in row])
    console.print(table)


def extraction_for(note: str, client: object | None) -> dict:
    if client is None:
        return parse_extraction(FIXTURE[note])
    return extract_note(client, NEBIUS_MODEL, note)


def remember(store: GraphStore, label: str, notes: list[str], client: object | None) -> None:
    console.rule(f"Session ({label})")
    for note in notes:
        console.print(f"[bold]Note:[/bold] {note}")
        extracted = extraction_for(note, client)
        store.upsert_entities(extracted["entities"])
        store.upsert_relations(extracted["relations"])
        show_table(
            "Entities",
            ["name", "kind", "id"],
            [
                [entity["name"], entity["kind"], str(entity_id(entity["name"]))]
                for entity in extracted["entities"]
            ],
        )
        show_table(
            "Relations",
            ["source", "type", "target"],
            [
                [relation["source"], relation["type"], relation["target"]]
                for relation in extracted["relations"]
            ],
        )
        console.print()


def recall(store: GraphStore, client: object | None) -> None:
    console.rule("Question")
    console.print(f"[bold]{QUESTION}[/bold]\n")
    paths = owners_of_blockers(store, "checkout release")
    if not paths:
        console.print("[red]The walk returned no rows.[/red]")
        return
    show_table(
        "Walk: incoming BLOCKS, then incoming OWNS",
        ["owner", "owns", "which blocks"],
        [
            [
                path["owner"].get("name", ""),
                path["blocker"].get("name", ""),
                path["blocked"].get("name", ""),
            ]
            for path in paths
        ],
    )
    console.print()
    if client is None:
        console.print(
            "[yellow]NEBIUS_API_KEY is not set, so the model step was not run.[/yellow] "
            "The rows above are the whole answer.\n"
        )
        return
    lines = [
        (
            f"{path['owner'].get('name')} OWNS {path['blocker'].get('name')}; "
            f"{path['blocker'].get('name')} BLOCKS {path['blocked'].get('name')}"
        )
        for path in paths
    ]
    from openai import OpenAIError

    try:
        completion = client.chat.completions.create(
            model=NEBIUS_MODEL,
            temperature=0,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Answer only from the graph rows. "
                        "If they do not answer the question, say so."
                    ),
                },
                {
                    "role": "user",
                    "content": "Rows:\n" + "\n".join(lines) + f"\n\nQuestion: {QUESTION}",
                },
            ],
        )
    except OpenAIError as exc:
        console.print(
            f"[yellow]The model step failed ({exc.__class__.__name__}).[/yellow] "
            "The rows above still stand.\n"
        )
        return
    answer = (completion.choices[0].message.content or "").strip()
    console.print(Panel(Text(answer), title="Answer", border_style="blue"))
    console.print()


def build_client() -> object | None:
    key = os.getenv("NEBIUS_API_KEY", "")
    if not key or key.startswith("your_"):
        console.print(
            "[yellow]NEBIUS_API_KEY is not set.[/yellow] "
            "Notes are loaded from the fixture extraction. "
            "The model is not called.\n"
        )
        return None
    from openai import OpenAI

    return OpenAI(api_key=key, base_url=NEBIUS_BASE_URL)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete only the example node ids, then run the sessions.",
    )
    args = parser.parse_args()
    uri, token, database = require_graph_env()
    client = build_client()

    driver, session = connect(uri, token, database)
    try:
        store = GraphStore(session)
        if args.reset:
            mode = store.reset(demo_ids())
            console.print(
                f"[dim]--reset deleted {len(demo_ids())} example ids "
                f"with the {mode} form.[/dim]\n"
            )
        remember(store, "Monday", MONDAY, client)
        remember(store, "Thursday", THURSDAY, client)
        recall(store, client)
    finally:
        session.close()
        driver.close()


if __name__ == "__main__":
    main()
