"""HydraDB graph memory used by the example agent.

Writes go through auto-commit ``session.run(...).consume()``. The session does
not open a Bolt transaction. Cypher text is fixed: relation types and hop
counts are chosen from dictionaries, never formatted from model output.

HydraDB 0.5.0 accepts a subset of OpenCypher. The statements in this file stay
inside that subset: caller-supplied integer ids, ``UNWIND`` merges for nodes,
one directed relationship type per statement, and ``RETURN`` of named
properties only.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from neo4j.exceptions import DriverError, Neo4jError

RELATION_TYPES = ("WORKS_ON", "OWNS", "DEPENDS_ON", "BLOCKS", "DECIDED")
BATCH_LIMIT = 1024

NODE_UPSERT = (
    "UNWIND $rows AS row "
    "MERGE (n {id: row.id}) "
    "SET n:Entity, n.name = row.name, n.name_lc = row.name_lc, n.kind = row.kind"
)

LOOKUP_QUERY = (
    "MATCH (n:Entity {name_lc: $name}) "
    "RETURN n.id AS id, n.name AS name, n.kind AS kind"
)

DELETE_BY_IDS = "UNWIND $rows AS row MATCH (n {id: row.id}) DETACH DELETE n"

DELETE_ONE = "MATCH (n {id: $id}) DETACH DELETE n"

# One statement per relationship type. The type is the dictionary key, not a
# value spliced into the string at runtime.
EDGE_MERGE = {
    "WORKS_ON": (
        "UNWIND $rows AS row "
        "MATCH (s:Entity {id: row.source_id}), (t:Entity {id: row.target_id}) "
        "MERGE (s)-[:WORKS_ON {id: row.rel_id}]->(t)"
    ),
    "OWNS": (
        "UNWIND $rows AS row "
        "MATCH (s:Entity {id: row.source_id}), (t:Entity {id: row.target_id}) "
        "MERGE (s)-[:OWNS {id: row.rel_id}]->(t)"
    ),
    "DEPENDS_ON": (
        "UNWIND $rows AS row "
        "MATCH (s:Entity {id: row.source_id}), (t:Entity {id: row.target_id}) "
        "MERGE (s)-[:DEPENDS_ON {id: row.rel_id}]->(t)"
    ),
    "BLOCKS": (
        "UNWIND $rows AS row "
        "MATCH (s:Entity {id: row.source_id}), (t:Entity {id: row.target_id}) "
        "MERGE (s)-[:BLOCKS {id: row.rel_id}]->(t)"
    ),
    "DECIDED": (
        "UNWIND $rows AS row "
        "MATCH (s:Entity {id: row.source_id}), (t:Entity {id: row.target_id}) "
        "MERGE (s)-[:DECIDED {id: row.rel_id}]->(t)"
    ),
}

# Hop length is a literal. HydraDB rejects ``*1..$hops``.
RELATED_OUT = {
    "WORKS_ON": {
        1: (
            "MATCH (n {id: $id})-[:WORKS_ON*1..1]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        2: (
            "MATCH (n {id: $id})-[:WORKS_ON*1..2]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        3: (
            "MATCH (n {id: $id})-[:WORKS_ON*1..3]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
    },
    "OWNS": {
        1: (
            "MATCH (n {id: $id})-[:OWNS*1..1]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        2: (
            "MATCH (n {id: $id})-[:OWNS*1..2]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        3: (
            "MATCH (n {id: $id})-[:OWNS*1..3]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
    },
    "DEPENDS_ON": {
        1: (
            "MATCH (n {id: $id})-[:DEPENDS_ON*1..1]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        2: (
            "MATCH (n {id: $id})-[:DEPENDS_ON*1..2]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        3: (
            "MATCH (n {id: $id})-[:DEPENDS_ON*1..3]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
    },
    "BLOCKS": {
        1: (
            "MATCH (n {id: $id})-[:BLOCKS*1..1]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        2: (
            "MATCH (n {id: $id})-[:BLOCKS*1..2]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        3: (
            "MATCH (n {id: $id})-[:BLOCKS*1..3]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
    },
    "DECIDED": {
        1: (
            "MATCH (n {id: $id})-[:DECIDED*1..1]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        2: (
            "MATCH (n {id: $id})-[:DECIDED*1..2]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
        3: (
            "MATCH (n {id: $id})-[:DECIDED*1..3]->(m) "
            "RETURN m.id AS id, m.name AS name, m.kind AS kind"
        ),
    },
}

# One hop, incoming. On 0.5.0 a variable-length incoming pattern did not
# return the expected nodes, so this stays a single directed hop.
INCOMING = {
    "WORKS_ON": (
        "MATCH (m)-[:WORKS_ON]->(n {id: $id}) "
        "RETURN m.id AS id, m.name AS name, m.kind AS kind"
    ),
    "OWNS": (
        "MATCH (m)-[:OWNS]->(n {id: $id}) "
        "RETURN m.id AS id, m.name AS name, m.kind AS kind"
    ),
    "DEPENDS_ON": (
        "MATCH (m)-[:DEPENDS_ON]->(n {id: $id}) "
        "RETURN m.id AS id, m.name AS name, m.kind AS kind"
    ),
    "BLOCKS": (
        "MATCH (m)-[:BLOCKS]->(n {id: $id}) "
        "RETURN m.id AS id, m.name AS name, m.kind AS kind"
    ),
    "DECIDED": (
        "MATCH (m)-[:DECIDED]->(n {id: $id}) "
        "RETURN m.id AS id, m.name AS name, m.kind AS kind"
    ),
}

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def normalize_name(name: str) -> str:
    """Lowercase, strip, and collapse internal whitespace."""
    return " ".join(str(name).strip().lower().split())


def _blake_id(raw: bytes) -> int:
    digest = hashlib.blake2b(raw, digest_size=8).digest()
    return int.from_bytes(digest, "big") & ((1 << 63) - 1)


def entity_id(name: str) -> int:
    """Stable non-negative 63-bit id for a normalised name."""
    return _blake_id(normalize_name(name).encode("utf-8"))


def relation_id(rel_type: str, source_id: int, target_id: int) -> int:
    """Stable id for one directed edge.

    HydraDB 0.5.0 rejects an ``UNWIND`` relationship ``MERGE`` that has no
    ``id: row.<field>``. The id is hashed from the type and the endpoint ids,
    so a second run merges the same edge.
    """
    raw = f"rel\0{rel_type}\0{source_id}\0{target_id}".encode()
    return _blake_id(raw)


def batch_rows(rows: Sequence[Any], size: int = BATCH_LIMIT) -> list[list[Any]]:
    """Split rows into batches of at most 1024."""
    limit = size if 1 <= size <= BATCH_LIMIT else BATCH_LIMIT
    return [list(rows[i : i + limit]) for i in range(0, len(rows), limit)]


def iter_queries() -> Iterable[str]:
    yield NODE_UPSERT
    yield LOOKUP_QUERY
    yield DELETE_BY_IDS
    yield DELETE_ONE
    yield from EDGE_MERGE.values()
    yield from INCOMING.values()
    for hops in RELATED_OUT.values():
        yield from hops.values()


def _strip_model_text(text: str) -> str:
    cleaned = _THINK.sub("", text).strip()
    cleaned = _FENCE.sub("", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def parse_extraction(payload: str | Mapping[str, Any]) -> dict[str, list[dict[str, str]]]:
    """Turn model JSON into entities and whitelist relations.

    Unknown relation types are dropped. Names are kept as stripped display
    text; ids are computed later from the normalised form.
    """
    if isinstance(payload, str):
        try:
            data = json.loads(_strip_model_text(payload))
        except json.JSONDecodeError:
            return {"entities": [], "relations": []}
    else:
        data = payload
    if not isinstance(data, Mapping):
        return {"entities": [], "relations": []}

    entities: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in data.get("entities") or []:
        if not isinstance(raw, Mapping):
            continue
        name = str(raw.get("name") or "").strip()
        if not normalize_name(name):
            continue
        key = normalize_name(name)
        if key in seen:
            continue
        seen.add(key)
        kind = str(raw.get("kind") or "thing").strip().lower() or "thing"
        entities.append({"name": name, "kind": kind[:64]})

    known = set(seen)
    relations: list[dict[str, str]] = []
    seen_rel: set[tuple[str, str, str]] = set()
    for raw in data.get("relations") or []:
        if not isinstance(raw, Mapping):
            continue
        rel_type = str(raw.get("type") or "").strip()
        if rel_type not in EDGE_MERGE:
            continue
        source = str(raw.get("source") or "").strip()
        target = str(raw.get("target") or "").strip()
        source_key = normalize_name(source)
        target_key = normalize_name(target)
        if not source_key or not target_key or source_key == target_key:
            continue
        marker = (rel_type, source_key, target_key)
        if marker in seen_rel:
            continue
        seen_rel.add(marker)
        relations.append({"source": source, "type": rel_type, "target": target})
        for display, key in ((source, source_key), (target, target_key)):
            if key not in known:
                known.add(key)
                entities.append({"name": display, "kind": "thing"})
    return {"entities": entities, "relations": relations}


def extract_note(client: Any, model: str, note: str) -> dict[str, list[dict[str, str]]]:
    """Ask a chat model for entities and relations, then parse the JSON."""
    completion = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[
            {
                "role": "system",
                "content": (
                    "Extract entities and relations from a project note. "
                    "Reply with JSON only, no markdown. "
                    'Shape: {"entities":[{"name":"...","kind":"..."}],'
                    '"relations":[{"source":"...","type":"...","target":"..."}]}. '
                    "kind is a short noun such as person, service, project, or decision. "
                    "type must be one of WORKS_ON, OWNS, DEPENDS_ON, BLOCKS, DECIDED. "
                    "Use the note's names; do not invent extra facts."
                ),
            },
            {"role": "user", "content": note},
        ],
    )
    content = completion.choices[0].message.content or ""
    return parse_extraction(content)


def owners_of_blockers(store: GraphStore, blocked_name: str) -> list[dict[str, Any]]:
    """Two one-hop reads: who OWNS the thing that BLOCKS ``blocked_name``.

    Both hops are incoming. The blocking fact and the ownership fact can come
    from different sessions; the walk only needs the rows the graph returns.
    """
    found: list[dict[str, Any]] = []
    for blocked in store.lookup(blocked_name):
        for blocker in store.incoming(int(blocked["id"]), "BLOCKS"):
            for owner in store.incoming(int(blocker["id"]), "OWNS"):
                found.append(
                    {"owner": owner, "blocker": blocker, "blocked": blocked}
                )
    return found


class GraphStore:
    """Thin wrapper around an auto-commit Bolt session."""

    def __init__(self, session: Any):
        self._session = session

    def _write(self, query: str, parameters: Mapping[str, Any]) -> None:
        self._session.run(query, dict(parameters)).consume()

    def _read(self, query: str, parameters: Mapping[str, Any]) -> list[dict[str, Any]]:
        result = self._session.run(query, dict(parameters))
        return [record.data() for record in result]

    def upsert_entities(self, entities: Sequence[Mapping[str, Any]]) -> int:
        by_id: dict[int, dict[str, Any]] = {}
        for raw in entities:
            name = str(raw.get("name") or "").strip()
            name_lc = normalize_name(name)
            if not name_lc:
                continue
            kind = str(raw.get("kind") or "thing").strip().lower() or "thing"
            by_id[entity_id(name)] = {
                "id": entity_id(name),
                "name": name,
                "name_lc": name_lc,
                "kind": kind[:64],
            }
        rows = list(by_id.values())
        for chunk in batch_rows(rows):
            self._write(NODE_UPSERT, {"rows": chunk})
        return len(rows)

    def upsert_relations(self, relations: Sequence[Mapping[str, Any]]) -> int:
        grouped: dict[str, dict[tuple[int, int], dict[str, int]]] = {
            rel_type: {} for rel_type in RELATION_TYPES
        }
        written = 0
        for raw in relations:
            rel_type = str(raw.get("type") or "").strip()
            if rel_type not in grouped:
                continue
            source = str(raw.get("source") or "")
            target = str(raw.get("target") or "")
            source_id = entity_id(source)
            target_id = entity_id(target)
            if not normalize_name(source) or not normalize_name(target):
                continue
            if source_id == target_id:
                continue
            grouped[rel_type][(source_id, target_id)] = {
                "source_id": source_id,
                "target_id": target_id,
                "rel_id": relation_id(rel_type, source_id, target_id),
            }
        for rel_type, pairs in grouped.items():
            rows = list(pairs.values())
            written += len(rows)
            for chunk in batch_rows(rows):
                self._write(EDGE_MERGE[rel_type], {"rows": chunk})
        return written

    def lookup(self, name: str) -> list[dict[str, Any]]:
        return self._read(LOOKUP_QUERY, {"name": normalize_name(name)})

    def related(self, node_id: int, relation: str, hops: int = 1) -> list[dict[str, Any]]:
        try:
            query = RELATED_OUT[relation][hops]
        except KeyError as exc:
            raise ValueError(
                "relation must be one of "
                f"{', '.join(RELATION_TYPES)} and hops must be 1, 2, or 3"
            ) from exc
        return self._read(query, {"id": int(node_id)})

    def incoming(self, node_id: int, relation: str) -> list[dict[str, Any]]:
        try:
            query = INCOMING[relation]
        except KeyError as exc:
            raise ValueError(
                f"relation must be one of {', '.join(RELATION_TYPES)}"
            ) from exc
        return self._read(query, {"id": int(node_id)})

    def reset(self, ids: Sequence[int]) -> str:
        """Delete only the given ids.

        Tries the batched ``UNWIND`` form first. If the server rejects it,
        deletes one id per statement. Returns ``"unwind"`` or ``"per-id"``.
        """
        unique = sorted({int(node_id) for node_id in ids})
        if not unique:
            return "unwind"
        rows = [{"id": node_id} for node_id in unique]
        try:
            for chunk in batch_rows(rows):
                self._write(DELETE_BY_IDS, {"rows": chunk})
        except (Neo4jError, DriverError, RuntimeError):
            for node_id in unique:
                self._write(DELETE_ONE, {"id": node_id})
            return "per-id"
        return "unwind"


def connect(uri: str, token: str, database: str) -> tuple[Any, Any]:
    """Open a Bolt driver and an auto-commit session.

    The username is ignored by a local HydraDB node; the token is the password.
    """
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(uri, auth=("hydradb", token))
    driver.verify_connectivity()
    session = driver.session(database=database)
    return driver, session
