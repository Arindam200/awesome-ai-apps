# Proactive Coding Agent

> Status: work in progress (structure only).

Your coding agent usually waits for you to type a prompt. This kit makes it work on its own inside your GitHub repo: it runs on a schedule or on GitHub events, using only GitHub Actions and [OpenCode](https://opencode.ai) with a model on [Nebius Token Factory](https://dub.sh/nebius). No server, no framework.

## What it does

Four ready-made routines, each one a markdown file you can edit or copy:

| Routine | When it runs | What you see in GitHub |
|---|---|---|
| Morning brief | Weekdays 09:00 UTC | One comment a day on a single "Daily brief" issue |
| Flaky tests | When CI fails | One issue per flaky test (updated, never duplicated) |
| Docs drift | Push to `main` | A PR that fixes outdated README/docs |
| Stale PRs | Mondays 08:00 UTC | A comment with the next step on PRs idle 7+ days |

Rules every routine follows:
- If there's nothing to report, it does nothing.
- It never posts the same thing twice. It updates the existing issue or PR instead.
- It never pushes to `main` and never merges. Changes come as PRs you approve.
- Everything it creates gets the `proactive-agent` label.

## Setup (3 steps)

<!-- TODO: finalize once the kit is tested -->
1. Copy everything inside `kit/` into the root of your repo.
2. Add a `NEBIUS_API_KEY` secret (Settings → Secrets and variables → Actions).
3. Done. Routines run on their schedule. To try one now: Actions → Proactive agent → Run workflow.

## How it works

<!-- TODO: diagram + short explanation -->
1. A schedule or GitHub event starts the workflow.
2. `run_routines.py` picks the routines whose trigger matches.
3. OpenCode runs each routine headless with the routine's instructions.
4. The result lands in GitHub (issue, comment or PR), and a run record is saved to the `proactive-log` branch.

## Dashboard (optional)

<!-- TODO: screenshots + how to open it -->
`dashboard/` shows every run, what it did, links to what it created, and the cost. It works with the demo data in `dashboard/sample-runs/` without any setup.

## Cost

<!-- TODO: measured cost per run and estimated cost per month for each routine -->

## Write your own routine

<!-- TODO: explain the routine file format with one example -->

## Project structure

```
proactive_coding_agent/
├── kit/                      # copy this into your own repo
│   ├── .github/workflows/proactive-agent.yml
│   └── .proactive/
│       ├── opencode.json     # model setup (Token Factory)
│       ├── run_routines.py   # picks routines, runs OpenCode, saves the run record
│       └── routines/         # one markdown file per job
├── dashboard/                # optional UI
│   └── sample-runs/          # demo data
└── assets/                   # screenshots
```
