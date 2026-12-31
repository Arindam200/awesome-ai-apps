# Diaphano Data MCP Server & Agent Example

> A lightweight Python MCP server and CLI client connecting AI agents (Claude Desktop, Cursor, or custom MCP hosts) to live prediction-market spreads, SEC Form 4 insider filings, SAM.gov federal RFPs, and Y Combinator companies.

`diaphano_data_mcp` exposes four live, read-only tools over the Model Context Protocol (`FastMCP` over stdio) backed by the public [Diaphano API](https://diaphano.us/api/). No API key is required to run the free tier (up to 15 rows per endpoint).

## Features

- **4 Live MCP Tools** (`python agent.py --mcp`):
  - `get_prediction_spreads`: matched Polymarket × Kalshi spreads with executable spread and Kalshi taker fee math.
  - `get_sec_insiders`: recent SEC Form 4 insider filings with ticker, transaction code (`P`/`S`), and minimum USD value filters.
  - `search_federal_rfps`: active SAM.gov federal contract solicitations filtered by keyword, NAICS code, or set-aside.
  - `search_yc_companies`: Y Combinator company directory filtered by keyword, batch, or hiring status.
- **Zero-Key CLI Mode** (`python agent.py`): uses only the Python standard library to query all four live endpoints and print formatted summaries or JSON.
- **Optional Higher Limits**: setting `DIAPHANO_API_KEY` (sent via `X-API-Key`) raises the row cap from `15` to `500` rows per request.

## Tech Stack

- **Python 3.10+**: core language (stdlib `urllib` for HTTP requests; zero third-party deps needed for CLI mode)
- **Model Context Protocol (`mcp` / `FastMCP`)**: stdio MCP server implementation for AI agent hosts
- **Diaphano REST API (`https://diaphano.us/api/v1`)**: live JSON endpoints for spreads, insiders, RFPs, and YC companies

## Workflow

1. An MCP client (such as Claude Desktop or Cursor) invokes a tool like `get_prediction_spreads` or `search_federal_rfps` over stdio.
2. `agent.py` validates and clamps the requested `limit` (`<= 15` without an API key, `<= 500` with `DIAPHANO_API_KEY`).
3. It fetches live JSON from `https://diaphano.us/api/v1/<dataset>` using the optional `X-API-Key` header.
4. Structured JSON is returned directly to the calling agent (or printed as a summary table / JSON in CLI mode).

## Getting Started

### Prerequisites

- Python 3.10+
- `pip` or `uv` (only required to install `mcp` for `--mcp` server mode)

### Environment Variables

No environment variables are required for free-tier access. To raise row limits, copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

```env
DIAPHANO_API_KEY=""
```

Leaving `DIAPHANO_API_KEY` empty keeps free-tier access enabled (up to 15 rows per endpoint; no key is required). To raise the limit to 500 rows per request, replace the empty value with your actual API key.

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/mcp_ai_agents/diaphano_data_mcp
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

3. **Install dependencies (for MCP server mode):**

   ```bash
   pip install -r requirements.txt
   ```

## Usage

### 1. Run Live CLI Mode (no install or API key needed)

```bash
# Query all 4 live datasets (3 rows each)
python3 agent.py

# Query a single dataset with filters
python3 agent.py --dataset insiders --code P --limit 5
python3 agent.py --dataset rfps --q "software" --limit 5
python3 agent.py --dataset yc --batch "Summer 2013" --limit 5

# Raw JSON output
python3 agent.py --dataset spreads --limit 3 --json
```

### 2. Run as an MCP Server (stdio)

```bash
python3 agent.py --mcp
```

### 3. Connect from Claude Desktop or Cursor

Add the following entry to your MCP client configuration (updating **both** the virtualenv Python path and the path to `agent.py` to match your installation):

```json
{
  "mcpServers": {
    "diaphano-data": {
      "command": "/path/to/awesome-ai-apps/mcp_ai_agents/diaphano_data_mcp/.venv/bin/python",
      "args": ["/path/to/awesome-ai-apps/mcp_ai_agents/diaphano_data_mcp/agent.py", "--mcp"]
    }
  }
}
```

- On **Windows**, set `"command"` to `C:/path/to/awesome-ai-apps/mcp_ai_agents/diaphano_data_mcp/.venv/Scripts/python.exe` and use JSON-safe separators (`/` or `\\`) when updating both `"command"` and `"args"` paths.
- Leave `env` omitted when loading `DIAPHANO_API_KEY` from `.env` (an empty `"DIAPHANO_API_KEY": ""` override prevents `load_dotenv()` from picking up your `.env` value). If you prefer configuring the key directly in the client config instead of `.env`, add `"env": { "DIAPHANO_API_KEY": "your-real-key" }`.

## Project Structure

```text
diaphano_data_mcp/
├── .env.example      # Optional DIAPHANO_API_KEY template
├── agent.py          # Runnable CLI client + FastMCP stdio server
├── requirements.txt  # MCP server dependency (`mcp>=1.2.0,<2`)
└── README.md         # Setup and usage documentation
```

## Related Resources

- Diaphano API Docs & OpenAPI: https://diaphano.us/api/
- Live PredSpread Terminal: https://diaphano.us/markets/
- Kalshi Fee Calculator: https://diaphano.us/tools/kalshi-fee-calculator/
- Companion MCP Repository: https://github.com/Auren1c/diaphano-data-mcp

## Contributing

Contributions are welcome! Please see the repository's [CONTRIBUTING.md](../../CONTRIBUTING.md).

## License

MIT License — see the repository's [LICENSE](../../LICENSE) file for details.

## Acknowledgments

- Built with the [Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk).
- Structured datasets served by [Diaphano Data](https://diaphano.us).
