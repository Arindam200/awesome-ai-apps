# Software Factory: spec in, tested code out

> A small software factory on [Nebius Token Factory](https://dub.sh/nebius). Give it a ten-line idea. Agents write the spec, hidden acceptance scenarios and the code, a judge scores what the program actually does, and the line loops until the hidden scenarios pass or hands the run back to you.

A coding agent is one worker. A software factory is the line around the workers: stations, handoffs, checks that decide what moves forward, and rules for when to stop. This project is a compact, readable version of the patterns used by StrongDM's [Software Factory](https://factory.strongdm.ai/) and Stripe's [Minions](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents): holdout scenarios the builder can't see, a satisfaction score instead of a green test suite, a blueprint that mixes agent stations with plain-code stations, capped feedback loops, and a different model for each station.

## 🚀 Features

- **Seed to spec**: Kimi K3.1 Pro turns a short idea into a precise, testable `SPEC.md` with exact output formats, error messages and exit codes
- **Holdout scenarios**: GLM-5.3 writes end-to-end scenarios from the spec alone. They live in `holdout/`, outside the builder's workspace, and the builder's file tools refuse any path outside it
- **Sealed scenarios**: every third scenario is scored but never turned into feedback, so you always have one honest number
- **A real coding agent**: DeepSeek V4.1 Flash writes the code and its own unit tests with `list_files`, `read_file`, `write_file`, `run_tests` and `run_app`, reproduces each QA symptom as a failing test before fixing it, and gets interrupted if it repeats the same commands without changing anything
- **Shift-left checks**: `ruff` and the builder's unit tests must pass before any judge tokens are spent
- **Sandboxed clean rooms**: each scenario runs in a fresh folder inside a sandbox: on macOS, a deny-by-default `sandbox-exec` profile with no network, no programs but Python, no writes outside the folder and no reads in your home folder; elsewhere, Docker with no network, no capabilities and a non-root user. It refuses to run model-written code unsandboxed unless you opt in
- **Satisfaction, not green**: GLM-5.3 Flash judges each trajectory against the spec in two passes: first it checks the scenario itself, recomputing every expected value, then it judges the program. Scenarios that contradict the spec are flagged and left out of the score
- **Hard gates**: a hang or a crash in any scenario blocks shipping whatever the score, and is reported back by command name only, so even sealed scenarios can report one without leaking inputs
- **Symptoms-only feedback**: failed scenarios come back to the builder as short bug reports, never as the scenario itself
- **Capped loops and hand-back**: up to 2 reworks after failed checks and 3 QA rounds, then the run goes back to a human with `REPORT.md`
- **Model stylesheet and cost ledger**: one model per station, every call priced from the live Token Factory catalog, including cached input
- **Two front ends**: a Rich terminal CLI and a Streamlit factory floor that runs the line live or replays a past run

## 🛠️ Tech Stack

- **Python 3.10+**
- **OpenAI Python SDK** pointed at the Token Factory OpenAI-compatible API
- **Nebius Token Factory**: Kimi K3.1 Pro, GLM-5.3, DeepSeek V4.1 Flash, GLM-5.3 Flash
- **Ruff**: the lint gate
- **Rich** and **Streamlit**: terminal and web UIs
- No agent framework: the blueprint is a list of stations and the loop is plain Python, so every pattern is visible

## Workflow

```mermaid
flowchart LR
    S[Seed] --> SP["spec<br/>Kimi K3.1 Pro"]
    SP --> SC["scenarios<br/>GLM-5.3"]
    SC --> H[(holdout/)]
    SP --> B["build<br/>DeepSeek V4.1 Flash"]
    B --> C["checks<br/>ruff + unit tests"]
    C -- fail --> B
    C --> V["validate<br/>clean rooms"]
    H -.-> V
    V --> J["judge<br/>GLM-5.3 Flash"]
    J --> G{gate}
    G -- "satisfaction >= 0.9, no hangs or crashes" --> D[ship: dist/ + REPORT.md]
    G -- "QA notes (symptoms only)" --> B
    G -- "out of rounds" --> HB[hand back to a human]
```

| Station | Kind | Model | Does |
|---|---|---|---|
| spec | agent | Kimi K3.1 Pro | seed -> `SPEC.md` |
| scenarios | agent | GLM-5.3 | `SPEC.md` -> hidden holdout scenarios |
| build | agent | DeepSeek V4.1 Flash | `SPEC.md` + QA notes -> code and unit tests |
| checks | code | none | lint + the builder's own tests, before QA |
| validate | code | none | play every scenario in a clean room |
| judge | agent | GLM-5.3 Flash | score each trajectory -> satisfaction |
| gate | code | none | ship (satisfaction >= 0.9 and no hangs or crashes), loop with QA notes, or hand back |

### Why these models

- **Spec, Kimi K3.1 Pro**: one call that every later station depends on, so it gets the strongest reasoner (`reasoning_effort=low`, about 45 s)
- **Scenarios, GLM-5.3**: a different lab from the builder, so it is less likely to share the builder's blind spots
- **Build, DeepSeek V4.1 Flash**: an agent loop resends the whole history every turn, so speed and the $0.006 per 1M cached input price matter. It runs with `reasoning_effort=none`: at `low` and `minimal` it reasoned through 16k tokens before writing a file
- **Judge, GLM-5.3 Flash**: ten short parallel calls per round with the same spec as prefix

### What a run looks like

One real run of the default seed (`seeds/expense_splitter.md`, 11 lines), prices on 2026-11-17:

- **spec**: Kimi K3.1 Pro wrote a 210-line `SPEC.md` in 67 s: four commands, exact output formats, a ten-row error table, the leftover-cent rule and a fewest-payments algorithm
- **scenarios**: GLM-5.3 wrote 10 hidden scenarios, 3 of them sealed, including a corrupted-data-file scenario with its starting file
- **build**: DeepSeek V4.1 Flash wrote a 408-line `app.py` and 16 unit tests in 14 tool calls. 84% of its input tokens were billed at the cached price
- **checks**: lint clean, 16/16 unit tests passing
- **validate + judge**: 50 commands in clean rooms, satisfaction 1.00 (10/10), sealed 1.00, nothing flagged, no hangs or crashes
- **Result**: shipped in round 1, **$0.098**, 3 min 11 s

| Station | Model | Calls | Cost |
|---|---|---|---|
| spec | Kimi K3.1 Pro | 1 | $0.042 |
| scenarios | GLM-5.3 | 1 | $0.030 |
| build | DeepSeek V4.1 Flash | 14 | $0.018 |
| judge | GLM-5.3 Flash | 10 | $0.008 |

Earlier runs are why the factory looks the way it does:

- A run was **handed back** after three rounds at 0.82 because two hidden scenarios were wrong (one forgot the payer is also a participant, one needed a corrupted file it couldn't create) and the judge believed them. The judge now checks each scenario against the spec before judging the program, and scenarios can declare starting files.
- A run **shipped at 9/10 with a hang**: `settle` never finished on a sealed scenario. Hangs and crashes are now a hard gate.
- A run shipped at 1.00 but took 20 minutes because the spec contradicted itself and the builder produced runaway replies. The spec writer now recomputes its own examples, and builder replies are capped at 10k tokens.
- On the bookmarks seed, the judge once spent its whole budget reasoning and returned nothing, and the builder looped on slightly different commands. The judge now retries once with less reasoning, and the builder is interrupted after 10 tool calls without a file write. The next two bookmarks runs both shipped: one in round 1 (9/10, $0.085, 3 min), one in round 3 (9/9 valid, $0.19, 6 min).

### What a run leaves on disk

```
runs/<timestamp>-<seed>/
  seed.md, SPEC.md         the intent, before and after the spec station
  holdout/scenarios.json   hidden scenarios, outside the workspace
  workspace/               the builder's only world
  rounds/round-N/          checks output, trajectories, verdicts, QA notes
  events.jsonl, state.json the run log and the latest checkpoint
  REPORT.md, dist/         the outcome
```

## 📦 Getting Started

### Prerequisites

- Python 3.10+
- [uv](https://github.com/astral-sh/uv) (recommended) or pip
- A [Nebius Token Factory](https://dub.sh/nebius) API key. That's the only key you need
- macOS (built-in sandbox), or Docker on Linux and Windows (`FACTORY_SANDBOX=docker`)

### Environment Variables

```bash
cp .env.example .env
```

```env
NEBIUS_API_KEY="your_nebius_token_factory_api_key"

# Optional: the model stylesheet. Defaults shown.
# SPEC_MODEL="moonshotai/Kimi-K3.1-Pro"
# SCENARIO_MODEL="zai-org/GLM-5.3"
# BUILD_MODEL="deepseek-ai/DeepSeek-V4.1-Flash-1017"
# JUDGE_MODEL="zai-org/GLM-5.3-Flash"

# Optional: where model-written code runs. auto (default), docker, or none.
# FACTORY_SANDBOX="auto"
```

Reasoning effort per station can be changed with `SPEC_REASONING`, `SCENARIO_REASONING`, `BUILD_REASONING` and `JUDGE_REASONING`.

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Arindam200/awesome-ai-apps.git
   cd awesome-ai-apps/advance_ai_agents/software_factory
   ```

2. **Install dependencies:**

   ```bash
   uv sync
   ```

   or with pip:

   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -e .
   ```

## ⚙️ Usage

### Terminal

```bash
uv run main.py                                   # the expense splitter seed
uv run main.py seeds/bookmarks.md                # another seed
uv run main.py --idea "A CLI that converts between units of length, weight and temperature"
uv run main.py --approve-spec                    # pause after the spec so you can edit it (level 4)
uv run main.py --target 0.8 --rounds 4 --scenarios 12
```

### Web app

```bash
uv run streamlit run app.py
```

Pick a seed or write your own and press **Run the line**. The station board updates as the run moves. When it finishes, the tabs show every scenario verdict with the judge's reason, satisfaction per round, the QA notes the builder received, the spec, the code and the spend per station. **Replay a run** loads any past run from `runs/` without spending tokens.

### Write your own seed

A seed is a few lines of Markdown describing a small command-line program. Keep it to behaviour a user can observe from the terminal. Every program follows the factory contract: standard library only, `python app.py <command>`, state in files in the current folder, errors on stderr with a non-zero exit code.

## 📂 Project Structure

```
software_factory/
├── main.py         # Rich terminal CLI
├── app.py          # Streamlit factory floor (live or replay)
├── factory.py      # the blueprint and the run loop
├── stations.py     # spec, scenarios, build, checks, validate, judge, feedback
├── tools.py        # the builder's workspace-confined tools
├── sandbox.py      # where model-written code runs (local or docker)
├── models.py       # model stylesheet, reasoning effort, cost ledger
├── prompts.py      # the factory contract and the four agent prompts
├── seeds/          # example seeds
└── runs/           # one folder per run (gitignored)
```

## ⚠️ Safety

The factory runs code that no human has read: the builder's `app.py`, its unit tests and every scenario. All of it runs in a sandbox, chosen with `FACTORY_SANDBOX`:

| Mode | Where | What the code can't do |
|---|---|---|
| `auto` (default) | macOS `sandbox-exec`, deny by default | use the network, talk to other apps (no `open`, `osascript` or keychain), start any program but Python, write outside its run folder, read your home folder (except the run folder and the Python install) |
| `docker` | `python:3.12-slim` | use the network, gain capabilities or privileges, write outside `/w` and `/tmp`, run as root, use more than 512 MB, 1 CPU or 128 processes |
| `none` | plain subprocess | nothing is blocked. Requires `FACTORY_ALLOW_UNSANDBOXED=1` |

On Linux and Windows, `auto` refuses to start and asks you to pick `docker`, so nothing runs unsandboxed by accident. The factory checks this before it makes a single model call.

## 🙏 Credits

- [StrongDM Software Factory](https://factory.strongdm.ai/): scenarios as holdout sets, satisfaction, the seed / validation / feedback loop, and the [Attractor](https://github.com/strongdm/attractor) spec
- [Stripe Minions](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2): blueprints that mix agent and deterministic nodes, shift-left checks, capped CI rounds
- Dan Shapiro, [The Five Levels: from Spicy Autocomplete to the Dark Factory](https://www.danshapiro.com/blog/2026/01/the-five-levels-from-spicy-autocomplete-to-the-software-factory/)

## 🤝 Contributing

Contributions are welcome. Please open an issue or pull request in the [Awesome AI Apps](https://github.com/Arindam200/awesome-ai-apps) repository.

## 📄 License

This project is licensed under the MIT License. See the [LICENSE](../../LICENSE) file for details.
