# Dashboard

Shows what the proactive coding agent has been doing: every run, its result, what it created on GitHub, and what it cost. It reads the JSON records the kit saves after each run. No login, no database.

## Run it

Needs Node.js 20.9.0 or newer (the minimum for Next.js 16).

```bash
cd dashboard
npm install
npm run dev
```

Open http://localhost:3000. It opens with the demo data in `sample-runs/`.

## See your own runs

Click **Connect your repo**, enter your repo (`owner/name`) and, for a private repo, a GitHub token. The dashboard loads the run records the kit saves on your repo's `proactive-log` branch. **Refresh** loads new runs; **Back to demo data** switches back.

- **Token:** create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) with access to that one repo and read-only **Contents** permission. A public repo works without one: loading then uses a single GitHub API request (GitHub allows 60 an hour without a token) and reads the run files from `raw.githubusercontent.com`. If a limit is hit part-way, the runs already loaded are shown with a note on how many weren't.
- The token is sent only to `api.github.com`, straight from your browser. It's kept for the current tab only and is gone when you close it. The repo name is remembered.
- The newest 300 runs are loaded.

## Where the data comes from

- **Demo / local folder** (default): `sample-runs/`, or the folder in `RUNS_DIR`. It holds `routines.json` (repo, model, prices, routines) and one JSON file per run, either next to it or in a `runs/` subfolder (the layout of the `proactive-log` branch), so a checkout of that branch works too:

  ```bash
  RUNS_DIR=/path/to/proactive-log npm run dev
  ```

  The folder is read on every page load, so a new run file shows up on refresh.
- **Your repo on GitHub:** "Connect your repo" in the page ([`lib/github.ts`](lib/github.ts)).

Both go through [`lib/parse.ts`](lib/parse.ts), so records are read the same way. A file that cannot be parsed is skipped and listed in a notice at the top of the page.

## "Run now"

Each routine has a **Run now** button. When your repo is connected with a token that has **Actions: Read and write** permission, it starts that routine in GitHub Actions (the same as Actions → Proactive agent → Run workflow) and links to the run. Click **Refresh** a few minutes later to see the result. With demo data, or without that permission, it explains what's missing. The code is in [`lib/run-now.ts`](lib/run-now.ts).

## What is on the page

- **Status banner:** green when every routine's latest run was fine, yellow when a routine's latest run failed
- **Overview:** run count, acted / stayed quiet / failed, total cost, and a 90-day activity strip. Click a number to filter the run list.
- **Routines:** what each one does, when it runs, its last result, next run, cost, and the Run now button
- **Cost per routine:** total and average per run, plus token totals and the model's prices
- **All runs:** newest first, filter by result or routine. Click a run for its details: the error if any, what it did, links to what it created, tokens, a cost breakdown, the trigger, and the link to the workflow run.

Times are shown in UTC, the same clock the routine schedules use.

## Project layout

```
dashboard/
├── app/            # page, layout and the stylesheet
├── components/     # the panels (Dashboard, Routines, RunsPanel, DataSource, ...)
├── lib/
│   ├── data.ts     # reads the demo / local run files
│   ├── github.ts   # reads a repo's runs from GitHub (Connect your repo)
│   ├── parse.ts    # turns run records into dashboard data (used by both)
│   ├── run-now.ts  # the Run now hook
│   ├── stats.ts    # totals, activity strip, cost breakdown
│   └── format.ts   # dates, money, tokens
├── scripts/build-icons.mjs   # rebuilds the icon sprite (npm run icons)
└── sample-runs/    # demo data
```

## Credits

Built with Next.js and React. The visual style follows [subham12r/monitor](https://github.com/subham12r/monitor) (MIT). Icons are [Rune icons](https://github.com/Runeicons/runeicons) (Apache-2.0) and [Lucide](https://lucide.dev) (ISC). The font is Geist.
