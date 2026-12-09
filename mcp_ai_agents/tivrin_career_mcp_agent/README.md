# Tivrin Career & Job Market MCP Agent

> Query live open jobs, visa sponsorship opportunities, and employer-stated salary benchmarks across 28 global markets using Tivrin's hosted zero-auth Streamable HTTP MCP server.

An MCP-native career intelligence agent built with the official Python `mcp` SDK and OpenAI function calling. It discovers all 9 read-only tools exposed by `https://tivrin.com/mcp/public` without API keys or account setup, validates arguments against JSON Schema, and answers multi-step job search and compensation questions grounded directly in live role data (**500,000+ open roles**, **34,000+ employers**).

## 🚀 Features

- **Zero-Key Direct MCP Queries**: Discover tools (`--list-tools`), search global jobs (`--search`), inspect full job descriptions (`--job-id`), and check employer-stated role pay (`--salary`) without any LLM API key.
- **Global Market & Visa Filters**: Filter across 28 global markets (`IN`, `US`, `GB`, `DE`, `AE`, `SG`, `REMOTE`, and more) with native `visa_sponsored`, experience level, and display currency flags.
- **Schema-Validated Agent Loop**: Automatically converts all 9 MCP `inputSchema` definitions into OpenAI tool specs with local validation (enforcing `type`, `const`, `enum`, `required`, `additionalProperties`, `properties`, string/numeric/array constraints, and `allOf`/`anyOf`/`oneOf`/`not` combinators) plus configurable `--max-tool-calls` safety caps.
- **Deterministic Offline Tests**: Mocked `pytest` suite runs cleanly without live LLM credentials.

## 🛠️ Tech Stack

- **Python**: Core language (`>=3.11`)
- **MCP Python SDK (`mcp`)**: Streamable HTTP transport (`ClientSession`, `list_tools`, `call_tool`)
- **OpenAI Python SDK (`openai`)**: Multi-turn function calling over live MCP schemas (`OPENAI_MODEL` env-configurable)
- **Tivrin Public MCP (`https://tivrin.com/mcp/public`)**: Zero-auth Streamable HTTP MCP server (MIT open-source client/spec at [`Tivrin/tivrin-mcp-server`](https://github.com/Tivrin/tivrin-mcp-server))
- **python-dotenv**: Environment variable loading

## Workflow

```text
main.py (CLI / OpenAI Loop)
   |
   +--> streamable_http_client("https://tivrin.com/mcp/public")
   |       |
   |       +--> list_tools() --> 9 live zero-auth career & salary tools
   |       +--> validate_tool_arguments(schema)
   |       +--> call_tool(search_jobs / get_job / salary_for_role / list_fields)
   |
   +--> AsyncOpenAI (optional natural-language mode) --> Grounded response
```

## 📦 Getting Started

### Prerequisites

- Python 3.11+
- [uv](https://github.com/astral-sh/uv) or `pip`
- Optional API key for natural-language mode only:
  - [OpenAI API Key](https://platform.openai.com/) (not required for `--list-tools`, `--search`, `--salary`, `--fields`, or `--job-id`)

### Environment Variables

Copy `.env.example` to `.env`:

```env
MCP_SERVER_URL=https://tivrin.com/mcp/public
OPENAI_API_KEY="your-openai-api-key"
OPENAI_MODEL="gpt-4o-mini"
```

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/mcp_ai_agents/tivrin_career_mcp_agent
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows, use: .venv\Scripts\activate
   ```

3. **Install dependencies:**

   - **Using `uv` (recommended):**
     ```bash
     uv sync --extra dev
     ```
   - **Using `pip`:**
     ```bash
     pip install -r requirements.txt
     pip install "pytest>=8.0"
     ```

## ⚙️ Usage

1. **Run without an OpenAI key (direct live MCP queries):**

   ```bash
   python main.py --list-tools

   python main.py --search "python" --country DE --visa-sponsored --limit 3

   python main.py --salary "Backend Engineer" --country GB --currency GBP

   python main.py --salary-guide software --experience "3-7"
   ```

2. **Run full natural-language agent mode (`OPENAI_API_KEY` set):**

   ```bash
   python main.py "Find visa-sponsored Python jobs in Germany and summarize median pay for Senior Backend Engineers in Munich."
   ```

3. **Run offline unit tests:**

   ```bash
   pytest -v
   ```

## 📂 Project Structure

```text
tivrin_career_mcp_agent/
├── .env.example          # Environment variable template
├── README.md             # Project documentation
├── main.py               # Streamable HTTP MCP client + OpenAI agent loop
├── pyproject.toml        # Project dependencies & metadata
├── requirements.txt      # Pip dependency pin file
└── tests/
    └── test_main.py      # Deterministic offline pytest suite
```

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See the [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for more details.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

## 🙏 Acknowledgments

- [Tivrin Public MCP](https://tivrin.com/connector) for hosting the zero-auth Streamable HTTP career intelligence server.
- [Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk) for the `mcp` Streamable HTTP client implementation.
