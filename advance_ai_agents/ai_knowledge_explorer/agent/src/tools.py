"""Agent tools that mutate the shared knowledge-graph state.

The LLM does the actual extraction: it reads the uploaded documents (injected
into its instructions) and calls these tools with fully-formed nodes/edges as
arguments. Each tool merges the arguments into the shared state and emits a
StateSnapshotEvent so the frontend graph updates live.
"""

from ag_ui.core import EventType, StateSnapshotEvent
from pydantic_ai import RunContext, ToolReturn
from pydantic_ai.ui import StateDeps

from src.state import KnowledgeEdge, KnowledgeNode, KnowledgeState


def _snapshot(state: KnowledgeState) -> StateSnapshotEvent:
    return StateSnapshotEvent(
        type=EventType.STATE_SNAPSHOT,
        snapshot=state.model_dump(),
    )


def _merge(
    state: KnowledgeState,
    nodes: list[KnowledgeNode],
    edges: list[KnowledgeEdge],
) -> tuple[int, int]:
    """Add nodes/edges to the state, skipping duplicates and dangling edges."""
    known = {n.id for n in state.nodes}
    added_nodes = 0
    for node in nodes:
        if node.id not in known:
            state.nodes.append(node)
            known.add(node.id)
            added_nodes += 1

    seen = {(e.source, e.target, e.label) for e in state.edges}
    added_edges = 0
    for edge in edges:
        key = (edge.source, edge.target, edge.label)
        if key in seen or edge.source not in known or edge.target not in known:
            continue
        state.edges.append(edge)
        seen.add(key)
        added_edges += 1
    return added_nodes, added_edges


async def extract_knowledge(
    ctx: RunContext[StateDeps[KnowledgeState]],
    mode: str,
    summary: str,
    nodes: list[KnowledgeNode],
    edges: list[KnowledgeEdge],
) -> ToolReturn:
    """Build the initial knowledge graph from the uploaded documents.

    Args:
        mode: 'documents' for prose/markdown, 'code' for source files.
        summary: One-paragraph summary of the analyzed material.
        nodes: Every entity/concept (documents) or module/class/function (code)
            you identified. Aim for 15-30 nodes with meaningful descriptions.
        edges: Relationships between those nodes. Aim for at least one edge per
            node so the graph is connected.
    """
    state = ctx.deps.state
    state.nodes = []
    state.edges = []
    state.mode = mode
    state.summary = summary
    n, e = _merge(state, nodes, edges)
    return ToolReturn(
        return_value=f"Knowledge graph built: {n} nodes, {e} edges ({mode} mode).",
        metadata=[_snapshot(state)],
    )


async def expand_node(
    ctx: RunContext[StateDeps[KnowledgeState]],
    node_id: str,
    new_nodes: list[KnowledgeNode],
    new_edges: list[KnowledgeEdge],
) -> ToolReturn:
    """Deep-dive into one node: add sub-concepts/details around it.

    Args:
        node_id: The existing node being expanded.
        new_nodes: 3-6 new nodes detailing the expanded node.
        new_edges: Edges connecting the new nodes to node_id (and to any other
            existing nodes they relate to).
    """
    state = ctx.deps.state
    target = next((node for node in state.nodes if node.id == node_id), None)
    if target is None:
        return ToolReturn(
            return_value=f"No node with id '{node_id}' exists. Known ids: "
            + ", ".join(n.id for n in state.nodes[:40]),
        )
    target.expanded = True
    n, e = _merge(state, new_nodes, new_edges)
    return ToolReturn(
        return_value=f"Expanded '{target.label}': added {n} nodes and {e} edges.",
        metadata=[_snapshot(state)],
    )


async def find_connections(
    ctx: RunContext[StateDeps[KnowledgeState]],
    new_edges: list[KnowledgeEdge],
    explanation: str,
) -> ToolReturn:
    """Add newly discovered relationships between nodes already in the graph.

    Args:
        new_edges: Edges between existing node ids only.
        explanation: Short note on what the new connections reveal.
    """
    state = ctx.deps.state
    _, e = _merge(state, [], new_edges)
    return ToolReturn(
        return_value=f"Added {e} new connections. {explanation}",
        metadata=[_snapshot(state)],
    )
