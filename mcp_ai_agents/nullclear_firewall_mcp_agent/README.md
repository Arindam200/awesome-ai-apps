# 🛡️ NullClear Pre-Sign Firewall MCP Agent

> A fail-closed Web3 pre-sign transaction firewall CLI agent over Streamable HTTP MCP.

This example demonstrates how an autonomous agent can connect to a remote Streamable HTTP MCP server (`https://api.nullclear.dev/mcp` by default, or any compatible endpoint via `NULLCLEAR_MCP_URL`), discover security tools dynamically, screen tokens and raw transaction calldata across 7 chains (`base`, `eth`, `arbitrum`, `optimism`, `polygon`, `bsc`, `solana`), and enforce a deterministic fail-closed policy gate before signing.

## 🚀 Features

- **Streamable HTTP MCP client**: Completes the MCP `2025-03-26` lifecycle (`initialize` + `notifications/initialized`), handles both JSON and multi-line/batched SSE responses, and discovers tools via `tools/list`.
- **Deterministic fail-closed policy gate**: Enforces `ALLOW` / `WARN` / `BLOCK` in Python (`enforce_firewall_policy`) rather than prompt instructions. Any `ABORT_*` verdict, unapproved `CAUTION_HIGH_RISK`, or malformed payload exits with code `2`.
- **Optional LLM risk briefing (`--explain`)**: Uses any OpenAI-compatible model to summarize an already-enforced verdict; model errors warn on `stderr` without altering the deterministic exit code.
- **Offline unit test suite**: Deterministic `unittest` coverage with zero network calls or API keys required.

## 🛠️ Tech Stack

- **Python 3.10+**: Core runtime and CLI (`argparse`)
- **MCP (Streamable HTTP, JSON-RPC 2.0)**: Tool discovery and remote tool invocation
- **httpx**: HTTP client transport (with standard-library `urllib` fallback)
- **python-dotenv**: Local `.env` loading
- **OpenAI Python SDK**: Optional `--explain` risk briefings via any OpenAI-compatible endpoint

## Workflow

```text
Agent / CLI
   │
   ├─ 1. MCP Handshake & Discovery (initialize -> notifications/initialized -> tools/list)
   ├─ 2. Pre-Sign Checks (nullclear_scan_token / nullclear_preflight_guard)
   ├─ 3. Deterministic Fail-Closed Gate (ALLOW / WARN -> exit 0, BLOCK -> exit 2)
   └─ 4. Optional LLM Risk Briefing (--explain via OPENAI_API_KEY, isolated from exit status)
```

## 📦 Getting Started

### Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv) (recommended) or `pip`
- Optional: an OpenAI-compatible API key if you want to run `--explain`

### Environment Variables

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

```env
NULLCLEAR_MCP_URL=https://api.nullclear.dev/mcp
NULLCLEAR_API_KEY=
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini
OPENAI_BASE_URL=
```

Tool discovery and deterministic firewall checks work against the default public endpoint with no keys configured. Set `OPENAI_API_KEY` only if you want `--explain` summaries.

### Installation

1. **Navigate to the project directory:**

   ```bash
   cd mcp_ai_agents/nullclear_firewall_mcp_agent
   ```

2. **Install dependencies:**

   - **Using `uv` (recommended):**
     ```bash
     uv sync
     ```
     Run all commands below with `uv run python ...` (or activate `.venv` first: `source .venv/bin/activate` on macOS/Linux, `.venv\Scripts\activate` on Windows) so `httpx`, `openai`, and `python-dotenv` are loaded from the synced environment.

   - **Using `venv` + `pip`:**
     ```bash
     python -m venv .venv
     source .venv/bin/activate  # On Windows: .venv\Scripts\activate
     pip install -e .
     ```

## ⚙️ Usage

### 1. Discover live MCP tools

```bash
uv run python main.py --list-tools
```

### 2. Run the 3-step walkthrough

```bash
uv run python main.py --walkthrough
```

### 3. Scan a token or guard raw transaction calldata

```bash
# Token audit on Base
uv run python main.py --scan-token base 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913

# 1-call pre-sign guard on raw EVM calldata (exits 2 if blocked)
uv run python main.py --guard base \
  --to 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913 \
  --data 0x095ea7b3000000000000000000000000dead00000000000000000000000000000000deadffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff
```

### 4. Optional LLM risk briefing

Configure `OPENAI_API_KEY` (and optionally `OPENAI_MODEL` / `OPENAI_BASE_URL`) in `.env`, then pass `--explain`:

```bash
uv run python main.py --walkthrough --explain
```

## 🧪 Testing

Run the deterministic offline unit tests (no network or API keys required):

```bash
uv run python -m unittest discover -s tests -v
```

## 📂 Project Structure

```text
nullclear_firewall_mcp_agent/
├── .env.example        # Environment variable template
├── README.md           # Setup, architecture, and usage guide
├── main.py             # Streamable HTTP MCP client, policy gate, and CLI
├── pyproject.toml      # Project metadata and dependencies
└── tests/
    └── test_main.py    # Offline unit tests
```
