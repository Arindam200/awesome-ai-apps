![Demo Screenshot](./assets/demo.png)

# AI Workout Planner MCP Agent

> Build equipment-filtered weekly workout splits with audited form cues, exercise swaps, and looping 3D preview clips over MoveKit's keyless remote MCP server.

A runnable Model Context Protocol (MCP) agent that connects over Streamable HTTP to [MoveKit's public catalog MCP server](https://movekit.com/mcp/catalog) (hundreds of looping 3D H.264 MP4 exercise animations from MoveKit's growing catalog, 16 muscle groups, and audited form cues). No MoveKit API key is required. An optional OpenAI-compatible LLM step writes a short progression and warm-up brief grounded in the exact exercises retrieved from MCP, and skips cleanly if no LLM key is configured.

## 🚀 Features

- **Zero-Key MCP Discovery & Planning**: Connects directly to `https://movekit.com/mcp/catalog` using the official Python `mcp` SDK (`list_tools`, `list_filters`, `search_exercises`, `get_exercise_cues`, `find_alternatives`).
- **Equipment-Filtered Weekly Splits**: Generates `push-pull-legs`, `upper-lower`, or `full-body` schedules for goals like `hypertrophy`, `strength`, or `conditioning`, deduplicated across days.
- **Anchor Lift Spotlight**: Pulls step-by-step form cues, common mistakes, and same-muscle swap alternatives for the lead compound movement.
- **Optional LLM Coaching Brief**: Supports any OpenAI-compatible provider via `OPENAI_API_KEY`, `OPENAI_MODEL`, and `OPENAI_BASE_URL`, with graceful fallback when unconfigured.
- **Offline Unit Tests**: Deterministic `pytest` suite mocking MCP and OpenAI calls.

## 🛠️ Tech Stack

- **Python**: Core language (3.10+)
- **MCP Python SDK (`mcp`)**: Streamable HTTP client for `https://movekit.com/mcp/catalog`
- **Rich**: Structured terminal tables and spotlight panels
- **OpenAI Python SDK**: Optional LLM progression brief (any OpenAI-compatible endpoint)
- **pytest**: Offline unit tests

## Workflow

1. Opens a Streamable HTTP MCP session to `https://movekit.com/mcp/catalog` with zero authentication.
2. Runs `list_tools()` and `list_filters()` to inspect available tools and catalog taxonomy counts.
3. Queries `search_exercises` per target muscle group and equipment filter, prioritizing primary-muscle matches and avoiding duplicates across training days.
4. Calls `get_exercise_cues` and `find_alternatives` on the anchor lift to display form guidance and swap options.
5. Optionally sends the assembled schedule to an OpenAI-compatible model (`OPENAI_MODEL`) for a concise warm-up and progression brief.

## 📦 Getting Started

### Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv) or `pip`
- Optional: an `OPENAI_API_KEY` (or any OpenAI-compatible key + `OPENAI_BASE_URL`) for the progression brief

### Environment Variables

Copy `.env.example` to `.env` if you want to enable the optional LLM brief:

```env
OPENAI_API_KEY="your_openai_api_key_here"
OPENAI_MODEL="gpt-4o-mini"
MOVEKIT_MCP_URL="https://movekit.com/mcp/catalog"
```

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/mcp_ai_agents/ai_workout_planner_mcp_agent
   ```

2. **Install dependencies:**

   - **Using `uv` (recommended):**
     ```bash
     uv sync
     ```
   - **Using `pip`:**
     ```bash
     python -m venv .venv
     source .venv/bin/activate
     pip install -e .
     ```

## ⚙️ Usage

Use `uv run ...` with `uv`, or activate `.venv` and run `python ...` / `pytest` directly if you installed with `pip`.

1. **Run the weekly planner with zero API keys:**

   ```bash
   # With uv
   uv run python main.py --split push-pull-legs --equipment Dumbbell --goal hypertrophy --no-llm

   # With pip (.venv active)
   python main.py --split push-pull-legs --equipment Dumbbell --goal hypertrophy --no-llm
   ```

2. **Try other splits, goals, or JSON output:**

   ```bash
   uv run python main.py --split upper-lower --equipment Barbell --goal strength --no-llm
   uv run python main.py --split full-body --equipment any --json --no-llm

   # With pip (.venv active)
   python main.py --split upper-lower --equipment Barbell --goal strength --no-llm
   python main.py --split full-body --equipment any --json --no-llm
   ```

3. **Enable the optional LLM progression brief:**

   ```bash
   export OPENAI_API_KEY="your_openai_api_key_here"
   uv run python main.py --split push-pull-legs --equipment Dumbbell
   # or with pip (.venv active):
   python main.py --split push-pull-legs --equipment Dumbbell
   ```

4. **Run the offline unit tests:**

   ```bash
   # With uv
   uv run pytest -v

   # With pip (.venv active)
   pip install pytest
   pytest -v
   ```

## 📂 Project Structure

```
ai_workout_planner_mcp_agent/
├── assets/
│   └── demo.png            # Terminal output screenshot from a live MCP run
├── tests/
│   └── test_planner.py     # Offline deterministic unit tests
├── .env.example            # Safe environment variable template
├── main.py                 # Rich CLI entrypoint
├── planner.py              # Streamable HTTP MCP client, split builder, optional LLM brief
├── pyproject.toml          # Project metadata and dependencies
└── README.md               # Project documentation
```

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for details.

## 📄 License

This project is licensed under the MIT License. See the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

## 🙏 Acknowledgments

- [Model Context Protocol](https://modelcontextprotocol.io/) for the open tool protocol and Python SDK.
- [MoveKit](https://movekit.com/docs) for the keyless public exercise catalog MCP server (public preview MP4s are watermarked for development and staging; workout plans are informational and not medical advice).
