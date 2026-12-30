# Feedback-to-Ship Dashboard

See what users complained about this week, what is spiking, and approve the tickets worth filing.

Built with Next.js, React and TypeScript.

## Run it

You need Node.js 22.18 or newer.

```bash
cd advance_ai_agents/feedback_to_ship/dashboard
npm install
npm run dev
```

Open http://localhost:5173. No keys or backend needed: it starts with the sample data in `../samples`.

With the sample data, approving and rejecting only changes your browser tab, and a refresh brings the tickets back. Starting a run and re-running the checks need the API.

## Connect it to the pipeline

1. Set up the backend first: in `advance_ai_agents/feedback_to_ship`, run `npm install` and add your `NEBIUS_API_KEY` to `.env`. The [main README](../README.md#demo-run-nebius-key) has the steps. Then start the API with `npm run serve`.
2. In `dashboard`, copy `.env.example` to `.env.local` and uncomment this line:

   ```bash
   NEXT_PUBLIC_API_URL=http://127.0.0.1:8787/api
   ```

3. Restart `npm run dev`.

Approving a ticket from a live run now posts it to GitHub.

Keep the dashboard on port 5173. The API only answers browsers from there, unless you set `DASHBOARD_ORIGIN` for the API. If you change `NEXT_PUBLIC_API_URL`, run `npm run build` again before `npm start`, because Next.js puts it into the build.

## Pages

Every page starts with the same steps: reports, themes, tickets, GitHub. The ship and the blue line show how far the week has come, and each step links to its page. The week button next to the heading switches every page to another week.

| Page | What it shows |
|---|---|
| Overview | Every report of the week as a dot on a radar, grouped into themes. The closer to the ship, the bigger the impact. Spikes and P0 bugs are red. |
| Approvals | The drafted tickets, with the quotes behind them. Read, edit, approve or reject. |
| Runs | Each weekly run, filling up as reports are read. Resume a run that failed. |
| Evals | How the run scored against test cases with known answers. |

## Where things are

| File | What it does |
|---|---|
| `src/api.ts` | All data loading, for the samples and the API |
| `src/types.ts` | The data shapes. Keep them in step with `../src/contract/schemas.ts` |
| `src/journey.ts` | Works out how far a week has come, from reports to GitHub |
| `src/radar-layout.ts` | Works out where each dot goes on the radar |
| `src/components/Shell.tsx` | The frame around every page: sidebar, heading, week and steps |
| `src/components/Panel.tsx` | The banner and the boxes that every page is made of |
| `src/components/Skeleton.tsx` | What each page looks like while its data loads |
| `src/components/Logo.tsx` | The logo: two quote marks that are also the sails of a ship |
| `src/app/globals.css` | Colours for dark and light, sizes and shared styles |
| `scripts/build-icons.mjs` | Builds the icon file. Run `npm run icons` after changing it |

## Put it online

Set `NEXT_PUBLIC_SITE_URL` to the address of the site before you build, so that shared links show the preview picture. With sample data, search engines may list the site. Connected to the API, it asks them not to.

Before you push, run `npm run typecheck` and `npm run build`.

## Credits

Powered by [Future AGI](https://futureagi.com): their Omega framework runs the agents, and their evaluator can grade the tickets. The Future AGI logo belongs to them.

Icons: [Rune Icons](https://www.npmjs.com/package/runeicons) (Apache-2.0). GitHub and Discord marks: [Simple Icons](https://simpleicons.org) (CC0). The font is [Geist](https://github.com/vercel/geist-font) (SIL Open Font License 1.1).
