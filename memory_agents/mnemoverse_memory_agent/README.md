![Demo](./assets/demo.png)

# Mnemoverse Memory Agent

> A project assistant that reorders its recall after it is told which memory helped.

The example makes three Mnemoverse calls: `write`, `read` and `feedback`. After the agent
uses a recalled memory, `feedback` reports how that memory worked out, and the next recall
comes back in a different order.

The script plays three sessions of the same assistant, a few days apart. On Monday it writes
down five decisions from a call. On Thursday someone asks how the team ships a release, and
the assistant recalls what it knows and answers with a model hosted on Nebius Token Factory.
Then the script marks the note that helped; in a real app that signal would come from a
thumbs-up or a test that passed. On Friday the same question is asked again, and the
recall order has moved.

In the run shown above, one outcome report moved the release checklist note from second
place to first. The hotfix note, which was not marked, kept its score; the migrations note,
which came back in the same recall, moved up slightly. Your scores will differ, but the
marked note should move up.

## 🚀 Features

- **Outcome feedback**: `write`, `read`, then `feedback` with the outcome of using what came back.
- **The service keeps the new order**: the outcome is stored as the memory's `valence`, so a later run reads the new order.
- **Before and after on screen**: the script prints the recall order and scores before and after `feedback`, then a table of what changed.
- **Query concepts**: the script prints the concepts the service pulled out of "how do we ship a release?" and the related ones it added; `feedback` uses them, see Workflow.
- **Runs without a model key**: the answering step is optional, and the script prints a note when it skips it.
- **Separate namespace**: memories go to `project:release-assistant-demo`; set `MNEMOVERSE_DEMO_DOMAIN` to use another one.

## 🛠️ Tech Stack

- **Python**: 3.10 or newer
- **Mnemoverse Python SDK**: memory service client, `pip install mnemoverse`, MIT licensed
- **Nebius Token Factory**: model access for the answering step, through the OpenAI-compatible API
- **Rich**: tables and panels in the terminal
- **python-dotenv**: environment loading

## Workflow

```text
Session 1 (Monday)     write()      five decisions, each with concepts
                           |
Session 2 (Thursday)   read()       recall ranked by relevance
                           |
                       model call   answer built only from the recalled notes
                           |
                       feedback()   "this one helped", outcome 1.0
                           |
Session 3 (Friday)     read()       same question, new order
```

`feedback` takes the ids of the memories you used, an outcome from -1.0 to 1.0, and the
query concepts that retrieved them. Passing the query concepts lets the service link the
question to the concepts of the memories you rated.

## 📦 Getting Started

### Prerequisites

- Python 3.10 or newer
- [uv](https://github.com/astral-sh/uv) or pip
- API keys:
  - [Mnemoverse](https://console.mnemoverse.com) for memory; the free tier and its limits are on the [pricing page](https://mnemoverse.com/pricing).
  - [Nebius Token Factory](https://tokenfactory.nebius.com) for the model. Optional: without it the script runs the memory loop and skips the answering step.

### Environment Variables

Copy `.env.example` to `.env` and fill it in:

```env
MNEMOVERSE_API_KEY="your_mnemoverse_api_key_here"
NEBIUS_API_KEY="your_nebius_api_key_here"
```

`NEBIUS_MODEL` is optional and defaults to `Qwen/Qwen3-30B-A3B-Instruct-2507`; any chat model on Token Factory works.

`MNEMOVERSE_DEMO_DOMAIN` is optional. It sets the namespace the example writes into. Use a
new name to see the first reordering again on a key that has already run the script.

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/memory_agents/mnemoverse_memory_agent
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows, use: .venv\Scripts\activate
   ```

3. **Install dependencies:**

   - **Using `uv` (recommended):**

     ```bash
     uv sync
     ```

   - **Using `pip`:**

     ```bash
     pip install mnemoverse openai python-dotenv rich
     ```

## ⚙️ Usage

```bash
python main.py
```

The first run writes the five decisions and then walks through the loop. Later runs skip the
writing, because the memories are already there. On a later run the order may stay the same,
since the earlier rating is still stored; the script prints a note saying so. To start over,
set `MNEMOVERSE_DEMO_DOMAIN` to a new name.

## 📂 Project Structure

```text
mnemoverse_memory_agent/
├── assets/
│   └── demo.png          # Screenshot of a run
├── .env.example          # Environment variable template
├── main.py               # The three sessions
├── pyproject.toml        # Dependencies
└── README.md             # This file
```

## Notes

- The screenshot above is a first run on a new Mnemoverse account, with the answer from a model on Nebius Token Factory.
- The memory engine is a hosted service, so the example needs an API key and an internet connection.
- Disclosure: I work on Mnemoverse.

## 🤝 Contributing

Open a pull request; the guidelines are in
[CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md).

## 📄 License

This project is licensed under the MIT License, see the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

## 🙏 Acknowledgments

- [Nebius Token Factory](https://tokenfactory.nebius.com) for model access.
- [Rich](https://github.com/Textualize/rich) for the terminal output.
