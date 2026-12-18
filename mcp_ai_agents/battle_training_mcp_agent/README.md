# Battle Training Streamable HTTP MCP Agent

> A fail-closed Streamable HTTP Model Context Protocol (MCP) agent for `battle.training` with SSRF/DNS protection, least-privilege tool partitioning, and local JavaScript controller preflight validation — runnable keyless out of the box.

This project connects directly to the live remote Streamable HTTP MCP server at `https://api.battle.training/mcp` using the official MCP Python SDK (`mcp>=2.0` and `<2.0` compatible). It demonstrates how to consume a remote MCP endpoint safely without exposing financial tools or leaking credentials into tool arguments.

## 🚀 Features

- **Zero-Key Live Discovery & Starter Validation**: Runs `--probe` and `--validate-starter {armor,sub,air,space}` against `https://api.battle.training/mcp` with zero API keys required.
- **Strict HTTPS & DNS SSRF Protection**: Rejects non-HTTPS endpoints, embedded credentials, fragments, backslashes, control characters, raw IPv4/IPv6/mapped-IPv6/ambiguous-IPv4 literals, local/internal host suffixes, and non-global DNS answers (with explicit `--allow-insecure-local` loopback opt-in).
- **Fail-Closed Least-Privilege Tool Partitioning**:
  - Enables the **12 public read-only tools** by default (`get_started`, `controller_api`, `get_starter`, `get_starter_sub`, `get_rules`, `get_bot`, `get_ladder`, `list_matches`, `get_match`, `list_ladders`, `get_cup`, `get_live`).
  - Enables `whoami` only when `BATTLE_TRAINING_API_KEY` is configured.
  - Gates the **7 non-financial write tools** behind both `BATTLE_TRAINING_API_KEY` and `--enable-write-tools`.
  - **Permanently excludes** `set_payout_wallet` and any unrecognized remote tool names.
  - Strips inline `key` properties from every tool schema and refuses inline `key` arguments at runtime (credentials are sent exclusively via `Authorization: Bearer`).
- **Local JS Controller Preflight & SHA-256 Upload Gate**: Comment-, string-, and template-literal-aware JavaScript scanner enforcing the 262,144-byte size cap, required `tick(...)` entry point, forbidden host API checks, and SHA-256 gating before `upload_version`.
- **Optional LLM Scouting Briefing**: Pass `--summarize` with either `OPENAI_API_KEY` or `NEBIUS_API_KEY` to summarize live rules and onboarding docs while treating remote text strictly as untrusted data.

## 🛠️ Tech Stack

- **Python**: Core language (`>=3.10`)
- **MCP Python SDK (`mcp`)**: Remote Streamable HTTP transport (`httpx2` on `mcp>=2.0`, `httpx` fallback on `mcp<2.0`)
- **Rich**: Structured privilege partition tables and preflight panels
- **OpenAI Python SDK**: Optional OpenAI / Nebius Token Factory scouting briefing
- **python-dotenv**: Environment variable loading
- **Pytest + Ruff**: Deterministic offline unit tests and linting

## Workflow

```text
https://api.battle.training/mcp  (Streamable HTTP MCP)
        |
   validate_mcp_url() + resolve_and_verify_public_host()
        |
   open_mcp_session()            verify=True, follow_redirects=False, explicit timeouts
        |
   GuardedArenaClient.discover_tools()
        |-- 12 public read tools enabled (default)
        |-- whoami (only with BATTLE_TRAINING_API_KEY)
        |-- 7 write tools (only with key + --enable-write-tools)
        |-- set_payout_wallet & unknown tools permanently blocked
        |-- inline `key` stripped from schemas & rejected at runtime
        |
   validate_controller_js()      local JS preflight + SHA-256 ControllerUploadGate
        |
   Optional LLM Briefing         (--summarize, skipped cleanly without LLM key)
```

## 📦 Getting Started

### Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv) or `pip`
- API keys: **None required** for `--probe` and `--validate-starter`.
  - Optional: `BATTLE_TRAINING_API_KEY` for authenticated `whoami` or opted-in write tools.
  - Optional: `OPENAI_API_KEY` or `NEBIUS_API_KEY` for `--summarize`.

### Environment Variables

All environment variables are optional. If you want authenticated tools or LLM summaries, copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

```env
# Optional: enables whoami (and write tools when --enable-write-tools is passed)
BATTLE_TRAINING_API_KEY=""

# Optional: enables --summarize briefing (OpenAI or Nebius Token Factory)
OPENAI_API_KEY=""
NEBIUS_API_KEY=""
```

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/mcp_ai_agents/battle_training_mcp_agent
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

3. **Install dependencies:**

   - **Using `uv` (recommended):**

     ```bash
     uv sync
     ```

   - **Using `pip`:**

     ```bash
     pip install -r requirements.txt
     ```

## ⚙️ Usage

1. **Run a keyless discovery and starter controller preflight probe (Rich terminal output):**

   ```bash
   python main.py --probe --validate-starter armor
   ```

2. **Run with machine-readable JSON output across any theater (`armor`, `sub`, `air`, `space`):**

   ```bash
   python main.py --probe --validate-starter sub --json
   ```

3. **Generate an optional LLM scouting briefing (requires `OPENAI_API_KEY` or `NEBIUS_API_KEY`):**

   ```bash
   python main.py --probe --validate-starter armor --summarize
   ```

4. **Run the deterministic offline unit test suite:**

   ```bash
   pytest tests/test_battle_training_mcp_agent.py -v
   ```

## 📂 Project Structure

```text
battle_training_mcp_agent/
├── guard.py                                  # SSRF/DNS guard, tool partitioning, JS preflight, Streamable HTTP session
├── main.py                                   # CLI entry point, Rich tables, optional LLM briefing
├── tests/
│   └── test_battle_training_mcp_agent.py     # Deterministic offline pytest suite (network blocked)
├── .env.example                              # Optional environment variables template
├── pyproject.toml                            # Project metadata and dependencies
├── requirements.txt                          # pip-compatible dependency list
└── README.md                                 # Project documentation
```

## 🤝 Contributing

Contributions are welcome! Please see [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for guidelines.

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.
