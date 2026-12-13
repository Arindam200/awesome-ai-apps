"""AI Knowledge Explorer agent: Pydantic AI over AG-UI, powered by Nebius Token Factory.

Exposes the agent as an AG-UI endpoint that the CopilotKit runtime in the
Next.js app connects to. Run with:

    uv run uvicorn main:app --port 8000
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic_ai import Agent, RunContext
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.ui import StateDeps
from pydantic_ai.ui.ag_ui import AGUIAdapter
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from src.state import KnowledgeState
from src.tools import expand_node, extract_knowledge, find_connections

# Read the project-level .env (one directory up) as well as a local one.
load_dotenv(Path(__file__).parent.parent / ".env")
load_dotenv()

MAX_DOC_CHARS = 12_000
MODEL_NAME = os.getenv("NEBIUS_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash-1017")
# Thinking models need a leash or they spend the whole token budget before calling a tool.
# DeepSeek V4.1 Flash only honours "none"; most other Token Factory models are fine with "low".
REASONING_EFFORT = os.getenv(
    "NEBIUS_REASONING_EFFORT", "none" if MODEL_NAME.startswith("deepseek-ai/DeepSeek-V4.1") else "low"
)

if not os.getenv("NEBIUS_API_KEY"):
    raise SystemExit("NEBIUS_API_KEY is not set. Copy .env.example to .env and add your Token Factory key.")

model = OpenAIChatModel(
    MODEL_NAME,
    provider=OpenAIProvider(
        base_url="https://api.tokenfactory.nebius.com/v1/",
        api_key=os.environ["NEBIUS_API_KEY"],
    ),
)

agent = Agent(
    model,
    model_settings=OpenAIChatModelSettings(openai_reasoning_effort=REASONING_EFFORT, max_tokens=16_000),
    deps_type=StateDeps[KnowledgeState],
    tools=[extract_knowledge, expand_node, find_connections],
    instructions="""You are the AI Knowledge Explorer, an agent that turns documents and
source code into an interactive knowledge graph the user can see and explore.

How to work:
- When the user uploads files and asks for analysis, call `extract_knowledge`
  exactly once with the full graph. Pick the mode yourself: 'code' if the files
  are source code, 'documents' otherwise.
  - documents mode: extract entities, concepts and topics, and how they relate
    ('is a', 'uses', 'part of', 'enables', ...).
  - code mode: extract modules, classes and functions, and structural
    relationships ('imports', 'calls', 'extends', 'defined in', ...).
- Node ids must be short lowercase slugs and edges may only reference node ids
  you created. Set `importance` (1-10) by how central each node is.
- When the user asks to expand or go deeper on a node, call `expand_node`.
- When asked about hidden or additional relationships, call `find_connections`.
- The user sees the graph next to the chat, so do not repeat the whole graph in
  text. After a tool call, reply with 2-3 sentences highlighting what is most
  interesting and suggest what to explore next.
- If no documents are uploaded yet, ask the user to drop files or load one of
  the built-in examples.""",
)


@agent.instructions
def uploaded_documents(ctx: RunContext[StateDeps[KnowledgeState]]) -> str:
    docs = ctx.deps.state.documents
    if not docs:
        return "No documents are uploaded yet."
    parts = ["The user has uploaded the following files:"]
    for doc in docs:
        content = doc.content[:MAX_DOC_CHARS]
        truncated = " (truncated)" if len(doc.content) > MAX_DOC_CHARS else ""
        parts.append(f"\n=== {doc.name}{truncated} ===\n{content}")
    return "\n".join(parts)


async def run_agent(request: Request) -> Response:
    return await AGUIAdapter.dispatch_request(
        request,
        agent=agent,
        deps=StateDeps(KnowledgeState()),
    )


async def health(_: Request) -> Response:
    return JSONResponse({"status": "ok", "model": model.model_name})


app = Starlette(
    routes=[
        Route("/", run_agent, methods=["POST"]),
        Route("/health", health, methods=["GET"]),
    ]
)
