"""Unit tests for id hashing, batching, the relation whitelist, and Cypher text."""

from __future__ import annotations

import re
from pathlib import Path

import graph_store
from graph_store import (
    BATCH_LIMIT,
    DELETE_BY_IDS,
    DELETE_ONE,
    EDGE_MERGE,
    GraphStore,
    batch_rows,
    entity_id,
    extract_note,
    iter_queries,
    normalize_name,
    owners_of_blockers,
    parse_extraction,
    relation_id,
)


class FakeResult:
    def __init__(self, rows=None, fail=False):
        self._rows = rows or []
        self._fail = fail

    def consume(self):
        if self._fail:
            raise RuntimeError("statement rejected")

    def __iter__(self):
        if self._fail:
            raise RuntimeError("statement rejected")
        return iter(FakeRecord(row) for row in self._rows)


class FakeRecord:
    def __init__(self, data):
        self._data = data

    def data(self):
        return dict(self._data)


class FakeSession:
    def __init__(self, fail_queries=None, reads=None):
        self.calls = []
        self.fail_queries = set(fail_queries or [])
        self.reads = reads or {}

    def run(self, query, parameters=None):
        params = dict(parameters or {})
        self.calls.append((query, params))
        if query in self.fail_queries:
            return FakeResult(fail=True)
        return FakeResult(self.reads.get(query, []))


def test_normalize_and_id_are_stable():
    assert normalize_name("  Maya ") == "maya"
    assert normalize_name("Billing   Service") == "billing service"
    assert entity_id("  Maya ") == entity_id("maya")
    assert entity_id("Maya") != entity_id("Luis")
    value = entity_id("billing service")
    assert 0 <= value < 2**63
    assert entity_id("billing service") == value


def test_batches_cap_at_1024():
    rows = list(range(BATCH_LIMIT + 1))
    chunks = batch_rows(rows)
    assert [len(chunk) for chunk in chunks] == [BATCH_LIMIT, 1]
    assert batch_rows([1, 2, 3], size=2) == [[1, 2], [3]]
    assert batch_rows([1, 2, 3], size=5000) == [[1, 2, 3]]
    assert batch_rows([]) == []


def test_upsert_batches_and_ignores_unknown_relations():
    session = FakeSession()
    store = GraphStore(session)
    entities = [{"name": f"service {i}", "kind": "service"} for i in range(1025)]
    assert store.upsert_entities(entities) == 1025
    node_calls = [call for call in session.calls if call[0] == graph_store.NODE_UPSERT]
    assert [len(call[1]["rows"]) for call in node_calls] == [1024, 1]

    written = store.upsert_relations(
        [
            {"source": "Maya", "type": "OWNS", "target": "billing service"},
            {"source": "Maya", "type": "owns", "target": "billing service"},
            {"source": "Maya", "type": "LIKES", "target": "tea"},
            {"source": "Maya", "type": "WORKS_ON", "target": "checkout release"},
        ]
    )
    assert written == 2
    edge_calls = [call for call in session.calls if call[0] in EDGE_MERGE.values()]
    assert [call[0] for call in edge_calls] == [EDGE_MERGE["WORKS_ON"], EDGE_MERGE["OWNS"]]
    assert edge_calls[1][1]["rows"] == [
        {
            "source_id": entity_id("Maya"),
            "target_id": entity_id("billing service"),
            "rel_id": relation_id("OWNS", entity_id("Maya"), entity_id("billing service")),
        }
    ]
    assert "id: row.rel_id" in EDGE_MERGE["OWNS"]


def test_relation_batches_use_the_whitelist_statement():
    session = FakeSession()
    store = GraphStore(session)
    relations = [
        {"source": f"person {i}", "type": "BLOCKS", "target": f"project {i}"}
        for i in range(1025)
    ]
    assert store.upsert_relations(relations) == 1025
    calls = [call for call in session.calls if call[0] == EDGE_MERGE["BLOCKS"]]
    assert [len(call[1]["rows"]) for call in calls] == [1024, 1]
    assert all(call[0] is EDGE_MERGE["BLOCKS"] or call[0] == EDGE_MERGE["BLOCKS"] for call in calls)


