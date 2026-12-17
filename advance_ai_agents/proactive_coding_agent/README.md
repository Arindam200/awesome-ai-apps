<img width="1920" height="1080" alt="Screenshot (2187)" src="https://github.com/user-attachments/assets/511f7263-502d-4086-bb99-4530cce4c32d" />


# Proactive Coding Agent

Your coding agent usually waits for you to type a prompt. This kit makes it work on its own inside your GitHub repo: it runs on a schedule or on GitHub events, using only GitHub Actions and [OpenCode](https://opencode.ai) with a model on [Nebius Token Factory](https://nebius.com/services/token-factory). No server, no framework.

## What it does

Four ready-made routines, each one a markdown file you can edit or copy:

| Routine | When it runs | What you see in GitHub |
|---|---|---|
| Morning brief | Weekdays 09:00 UTC | One comment a day on a single "Daily brief" issue, covering everything since the last brief |
| Flaky tests | When CI fails | One issue per flaky test (updated, never duplicated) |
| Docs drift | Push to the default branch that changes code | One PR that fixes outdated README/docs (updated, never duplicated) |
| Stale PRs | Mondays 08:00 UTC | A comment with the next step on PRs idle 7+ days |

Rules every routine follows:
- If there's nothing to report, it does nothing.
- It never posts the same thing twice. It updates the existing issue or PR instead.
- It never pushes to your default branch and never merges. File changes come as PRs you review.
- Everything it creates gets the `proactive-agent` label.

The limits aren't just in the prompt. Each routine declares what it `can` do, and the kit turns that into OpenCode permission rules:

- Shell commands are denied unless allowed, and output redirection (`>`) is always blocked, so read-only commands can't write files.
- A routine without `open-pr` can't edit files (except the one scratch file it writes comment text to, inside `.git/`). Routines that open PRs still can't change `.proactive/`, `.github/`, `.git/` or OpenCode's own config files, and git can only switch to the agent's own branch, stage and commit (no checkout/restore of paths).
- OpenCode takes its settings only from the kit: it ignores the project's `opencode.json` / `.opencode/`, external plugins and skills, so files in the repo can't loosen these limits.
- Merging, closing, force-pushing and pushing to your default branch are always blocked. The agent can't hand work to sub-agents.
- Where a pattern can't be strict enough, the agent uses a small trusted script instead of the raw command: `tools/push_branch.py` pushes exactly one `proactive/...` branch (never forced, never the default branch), `tools/gh_get.py` reads the GitHub API (GET only, relative API paths only), and `tools/run_tests.py` runs your tests in an isolated container.
- In GitHub Actions the kit runs from a **read-only copy outside the workspace**, so nothing the agent or your project's code does in the workspace can change the dispatcher, its rules or those scripts. The job token isn't stored in `.git/config`.
- **Tests run in a Docker container** that only gets a copy of the code under test: no access to the workspace, your tokens and API keys, or the agent.

## Get the kit

You only need the `kit/` folder, not this whole repo. From the root of your repo:

```bash
npx degit Arindam200/awesome-ai-apps/advance_ai_agents/proactive_coding_agent/kit --force
```

Or with plain git:

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/Arindam200/awesome-ai-apps.git kit-download
cd kit-download && git sparse-checkout set advance_ai_agents/proactive_coding_agent/kit
cp -r advance_ai_agents/proactive_coding_agent/kit/. /path/to/your-repo/
```

Both add `.github/workflows/proactive-agent.yml` and `.proactive/` to your repo. Your existing files and workflows aren't touched.

## Setup (3 steps)

1. Get the kit into the root of your repo (see above).
2. Add a `NEBIUS_API_KEY` secret (Settings → Secrets and variables → Actions).
3. In `.github/workflows/proactive-agent.yml`, set `workflow_run.workflows` to the `name:` of your CI workflow, and `push.branches` to your default branch.

For routines that open PRs (docs-drift), also tick **Settings → Actions → General → Workflow permissions → "Allow GitHub Actions to create and approve pull requests"**.

For routines that run tests (flaky-tests), tell the kit how to set up your project in the test container, in `.proactive/config.yml`:

```yaml
tests:
  image: python:3.12-slim                            # e.g. node:22, golang:1.23
  setup: "pip install -r requirements.txt pytest"    # e.g. "npm ci"; runs once before the first test
```

That's it. Routines run on their schedule and events. To try one now: Actions → Proactive agent → Run workflow, pick a routine, and tick "Dry run" if you only want to see what it would do.

## How it works

```
schedule / GitHub event / Run workflow button
        │
        ▼
.github/workflows/proactive-agent.yml
        │  plan: which routines match this event? (no model call; most events stop here)
        ▼
.proactive/run_routines.py
        │  for each matching routine:
        │   - builds the prompt: shared rules + routine instructions + what triggered it
        │     + items it already created
        │   - turns `can:` into OpenCode permissions
        │   - runs `opencode run` headless on Token Factory
        ▼
issue / comment / PR in your repo  +  a run record (JSON) on the `proactive-log` branch
```

Each run record holds the result (`acted`, `quiet` or `failed`), a summary, links to what it created, tokens in/out and cost. Records go to the `proactive-log` branch, which never touches your code, and a summary table shows up on the Actions run page.

## Write your own routine

Add one markdown file to `.proactive/routines/`. The frontmatter says when it runs and what it may do; the body is the instructions.

```markdown
---
name: new-issue-triage
title: Issue triage
description: Asks for steps to reproduce on new bug reports that don't have them.
trigger:
  event: issues.opened
can: [read, comment-issue]
---
A new issue was opened (see "What started this run"). If it's a bug report without
steps to reproduce, ask for them in one comment. Otherwise do nothing.
```

Then add the trigger to the workflow (here, `issues: { types: [opened] }`) and run `python .proactive/run_routines.py check`.

| Field | What it does |
|---|---|
| `trigger.schedule` | Cron in UTC, one or a list. The same line must be in the workflow's `schedule` list. |
| `trigger.event` | `push`, `workflow_run.failed`, `pull_request.opened`, `issues.opened`, ... (`<event>.<action or conclusion>`) |
| `trigger.branches` | Branches to watch for `push` / PR base (default: your default branch) |
| `trigger.paths` / `paths_ignore` | For `push`: run only when matching files change / skip when only these change |
| `trigger.workflows` | For `workflow_run`: only these workflow names |
| `can` | `read`, `comment-issue`, `create-issue`, `comment-pr`, `run-tests`, `open-pr` |
| `commands` | Extra shell commands this routine may run, e.g. `["make lint*"]` |
| `settings` | Values you can use as `{{name}}` in the instructions; overridable from "Run workflow" |
| `model`, `max_steps`, `timeout_minutes`, `enabled` | Per-routine overrides |

Also available in instructions: `{{since}}` (last successful run of this routine), `{{repo}}`, `{{default_branch}}`, `{{label}}`, `{{branch_prefix}}`, `{{routine}}`, and event values like `{{branch}}`, `{{run_id}}`, `{{run_url}}`, `{{head_sha}}`.

Kit-wide settings (model, prices, label, timeouts, test commands) are in `.proactive/config.yml`. The rules every routine gets are in `.proactive/rules.md`.

## Run it on your machine

From the root of a repo that has the kit, with `gh` logged in (`gh auth login`), [OpenCode](https://opencode.ai) installed (`npm install -g opencode-ai@1.4.0`) and Python 3.10+:

```bash
pip install -r .proactive/requirements.txt
export NEBIUS_API_KEY="..."

python .proactive/run_routines.py check                                   # validate routines and workflow triggers
python .proactive/run_routines.py list                                    # routines and when they run
python .proactive/run_routines.py run --routine morning-brief --dry-run   # read only: what would it do?
python .proactive/run_routines.py run --routine stale-prs --set idle_days=0
```

Local runs save their records to `.proactive/runs/` (git-ignored).

## Dashboard (optional)

`dashboard/` shows every run, what it did, links to what it created, and the cost. It opens with demo data; click **Connect your repo** and enter your repo to see your own runs (a token is only needed for private repos, or for the **Run now** buttons).

```bash
cd dashboard
npm install
npm run dev   # http://localhost:3000
```

![Dashboard overview: status, run counts, cost and activity](./assets/dashboard-overview.png)

Connect your repo: no token needed for a public repo.

![Connect your repo form](./assets/dashboard-connect.png)

Each routine with its trigger, last result, next run and cost:

![Routines](./assets/dashboard-routines.png)

Every run, with what it did, links to what it created on GitHub, and a token and cost breakdown:

![All runs, one opened](./assets/dashboard-runs.png)

See [`dashboard/README.md`](dashboard/README.md) for details.

## Cost

<!-- TODO: measured cost per run and estimated cost per month for each routine -->
Every run record includes its tokens and cost, worked out from the prices in `.proactive/config.yml`.

## Good to know

- Scheduled workflows run in UTC and GitHub can start them a few minutes late.
- CI on PRs opened by the agent (the `github-actions` bot) may wait for your approval ("Action required"). Approve it from the PR's Checks tab.
- Add `[skip proactive]` to a commit message to skip push-triggered routines.
- The kit is tested with OpenCode 1.4.0 (pinned in the workflow). Newer OpenCode versions use a different permission format.
- **Flaky tests reruns the exact commit CI tested**, in the isolated test container. The workflow checks that commit out (without stored credentials) and `run_tests.py` gives the container a copy of it. CI runs from **forks** are skipped entirely: their code is never run in this job, because it has your secrets.
- Running tests needs Docker. GitHub's `ubuntu-latest` runners have it; on your own machine without Docker, `run_tests.py` runs the tests locally and says that it isn't isolated.

## Project structure

```
proactive_coding_agent/
├── kit/                          # copy this into your own repo
│   ├── .github/workflows/proactive-agent.yml
│   └── .proactive/
│       ├── config.yml            # model, prices, label, limits
│       ├── opencode.json         # Token Factory as an OpenCode provider
│       ├── rules.md              # rules every routine follows
│       ├── run_routines.py       # entry point: plan / run / check / list
│       ├── dispatcher/           # routines, events, permissions, OpenCode runner, run records
│       ├── tools/                # trusted scripts the agent calls: push_branch, gh_get, run_tests
│       └── routines/             # one markdown file per job
├── dashboard/                    # optional UI
│   └── sample-runs/              # demo data
└── assets/                       # screenshots
```

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. See the [CONTRIBUTING.md](https://github.com/Arindam200/awesome-ai-apps/blob/main/CONTRIBUTING.md) for more details.

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](https://github.com/Arindam200/awesome-ai-apps/blob/main/LICENSE) file for details.

## 🙏 Acknowledgments

- [OpenCode](https://opencode.ai) for the headless coding agent the kit runs.
- [Nebius Token Factory](https://nebius.com/services/token-factory) for the model API (Kimi K3.1 Pro).
- [CodeRabbit](https://coderabbit.ai) for the review that hardened the kit's safety limits.
