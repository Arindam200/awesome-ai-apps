# Dashboard

Shows what the proactive coding agent has been doing: every run, its result, what it created on GitHub, and what it cost. It reads the JSON records the kit saves after each run. No login, no database.

## Run it

Needs Node.js 20 or newer.

```bash
cd dashboard
npm install
npm run dev
```

Open http://localhost:3000. It works straight away with the demo data in `sample-runs/`.

## Where the data comes from

The dashboard reads one folder:

- `routines.json`: the repo, model, prices and the list of routines
- every other `*.json` file: one run each

By default that folder is `sample-runs/`. To point it at another folder (for example a checkout of your repo's `proactive-log` branch), set `RUNS_DIR`:

```bash
RUNS_DIR=/path/to/runs npm run dev
```

The folder is read on every page load, so a new run file shows up on refresh. A file that cannot be parsed is skipped and listed in a notice at the top of the page.

All loading lives in [`lib/data.ts`](lib/data.ts). To load runs from somewhere else (such as the GitHub API), change `loadDashboardData()` there and keep its return shape; nothing in the UI needs to change.

## "Run now"

Each routine has a **Run now** button. It is not connected yet: clicking it only shows a message. The single place to wire it up is `runNow()` in [`lib/run-now.ts`](lib/run-now.ts), which has a note on the GitHub `workflow_dispatch` call to make.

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
├── components/     # the panels (Dashboard, Routines, RunsPanel, ...)
├── lib/
│   ├── data.ts     # reads the run files (the only data source)
│   ├── run-now.ts  # the Run now hook
│   ├── stats.ts    # totals, activity strip, cost breakdown
│   └── format.ts   # dates, money, tokens
├── scripts/build-icons.mjs   # rebuilds the icon sprite (npm run icons)
└── sample-runs/    # demo data
```

## Credits

Built with Next.js and React. The visual style follows [subham12r/monitor](https://github.com/subham12r/monitor) (MIT). Icons are [Rune icons](https://github.com/Runeicons/runeicons) (Apache-2.0) and [Lucide](https://lucide.dev) (ISC). The font is Geist.
