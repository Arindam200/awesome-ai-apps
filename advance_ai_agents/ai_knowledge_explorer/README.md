![AI Knowledge Explorer](./assets/explorer.jpg)

# AI Knowledge Explorer

> Drop documents or source code onto a canvas and an agent turns them into a live, explorable knowledge graph. Built with Pydantic AI, CopilotKit and the AG-UI protocol, powered by [Nebius Token Factory](https://dub.sh/nebius).

A Pydantic AI agent reads your files and calls tools with the nodes and edges it found. Each tool call updates shared AG-UI state, and CopilotKit streams that state to a Next.js front end, where the graph redraws while the agent is still talking. Click a node to see what it is and how it connects, expand it to go deeper, or just ask questions about the material in the chat.

## 🚀 Features

- **Two modes, picked by the agent**: prose and Markdown become entities, concepts and topics with relationships like "is a", "uses" and "part of". Source code becomes modules, classes and functions with "imports", "calls", "extends" and "defined in" edges
- **Live shared state**: the graph lives in AG-UI state. Tools emit `StateSnapshotEvent`s, so nodes appear in the UI as soon as a tool runs, and the documents you drop are written into the same state for the agent to read
- **Expand on demand**: select a node and press **Expand this node** (or double-click it). The agent adds 3-6 sub-concepts linked to it
- **Readable at a glance**: the graph zooms to fit once the layout settles, the agent's one-paragraph summary sits in a card on the canvas, and a status pill shows when the agent is working
- **Find hidden links**: ask for more connections and the agent adds edges between nodes that are already on the graph
- **Validated graph**: nodes and edges are Pydantic models. Duplicate nodes and edges pointing at unknown ids are dropped before they reach the UI
- **Built-in examples**: three Markdown files about AI agents, and a small FastAPI auth system in three Python files
- **Tool status in the chat**: CopilotKit renders each tool call ("Knowledge graph built", "Expanded ...") inline with the conversation

## 🛠️ Tech Stack

- **[Pydantic AI](https://ai.pydantic.dev/)**: the agent, its tools and the AG-UI adapter (`pydantic-ai-slim[ag-ui,openai]`)
- **[AG-UI](https://docs.ag-ui.com/)**: the event protocol between the agent and the front end
- **[CopilotKit](https://www.copilotkit.ai/)**: chat UI, shared state hooks (`useCoAgent`) and the Next.js runtime that proxies to the agent
- **[Next.js 16](https://nextjs.org/)** with React 19 and Tailwind CSS 4
- **[react-force-graph-2d](https://github.com/vasturiano/react-force-graph)**: the graph canvas
- **[Nebius Token Factory](https://dub.sh/nebius)**: `deepseek-ai/DeepSeek-V4.1-Flash-1017` by default, through the OpenAI-compatible API

## Workflow

```
Browser (Next.js + CopilotKit)                     Python (Pydantic AI, port 8000)
───────────────────────────────                    ────────────────────────────────
drop files ─► state.documents ──┐
chat message ───────────────────┼─► /api/copilotkit ─► AG-UI POST ─► agent
                                │   (CopilotRuntime                     │ reads the documents from state
                                │    + HttpAgent)                       │ calls extract_knowledge / expand_node /
                                │                                       │ find_connections with nodes and edges
graph redraws ◄─ state.nodes/edges ◄──────── StateSnapshotEvent ◄───────┘
```

1. Files you drop are read in the browser and written into the shared state as `documents`.
2. The agent sees those documents in its instructions (up to 12,000 characters per file) and calls `extract_knowledge` once with the full graph.
3. The tool merges the nodes and edges into state and returns a state snapshot, which CopilotKit applies to the page.
4. Later turns call `expand_node` or `find_connections`, which add to the same graph.

## 📦 Getting Started

### Prerequisites

- Node.js 20+ and npm
- Python 3.11+ and [uv](https://github.com/astral-sh/uv)
- A [Nebius Token Factory](https://dub.sh/nebius) API key

### Environment Variables

Create `.env` in the project root (the agent reads it too):

```bash
cp .env.example .env
```

```env
NEBIUS_API_KEY="your_nebius_api_key"

# Optional
# NEBIUS_MODEL="deepseek-ai/DeepSeek-V4.1-Flash-1017"
# NEBIUS_REASONING_EFFORT="none"
# AGENT_URL="http://localhost:8000/"
```

Any tool-calling model on Token Factory works. Reasoning effort defaults to `none` for DeepSeek V4.1 Flash, the only value it honours, and `low` for other models, so the model doesn't spend its token budget thinking before it calls a tool.

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/advance_ai_agents/ai_knowledge_explorer
   ```

2. **Install the front end and the agent:**

   ```bash
   npm install
   cd agent && uv sync && cd ..
   ```

## ⚙️ Usage

Start the UI and the agent together:

```bash
npm run dev
```

This runs `next dev` on [http://localhost:3000](http://localhost:3000) and the agent on port 8000. To run them separately, use `npm run dev:ui` and `npm run dev:agent`.

Then:

1. Press **FastAPI Auth System** or **AI Agent Docs**, or drop your own `.md`, `.txt` or source files (up to 300 KB each) onto the canvas.
2. Watch the graph build. A typical first pass has 20-30 nodes.
3. Click a node to open its details and connections, then press **Expand this node**.
4. Ask follow-ups in the chat, for example "Find hidden connections between the auth helpers and the routes" or "Which part of this code is the riskiest?"

The agent also answers on its own at `GET http://localhost:8000/health`, which reports the model in use.

## 📂 Project Structure

```
ai_knowledge_explorer/
├── agent/
│   ├── main.py                 # Pydantic AI agent, instructions, AG-UI endpoint (Starlette)
│   ├── src/state.py            # shared state: documents, nodes, edges (mirrored in src/lib/types.ts)
│   ├── src/tools.py            # extract_knowledge, expand_node, find_connections
│   └── pyproject.toml
├── src/
│   ├── app/page.tsx            # chat panel, graph canvas, drop zone, examples
│   ├── app/api/copilotkit/     # CopilotKit runtime that forwards to the agent over AG-UI
│   ├── components/             # KnowledgeGraph, NodeDetail, ToolStatus
│   └── lib/                    # shared types and the built-in examples
├── assets/
├── package.json
└── .env.example
```

## 🔧 Technical Details

- **State instead of return values**: the tools don't return the graph to the model. They change `ctx.deps.state` and attach a `StateSnapshotEvent` as tool-return metadata. The UI gets the full graph, and the model only gets a one-line summary ("Knowledge graph built: 22 nodes, 45 edges"), which keeps the conversation short.
- **No model adapter in the runtime**: the CopilotKit runtime uses `ExperimentalEmptyAdapter` and an `HttpAgent`, so every LLM call happens in the Python agent.
- **Measured run**: on the FastAPI example, DeepSeek V4.1 Flash built a 21-node, 40-edge code graph in one tool call, and expanding `login` (the screenshot above) added 6 nodes and 11 edges in about 25 seconds.

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See the [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for more details.

## 📄 License

This project is licensed under the MIT License. See the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

## 🙏 Acknowledgments

- [Pydantic AI](https://ai.pydantic.dev/) and [CopilotKit](https://www.copilotkit.ai/) for the AG-UI integrations
- [Nebius Token Factory](https://dub.sh/nebius) for inference