def test_queries_stay_inside_the_subset():
    blob = "\n".join(iter_queries())
    for banned in (
        "CONTAINS",
        "CREATE CONSTRAINT",
        "toLower",
        "toUpper",
        "ENDS WITH",
        "IS NULL",
        "*1..$",
        "RETURN *",
        "execute_write",
        "MATCH (n) DETACH DELETE",
    ):
        assert banned not in blob
    assert not re.search(r"\bIN\b", blob)
    for query in iter_queries():
        assert not re.search(r"RETURN\s+\*", query)
        assert not re.search(r"RETURN\s+n\b(?!\.)", query)
        assert not re.search(r"RETURN\s+m\b(?!\.)", query)
        if "RETURN" in query:
            assert " AS " in query
        source = Path(graph_store.__file__).read_text(encoding="utf-8")
    assert ".execute_write(" not in source
    assert ".execute_read(" not in source
    assert ".begin_transaction(" not in source
    for relation, hops in graph_store.RELATED_OUT.items():
        assert set(hops) == {1, 2, 3}
        for hop, query in hops.items():
            assert f"*1..{hop}" in query
            assert relation in query
            assert "$hops" not in query


def test_related_rejects_bad_hops_and_uses_a_literal_query():
    session = FakeSession()
    store = GraphStore(session)
    store.related(7, "BLOCKS", hops=2)
    assert session.calls[-1][0] == graph_store.RELATED_OUT["BLOCKS"][2]
    assert session.calls[-1][1] == {"id": 7}
    try:
        store.related(7, "BLOCKS", hops=4)
    except ValueError:
        pass
    else:
        raise AssertionError("hops=4 should be rejected")
    try:
        store.incoming(7, "FRIENDS")
    except ValueError:
        pass
    else:
        raise AssertionError("unknown relation should be rejected")


def test_parse_extraction_filters_types_and_fences():
    raw = """```json
    {"entities":[{"name":" Maya ","kind":"Person"},{"name":"  ","kind":"x"}],
     "relations":[
        {"source":"Maya","type":"OWNS","target":"billing service"},
        {"source":"Maya","type":"LIKES","target":"tea"},
        {"source":"Maya","type":"OWNS","target":"billing service"}
     ]}
    ```"""
    parsed = parse_extraction(raw)
    assert parsed["entities"][0] == {"name": "Maya", "kind": "person"}
    assert parsed["relations"] == [
        {"source": "Maya", "type": "OWNS", "target": "billing service"}
    ]
    assert any(entity["name"] == "billing service" for entity in parsed["entities"])
    assert parse_extraction("not json") == {"entities": [], "relations": []}


def test_extract_note_uses_the_client_and_drops_bad_types():
    payload = (
        '{"entities":[{"name":"Maya","kind":"person"}],'
        '"relations":[{"source":"Maya","type":"OWNS","target":"billing service"},'
        '{"source":"Maya","type":"LIKES","target":"tea"}]}'
    )

    class Completions:
        def create(self, **kwargs):
            self.kwargs = kwargs

            class Message:
                content = payload

            class Choice:
                message = Message()

            class Response:
                def __init__(self):
                    self.choices = [Choice()]

            return Response()

    class Chat:
        completions = Completions()

    class Client:
        chat = Chat()

    client = Client()
    parsed = extract_note(client, "Qwen/test", "Maya owns the billing service.")
    assert client.chat.completions.kwargs["model"] == "Qwen/test"
    assert parsed["relations"] == [
        {"source": "Maya", "type": "OWNS", "target": "billing service"}
    ]
    assert "LIKES" not in str(parsed)


def test_owners_of_blockers_walks_two_incoming_hops():
    class Store:
        def lookup(self, name):
            assert name == "checkout release"
            return [{"id": 1, "name": "checkout release", "kind": "project"}]

        def incoming(self, node_id, relation):
            if node_id == 1 and relation == "BLOCKS":
                return [{"id": 2, "name": "billing service", "kind": "service"}]
            if node_id == 2 and relation == "OWNS":
                return [{"id": 3, "name": "Maya", "kind": "person"}]
            return []

    paths = owners_of_blockers(Store(), "checkout release")
    assert paths[0]["owner"]["name"] == "Maya"
    assert paths[0]["blocker"]["name"] == "billing service"


def test_reset_prefers_unwind_and_falls_back_per_id():
    ok = FakeSession()
    store = GraphStore(ok)
    assert store.reset([3, 3, 1]) == "unwind"
    assert ok.calls[0][0] == DELETE_BY_IDS
    assert ok.calls[0][1]["rows"] == [{"id": 1}, {"id": 3}]

    failing = FakeSession(fail_queries={DELETE_BY_IDS})
    store = GraphStore(failing)
    assert store.reset([8, 2]) == "per-id"
    per_id = [call for call in failing.calls if call[0] == DELETE_ONE]
    assert [call[1]["id"] for call in per_id] == [2, 8]
