# Feedback-to-Ship

**Turn a week of scattered user feedback into GitHub tickets you approve.**

Every week it reads what your users said on GitHub, Discord and support email, groups the same complaint together, spots the problems that suddenly got worse, and drafts a ticket for the urgent ones. Nothing is posted until you click approve.

Built with [Omega](https://github.com/future-agi/omega), the open-source agent framework from [Future AGI](https://futureagi.com), traced and evaluated in Future AGI, with models on [Nebius Token Factory](https://tokenfactory.nebius.com/).

![Overview: themes of the week and the spike radar](assets/overview.png)

## Pick how you want to try it

| Mode | What you need | What happens |
|---|---|---|
| **Look around** | Nothing | The dashboard shows sample data. No keys, no backend. |
| **Demo run** | A Nebius API key | The AI reads a bundled example week. Approved tickets go to a local file. |
| **Live run** | Nebius key + GitHub token | It reads your real GitHub issues (plus Discord and email if you add them). Approved tickets are posted to your repo. |

## Quick start

You need Node.js 22.18 or newer.

```bash
git clone https://github.com/Arindam200/awesome-ai-apps.git
cd awesome-ai-apps/advance_ai_agents/feedback_to_ship
```

### Look around (no keys)

```bash
cd dashboard
npm install
npm run dev
```

Open http://localhost:5173.

### Demo run (Nebius key)

**1. Start the backend**

```bash
npm install
cp .env.example .env            # Windows: copy .env.example .env
```

Put your key in `.env`: `NEBIUS_API_KEY="..."` ([get one here](https://dub.sh/nebius)). Then:

```bash
npm run cli -- seed-history     # loads 3 earlier example weeks, so it can tell what is "spiking"
npm run serve                   # API on http://127.0.0.1:8787
```

**2. Start the dashboard** (in a second terminal)

```bash
cd dashboard
npm install
cp .env.example .env.local      # then uncomment the NEXT_PUBLIC_API_URL line
npm run dev
```

**3. Run it.** Open http://localhost:5173, click **Start a run** and choose **Demo feedback**. When it finishes, review the drafted tickets on the **Approvals** page. In demo mode, approved tickets are written to `out/published-tickets.md`.

### Live run (your own repo)

Add these to `.env`, restart `npm run serve`, then choose **Real feedback** in **Start a run**:

```bash
GITHUB_TOKEN="..."              # fine-grained token for that repo: Issues read and write, Contents read
GITHUB_REPO="owner/repo"
FEEDBACK_DB_PATH="data/live.db" # live data gets its own database, apart from the demo
```

Only issues with the `feedback` label are read, and a live run covers the last full week (Monday to Sunday, UTC). Each database holds one dataset (the demo, or one repo), so demo feedback never ends up in your real tickets. Everything else is optional:

| Setting | What it adds |
|---|---|
| `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID` | Reads a Discord channel. The bot needs View Channel and Read Message History, and the **Message Content** intent turned on in the Discord Developer Portal (Bot → Privileged Gateway Intents). |
| `EMAIL_CSV_PATH` | Reads a support-email export (CSV) |
| `FI_API_KEY`, `FI_SECRET_KEY` | Sends a trace of every run to [Future AGI](https://app.futureagi.com) and adds Future AGI's grading to the evals |
| `WEEKLY_RUN="mon 09:00"` | Starts the live run by itself every Monday at 09:00 UTC, while `npm run serve` is running |

Every setting is explained in [`.env.example`](.env.example).

## What you'll see

**Overview.** This week's themes, biggest impact first. On the radar, each dot is one report, and the closer to the centre, the bigger the impact. Red means spiking or urgent.

![Hover a theme to see who reported it](assets/overview-spike.png)

**Approvals.** Each drafted ticket, with the real quotes behind it. Read it, edit it, then approve or reject.

![Approvals page](assets/approvals.png)

Approve it, and the ticket lands in your repo:

![The approved ticket on GitHub](assets/github-issue.png)

**Runs.** Each weekly run, where its reports came from, and the tokens it used. A run that stopped halfway can be resumed.

![Runs page](assets/runs.png)

**Evals.** How well the AI did on the example week, checked against answers we know are right.

![Evals page](assets/evals.png)

## How it works

1. **Collect.** Pulls last week's feedback from GitHub issues, a Discord channel and a support-email CSV.
2. **Sort.** The AI labels each report (bug, feature request, billing and so on) and how urgent it is.
3. **Group.** The same complaint from different people and channels becomes one theme.
4. **Spot spikes.** Each theme is compared with earlier weeks. Themes that suddenly jumped, and urgent bugs (data loss, security, outages), are flagged.
5. **Check.** It looks for an open issue or a docs page that already covers the theme, so nothing is filed twice.
6. **Draft and wait.** It writes a ticket for each new urgent theme, then pauses until a person approves or rejects it.

Where Omega and Future AGI come in:

- **Omega** runs these steps as a workflow. If a run stops halfway, it resumes where it left off, and no report is paid for twice. The approval step is part of the workflow, so nothing can be posted without a person saying yes.
- **Future AGI** shows each run as a trace: every step, model call and token count. Prompt and reply text stay out of traces unless you set `OMEGA_FI_CAPTURE_CONTENT=true`.
- **Evals** (`npm run eval`) score a run with code checks, plus a Future AGI check that each ticket's title and summaries stick to what users actually said.

**Impact** counts people by plan: enterprise 10, pro 3, everyone else 1. A brand-new repo has no past weeks to compare with, so at first only big new problems count as spikes. This gets sharper as weeks build up.

## Command line

Everything the dashboard does also works from the terminal:

```bash
npm run cli -- seed-history            # load the 3 example history weeks
npm run cli -- run                     # demo run (add --live for your repo)
npm run cli -- run --crash-after 10    # stop after 10 reports, to try resume
npm run cli -- resume <runId>          # continue a stopped run
npm run cli -- status                  # list runs and drafts
npm run cli -- show <draftId>          # read a drafted ticket
npm run cli -- approve <draftId>       # or: reject <draftId>
npm run eval                           # score the latest run
```

<details>
<summary><b>Try live mode with a ready-made demo repo</b></summary>

These scripts fill a repo and a Discord channel of your own with the example feedback, so a live run has something to read:

```bash
npm run demo:seed-github     # creates the labels and example issues in GITHUB_REPO
npm run demo:seed-discord    # posts the example messages through DISCORD_WEBHOOK_URL
npm run cli -- seed-history  # optional: the 3 example weeks as a spike baseline
npm run cli -- run --live --week 2026-W53   # replace with the week you seeded in
```

GitHub and Discord date the seeded feedback to the moment you post it, so it belongs to the current week. A live run reads the last full week by default, which is why the command names the week. The dashboard's **Real feedback** button can't pick a week, so use the command line for this.

</details>

<details>
<summary><b>Project structure</b></summary>

| Path | What's in it |
|---|---|
| `src/ingest/` | GitHub, Discord and email-CSV readers |
| `src/pipeline/` | The Omega workflow and its steps: start, resume, approve |
| `src/ai/` | Model and embedding calls on Nebius, and the prompts |
| `src/domain/` | Rules for weeks, themes, spikes and tickets |
| `src/grounding/` | Finds open issues and docs a theme may already be covered by |
| `src/publishers/` | Where approved tickets go: GitHub, or a local file in demo mode |
| `src/server/` | The local API the dashboard talks to |
| `src/evals/` | `npm run eval`: the code checks and the Future AGI check |
| `src/db/` | Local SQLite database (no server needed) |
| `dashboard/` | The Next.js dashboard ([its own README](dashboard/README.md)) |
| `data/` | Example data for "Acme Tasks", a made-up app |
| `samples/` | Sample data the dashboard shows without the backend |
| `docs/` | The data format shared by the API and the dashboard |

</details>

<details>
<summary><b>Development</b></summary>

```bash
npm test                     # tests
npm run typecheck && npm run lint
npm run check:nebius         # one test call to Nebius, to check your key
npm run demo:data            # rebuild the example data in data/
npm run demo:samples         # rebuild samples/ for the dashboard
```

</details>
