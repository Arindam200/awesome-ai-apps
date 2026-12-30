![Factory floor](./assets/factory_floor.png)

# Deep Agents Software Factory

> A small software factory you can run on your laptop: three LangChain Deep Agents fix a backlog in parallel, a gate made of plain code decides what merges, and a person approves the risky changes.

A **software factory** gives a queue of work to many coding agents at once, and lets something that isn't an agent decide which of their changes ship. This one runs on [LangChain Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) with DeepSeek V4.1 Flash on [Nebius Token Factory](https://dub.sh/nebius), with optional tracing in [LangSmith](https://smith.langchain.com).

## 📦 Getting Started

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), git and a [Nebius Token Factory](https://dub.sh/nebius) API key.

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/advance_ai_agents/deep_agents_software_factory
uv sync
cp .env.example .env      # add your NEBIUS_API_KEY
uv run app.py             # opens the factory page in your browser
```

Tick the tickets, press **Run factory**, and watch the workers, the gate and the lessons live. No key yet? Press **▶ Replay recorded run** to watch a real recorded run.

## ⚙️ Usage

```bash
uv run app.py                   # browser: live factory page, or replay a recorded run
uv run main.py                  # terminal: all six tickets, three workers
uv run main.py --issues 2,5     # only some tickets
uv run main.py --auto-approve   # don't stop to ask about payments code
uv run main.py --plain          # the baseline: one plain Deep Agent, no gate
uv run pytest                   # offline tests, no API key needed
```

Every run is saved in `runs/<time>-<mode>/`: the repo the agents worked on, `events.jsonl`, `lessons.md` and `summary.json`.

### Environment Variables

Only `NEBIUS_API_KEY` is required. Everything else is optional (see `.env.example`):

| Variable | What it does |
|---|---|
| `MODEL_ID`, `PRICE_*` | Another Token Factory model, and its prices for the cost numbers |
| `REASONING_EFFORT` | How long the model thinks before each step (default `none`) |
| `WORKERS` | Agents working at once (default 3) |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_ENDPOINT` | Trace every worker attempt in LangSmith, no code changes |
| `LANGSMITH_AGENT_ID`, `LANGSMITH_AGENT_ENVIRONMENT` | Where traces go in an agent-based workspace (use `LANGSMITH_PROJECT` in a project-based one) |

Get a LangSmith key at [smith.langchain.com](https://smith.langchain.com) under **Settings → API Keys**. Each attempt shows up as its own trace, like `ISSUE-1 attempt 2`.

## 🚀 Features

- **Parallel workers:** three Deep Agents, each in its own git worktree, so they never overwrite each other.
- **A gate made of plain code:** app code only → up to date with main → existing tests pass → hidden checks pass.
- **Hidden checks:** tests the workers can't see or edit. They hold the shop's rules that short tickets leave out.
- **Feedback like a bug report:** "`apply_discount(40.0, 'save10')` should give 36.0, got 40.0", never the test itself.
- **Merge conflicts handled:** the second change is redone on the latest main, without costing the worker an attempt.
- **A person for risky files:** changes to `shop/pricing.py` wait for **Approve** or **Reject**.
- **Lessons memory:** every rejection becomes a one-line lesson that later attempts read.

## Workflow

1. Each run copies `demo_app/` (a small bookshop) into a fresh git repo and gives every ticket its own worktree.
2. Up to three workers fix tickets at once. When one finishes, its change goes to the gate.
3. A failed change goes back with symptoms and a new lesson; after 3 rejections, a person takes over.
4. A passing change merges into main, after approval if it touches a risky file.
5. At the end, every hidden test runs on the final main branch to score the run.

## 📊 Results

Same model, tools and six tickets, 3 runs each, scored with every hidden test on the final main branch:

| | Plain Deep Agent | Factory |
|---|---|---|
| Tickets really fixed | 2 / 18 | **17 / 18** |
| Broken changes shipped as done | 16 | **0** |
| Avg time / cost per run | 46s / $0.006 | 151s / $0.027 |

The one ticket the factory didn't fix went back to a person instead of being merged.

## 🔧 Use it on your own code

Point it at your repo instead of `demo_app/`, write your tickets in `backlog.py`, use your test command, and list your risky files in `RISKY_PATHS`. Then write the hidden checks: they define what "done" means, and the factory is only as good as they are.

## 🛠️ Tech Stack

- **[LangChain Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview):** each worker's agent loop, file tools, permissions and middleware
- **[Nebius Token Factory](https://dub.sh/nebius):** `deepseek-ai/DeepSeek-V4.1-Flash-1017` through `ChatNebius` from [langchain-nebius](https://github.com/nebius/langchain-nebius)
- **[LangSmith](https://smith.langchain.com) (optional):** a trace for every worker attempt
- **git worktrees, pytest, [Rich](https://github.com/Textualize/rich)** and the Python standard library for the browser page

## 📂 Project Structure

```
deep_agents_software_factory/
├── app.py / main.py   # browser and terminal front ends
├── backlog.py         # the six tickets and the files that need approval
├── config.py          # model, prices, limits
├── factory/           # line (queue, workers, approvals, lessons), worker, gate, git workspace, events
├── demo_app/          # the bookshop the factory works on, copied fresh each run
├── hidden_tests/      # one file per ticket, never seen by the workers
├── sample_run/        # the recorded run behind the replay button
├── ui/index.html      # the factory page
└── tests/             # offline tests
```

## 🤝 Contributing

Contributions are welcome. See the repository's [CONTRIBUTING.md](../../CONTRIBUTING.md).

## 📄 License

Part of [Awesome AI Apps](https://github.com/Arindam200/awesome-ai-apps), under the same [MIT License](../../LICENSE).
