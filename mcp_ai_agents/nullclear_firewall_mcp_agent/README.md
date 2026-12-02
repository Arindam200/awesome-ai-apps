# 🛡️ NullClear Pre-Sign Firewall MCP Agent

A fail-closed Web3 pre-sign security firewall agent connected to [NullClear's hosted Streamable HTTP MCP server](https://github.com/Nullclear-Protocol/nullclear) (`https://api.nullclear.dev/mcp`). It screens tokens, smart contracts, and raw transaction calldata across **7 chains** (`base`, `eth`, `arbitrum`, `optimism`, `polygon`, `bsc`, `solana`) before an autonomous agent signs or broadcasts.

## Architecture

```text
Agent / CLI
   │
   ├─ 1. MCP Initialize & Discover (Streamable HTTP -> https://api.nullclear.dev/mcp)
   ├─ 2. Pre-Sign Forensics (nullclear_scan_token / nullclear_preflight_guard)
   ├─ 3. Deterministic Fail-Closed Gate (ALLOW / WARN / BLOCK -> exit 0 or 2)
   └─ 4. Optional LLM Risk Briefing (any OpenAI-compatible model via OPENAI_API_KEY)
```

Safety enforcement happens in deterministic Python (`enforce_firewall_policy`) rather than prompt instructions: any `ABORT_*` verdict, unapproved `CAUTION_HIGH_RISK`, or malformed payload is blocked fail-closed.

## Setup

Requires Python 3.10+:

```bash
cd mcp_ai_agents/nullclear_firewall_mcp_agent
uv sync
# or: pip install -e .
cp .env.example .env
```

## Quickstart (Zero API Keys Required)

NullClear's remote MCP server offers 10 free forensic requests/day/IP with zero keys required.

### 1. Discover all live MCP tools

```bash
python main.py --list-tools
```

### 2. Run the live 3-step protocol walkthrough

```bash
python main.py --walkthrough
```

### 3. Scan a token or guard raw transaction calldata

```bash
# Token audit on Base
python main.py --scan-token base 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913

# 1-call pre-sign guard on raw EVM calldata (exits 2 if blocked)
python main.py --guard base \
  --to 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913 \
  --data 0x095ea7b3000000000000000000000000dead00000000000000000000000000000000deadffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff
```

### 4. Optional LLM Risk Briefing

Set `OPENAI_API_KEY` (and optionally `OPENAI_MODEL` / `OPENAI_BASE_URL`) in `.env` and pass `--explain`:

```bash
python main.py --walkthrough --explain
```

## Offline Tests

Run the deterministic offline unit test suite (zero network or API keys required):

```bash
python -m unittest discover -s tests -v
```
