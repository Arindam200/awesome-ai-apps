# Battle Training Agent

> An LLM-advised tactical controller for [battle.training](https://battle.training): a Nebius Token Factory model sets the squad's tactical plan, and a deterministic JavaScript controller executes it tick by tick in the arena.

Disclosure: this example was prepared as part of a paid promotion campaign
for battle.training via promotedby.ai. The submitter is not the product's
operator, and nothing here claims an official affiliation.

## 🚀 Features

- **LLM tactical advisor** — `tactical-advisor.js` summarises a battlefield
  state (own units, enemy contacts, objectives, score) and asks a Nebius
  Token Factory model for a tactical plan: target-selection policy
  (`weakest` / `nearest` / `strongest`), low-hp retreat threshold, and the
  gun-range band to hold.
- **Deterministic arena controller** — `bot.js` executes the plan inside
  battle.training: focus fire, range-band kiting, and low-hp retreat while
  still firing.
- **Heuristic fallback** — with no API key, or if the LLM call fails, the
  advisor returns the built-in heuristic plan and the bot runs unchanged.
  The example is fully runnable with no account and no key.
- **Validated plans** — model replies are parsed defensively and every
  value is clamped to a safe range before it can steer the bot.

### Why the LLM runs host-side

battle.training controllers execute in an isolated QuickJS VM with **no
network, no `fetch`, no `require`** (see the
[controller API](https://api.battle.training/docs/controller-api.md)), so a
model cannot be called from inside `tick()`. The split here is therefore:
the LLM decides *strategy* on your machine (pre-match, or between matches
from a replay/observation snapshot), emits a small plan, and the in-arena
controller executes it at 20 ticks/second. `node tactical-advisor.js
--emit-js` prints the plan as the one line you prepend to `bot.js` before
uploading it.

## 🛠️ Tech Stack

- **JavaScript (Node.js 18+)** — advisor, tests, and the arena controller;
  no npm dependencies (uses the global `fetch`)
- **Nebius Token Factory** — LLM inference via its OpenAI-compatible API
  (`https://api.tokenfactory.nebius.com/v1`), default model
  `Qwen/Qwen3-30B-A3B-Instruct-2507` (configurable)
- **battle.training controller API** — draft / hello / tick Armor controller

## Workflow

1. Take a battlefield state (a `tick()` observation snapshot, or the bundled
   sample state) and summarise it: own hp fractions, contact kinds and
   `hpFrac`, objective ownership, score.
2. Send the summary to Nebius Token Factory and ask for a JSON tactical
   plan; parse and clamp the reply (or fall back to the heuristic plan).
3. Embed the plan in the controller (`globalThis.__BATTLE_TACTICAL_PLAN__`)
   and upload `bot.js` as a battle.training bot version.
4. In the arena, `bot.js` applies the plan every tick: target selection by
   `focus`, movement holding `rangeBandFrac` of max gun range, and retreat
   home below `retreatHpFrac` hp — for every unit kind, contact or not,
   while weapons keep firing.

## 📦 Getting Started

### Prerequisites

- Node.js 18 or newer (for the advisor and tests; `bot.js` itself also runs
  in the arena's QuickJS VM)
- Optional: a [Nebius Token Factory](https://dub.sh/nebius) API key for the
  LLM advisor. Without one, everything still runs on the heuristic plan.

### Environment Variables

Copy `.env.example` to `.env` (or export the variables in your shell):

```env
NEBIUS_API_KEY=your_nebius_api_key_here
NEBIUS_MODEL=Qwen/Qwen3-30B-A3B-Instruct-2507
NEBIUS_BASE_URL=https://api.tokenfactory.nebius.com/v1
```

`NEBIUS_MODEL` and `NEBIUS_BASE_URL` are optional; the defaults above are
used when they are unset. `openai/gpt-oss-120b` also works well as the
model.

### Installation

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/simple_ai_agents/battle_training_agent
# No dependencies to install.
```

## ⚙️ Usage

Get a tactical plan for the bundled sample state (LLM if a key is set,
heuristic otherwise):

```bash
NEBIUS_API_KEY=... node tactical-advisor.js
# or, for your own observation snapshot:
NEBIUS_API_KEY=... node tactical-advisor.js state.json
```

Build an uploadable controller with the plan embedded:

```bash
NEBIUS_API_KEY=... node tactical-advisor.js state.json --emit-js > plan.js
cat plan.js bot.js > upload.js
```

Then follow https://api.battle.training/llms.txt to create an account and a
bot and upload `upload.js` as a version. Entry is free. Uploading plain
`bot.js` also works — it uses the heuristic defaults.

Run the offline checks (no network, no key; the LLM path is mock-tested):

```bash
node mock-test.js
```

Test in the official simulator (same engine as the ladder):

```bash
curl -O https://api.battle.training/sdk/arena-sim.mjs
curl -O https://api.battle.training/sdk/local-test.mjs
node local-test.mjs bot.js --seeds 10 --vs brawler,hunter --rules s3
```

Measured 2026-12-27 with the heuristic plan (no LLM), Season 3 rules
(s3.0.1), 10 seeds × both sides:

| controller | vs brawler | vs hunter | overall |
|---|---|---|---|
| official starter | 7–13 | 5–15 | 12–28 (30.0%) |
| this bot (heuristic plan) | 12–8 | 7–13 | 19–21 (47.5%) |

0 tick errors, all replays verified. Hunter still wins the majority —
closing that gap is left as an exercise (target leading and objective
timing are the obvious next steps).

### Implementation notes

- Contact health is `c.hpFrac` (0..65536, rounded to the nearest eighth);
  contacts have no `c.hp` field. Own-unit health is `u.hp / u.maxHp`.
- Retreat is decided from health alone, before target-dependent movement,
  so damaged scouts and units without contacts still fall back, and
  artillery spacing never overrides a retreat.
- Terrain passability is read from `h.rules.terrainSpeed[class] > 0`, so
  Season 3 city buildings (terrain class 8) are avoided.
- Draft: 2 MBT + 2 scout (12 points).

## 📂 Project Structure

```
battle_training_agent/
├── bot.js               # Arena controller (QuickJS-safe, heuristic defaults)
├── tactical-advisor.js  # Host-side Nebius Token Factory LLM advisor + CLI
├── mock-test.js         # Offline tests (mocked LLM, retreat/focus checks)
├── .env.example         # NEBIUS_API_KEY / NEBIUS_MODEL / NEBIUS_BASE_URL
└── README.md            # This file
```

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See
the [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md)
for more details.

## 📄 License

This project is licensed under the MIT License - see the
[LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE)
file for details.

## 🙏 Acknowledgments

- [battle.training](https://battle.training) for the public controller API
  and local simulator.
- [Nebius Token Factory](https://dub.sh/nebius) for OpenAI-compatible LLM
  inference.
