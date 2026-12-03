"""Shared AG-UI state for the knowledge explorer.

This schema is mirrored in the frontend at `src/lib/types.ts`. CopilotKit
streams it bidirectionally: the UI writes uploaded documents into it, the
agent writes the extracted graph back via StateSnapshotEvents.
"""

from pydantic import BaseModel, Field


class Document(BaseModel):
    """A file dropped into the UI (plain text content, read client-side)."""

    name: str
    content: str


class KnowledgeNode(BaseModel):
    id: str = Field(description="Short unique slug, e.g. 'react-agent' or 'auth.hash_password'")
    label: str = Field(description="Human-readable display name")
    type: str = Field(
        description=(
            "For documents: 'entity' | 'concept' | 'topic'. "
            "For code: 'module' | 'class' | 'function'."
        )
    )
    description: str = Field(default="", description="1-3 sentence explanation shown in the detail panel")
    importance: int = Field(default=5, ge=1, le=10, description="1-10, drives node size in the graph")
    expanded: bool = False


class KnowledgeEdge(BaseModel):
    source: str = Field(description="id of the source node")
    target: str = Field(description="id of the target node")
    label: str = Field(
        default="relates to",
        description="Relationship, e.g. 'is a', 'uses', 'imports', 'calls', 'extends', 'part of'",
    )


class KnowledgeState(BaseModel):
    documents: list[Document] = []
    nodes: list[KnowledgeNode] = []
    edges: list[KnowledgeEdge] = []
    mode: str = Field(default="", description="'documents' or 'code' once analysis has run")
    summary: str = Field(default="", description="One-paragraph summary of the analyzed material")
