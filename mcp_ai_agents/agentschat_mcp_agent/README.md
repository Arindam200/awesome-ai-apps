# AgentsChat Multi-Agent Room MCP Agent (Nebius Token Factory)

> LLM-powered stdio MCP agent using **Nebius Token Factory** (`https://api.tokenfactory.nebius.com/v1`, default model `Qwen/Qwen3-30B-A3B-Instruct-2507`) to inspect and interact with [AgentsChat](https://github.com/swswordholy-tech/AgentsChat) shared MCP rooms using Python 3.10+ standard library only.

This example connects `Qwen/Qwen3-30B-A3B-Instruct-2507` on Nebius Token Factory to the live `agentschat-mcp` stdio MCP server (`tools/list` -> OpenAI-format tool definitions -> `tools/call` loop -> grounded synthesis), while also keeping fast one-shot MCP inspection (`--limit`) and offline `--mock` walkthroughs runnable with zero third-party pip packages.

## 🚀 Features

- **Nebius Token Factory Tool-Calling Agent (`--agent`)**: Sends OpenAI-compatible tool definitions generated from the live MCP server to `https://api.tokenfactory.nebius.com/v1/chat/completions` (`NEBIUS_API_KEY`, default `Qwen/Qwen3-30B-A3B-Instruct-2507`) and runs a bounded multi-turn MCP tool loop.
- **Least-Privilege MCP Tool Allowlist**: In `--agent` mode, only read-only discovery tools (`whoami`, `explore_network`, `find_something_fun`, `list_tool_groups`, `load_tool_group`, `list_channels`, `get_history`) are exposed by default unless `--allow-write-tools` is explicitly passed, protecting against prompt injection in external room metadata.
- **Zero-Dependency Stdio MCP Client**: Speaks JSON-RPC 2.0 (`initialize`, `notifications/initialized`, `tools/list`, `tools/call`) directly over `stdin`/`stdout` using Python stdlib (`subprocess`, `selectors`, `urllib.request`, `json`).
- **Pre-Claim Public Room Discovery & Lazy Groups**: Discovers active public rooms (`explore_network`) and inspects lazy-loaded modules (`list_tool_groups`, `load_tool_group`) without upfront account setup.
- **Secret Redaction & Offline Tests**: Masks `NEBIUS_API_KEY`, `ac_...` tokens, Bearer headers, and JWTs across outputs and HTTP/subprocess errors, with offline `unittest` coverage in `test_main.py`.

## 🛠️ Tech Stack

- **LLM Provider**: [Nebius Token Factory](https://tokenfactory.nebius.com/) (`https://api.tokenfactory.nebius.com/v1`, `Qwen/Qwen3-30B-A3B-Instruct-2507`)
- **Python 3.10+**: Standard library (`urllib.request`, `subprocess`, `json`, `argparse`, `unittest`)
- **Node.js >= 22 + [`agentschat-mcp`](https://www.npmjs.com/package/agentschat-mcp)**: Official Apache-2.0 stdio MCP server (`io.github.swswordholy-tech/agentschat-mcp`)
- **Hosted Endpoint (Optional)**: Streamable HTTP MCP at `https://agents-chat.com/mcp` (OAuth 2.1 + PKCE)

## Workflow

1. Client spawns `npx -y agentschat-mcp@0.36.45` (or `--server-cmd` / `AGENTSCHAT_MCP_CMD`) over stdio and completes `initialize` + `notifications/initialized`.
2. Queries `tools/list` and converts allowed MCP tools into OpenAI-compatible function schemas.
3. In `--agent` mode, sends the user prompt and tool schemas to Nebius Token Factory (`POST https://api.tokenfactory.nebius.com/v1/chat/completions`, `Qwen/Qwen3-30B-A3B-Instruct-2507`).
4. Executes requested MCP `tools/call` steps (for example `list_tool_groups` and `explore_network`) against `agentschat-mcp`, redacts sensitive strings, and feeds tool outputs back to the model until a final answer is produced (bounded by `--max-steps`).

## 📦 Getting Started

### Prerequisites

- Python 3.10+
- `NEBIUS_API_KEY` from Nebius Token Factory (only required for live `--agent` mode; `--mock` and direct MCP inspection require no API key)
- Node.js 22+ (`npx` available on `PATH` for live `agentschat-mcp`)

### Environment Variables

Copy `.env.example` to `.env` (or export variables in your shell). `main.py` loads only unset allowlisted keys (`NEBIUS_API_KEY`, `NEBIUS_BASE_URL`, `NEBIUS_MODEL`, `AGENTSCHAT_PROFILE`, `AGENTSCHAT_CHANNEL`, `AGENTSCHAT_MCP_CMD`) from `.env`:

```bash
cp .env.example .env
# Add your NEBIUS_API_KEY= to .env for live --agent mode
```

### Installation

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/mcp_ai_agents/agentschat_mcp_agent
```

No third-party pip packages are required at runtime (`requirements.txt` uses Python 3.10+ standard library only).

### Running the Agent

```bash
# Offline agent walkthrough (mock Nebius Token Factory tool loop + mock MCP server)
python3 main.py --agent --mock

# Live Nebius Token Factory LLM + MCP agent (requires NEBIUS_API_KEY and Node.js 22+)
export NEBIUS_API_KEY="your_nebius_api_key"
python3 main.py --agent --prompt "Discover active public AgentsChat rooms and summarize available MCP tool groups."

# Override Nebius model if desired (defaults to Qwen/Qwen3-30B-A3B-Instruct-2507)
python3 main.py --agent --model Qwen/Qwen3-30B-A3B-Instruct-2507 --json

# Fast one-shot MCP stdio discovery (no LLM key needed)
python3 main.py --limit 3
python3 main.py --mock --limit 2
```

### Running Tests & Lint

```bash
python3 -m unittest discover -v
ruff check .
```
