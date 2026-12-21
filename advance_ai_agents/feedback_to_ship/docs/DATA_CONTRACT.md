# Dashboard data contract

The pipeline writes four JSON files. The dashboard reads them and doesn't need to know anything else
about the backend. Build the UI against the files in `samples/`. They have exactly the shape the
real pipeline writes to `out/` and come from the demo data.

| File | What it powers |
|---|---|
| `runs.json` | Pipeline view: one row per weekly run, its status, progress, cost and source health |
| `radar.json` | Spike radar: every theme this week with its trend, impact, quotes and status |
| `approvals.json` | Approval queue: ticket drafts waiting for a person to approve or reject |
| `evals.json` | Eval scorecard: how well the last run did on the planted test cases |

**Source of truth:** `src/contract/schemas.ts` (Zod). If this document and the schema ever disagree,
the schema wins. `npm test` validates every sample against it.

All files share an envelope:

```json
{ "schemaVersion": 1, "generatedAt": "2026-12-19T09:00:00.000Z", "...": "..." }
```

Weeks are ISO weeks written like `2026-W51` (Monday to Sunday, UTC). Timestamps are ISO-8601 UTC.

---

## runs.json

```json
{ "runs": [Run, ...] }   // newest first
```

| Field | Type | Notes |
|---|---|---|
| `runId` | string | |
| `week` | week | The week this run processed |
| `status` | `running` \| `paused` \| `completed` \| `failed` | `paused` = waiting for approvals |
| `startedAt` / `finishedAt` | timestamp / timestamp \| null | `finishedAt` is null while running or paused |
| `items` | `{ total, done, failed }` | Use for a progress bar while `running` |
| `tokens` | `{ input, output }` | |
| `costUsd` | number \| null | Estimate; null when prices aren't configured |
| `sources` | `[{ name, fetched, accepted, rejected, error }]` | Show `error` prominently when not null (e.g. an expired token) |
| `waitingOn` | string[] | Draft ids this run is paused on; link to the approval queue |
| `traceUrl` | url \| null | Future AGI trace link; hide when null |
| `error` | string \| null | Set when `status` is `failed` |

## radar.json

```json
{
  "week": "2026-W51",
  "weeks": ["2026-W48", "2026-W49", "2026-W50", "2026-W51"],
  "totals": { "items": 47, "reporters": 33, "themes": 8, "spikes": 1, "drafts": 2 },
  "themes": [RadarTheme, ...]      // sorted by weightedImpact, highest first
}
```

`RadarTheme`:

| Field | Type | Notes |
|---|---|---|
| `themeId`, `title` | string | Title is short, e.g. "Login times out on Safari" |
| `category` | `bug` \| `feature` \| `ux` \| `billing` \| `question` \| `praise` \| `other` | |
| `urgency` | `p0` \| `p1` \| `p2` | Highest urgency among its reports; `p0` should stand out |
| `firstSeenWeek` | week | "New" badge when equal to `week` |
| `reporters` | int | Unique people this week; **use this as the main number** |
| `items` | int | Raw reports; can be higher than `reporters` (same person on two channels) |
| `weightedImpact` | int | Reporters weighted by plan: enterprise 10, pro 3, free/unknown 1 |
| `baselineAvg`, `spikeRatio` | number | e.g. "13.5x the 1.33/week baseline" |
| `isSpike` | boolean | Highlight these |
| `tiers` | `{ free, pro, enterprise, unknown }` | Reporters per plan |
| `sources` | `{ github, discord, email }` | Reports per channel |
| `history` | `[{ week, reporters }]` | Oldest first, ends with the current week. Good for a sparkline |
| `grounding.status` | `NEW` \| `ALREADY_TRACKED` \| `ANSWERED_IN_DOCS` | |
| `grounding.ref` | `{ kind: "issue" \| "doc", title, url }` \| null | Link to the existing issue or doc |
| `quotes` | Quote[] (max 5) | Verified, word-for-word user quotes |
| `draftId` | string \| null | Link to the draft in the approval queue |

`Quote`: `{ itemId, source, author, tier, text, url, createdAt }`. `url` can be null (email has no link).
Render `text` as plain text, never as HTML.

## approvals.json

```json
{ "drafts": [Draft, ...] }
```

| Field | Type | Notes |
|---|---|---|
| `draftId`, `runId`, `themeId`, `week` | | |
| `reason` | `p0` \| `spike` | Why it was drafted |
| `status` | `PENDING` \| `APPROVED` \| `REJECTED` \| `PUBLISHED` | Only `PENDING` drafts get buttons |
| `title` | string | The GitHub issue title |
| `bodyMarkdown` | string | The GitHub issue body. Render as Markdown, with raw HTML disabled |
| `labels` | string[] | |
| `quotes` | Quote[] | Same quotes as in the body, for a structured view |
| `createdAt`, `decidedAt`, `decidedBy` | | |
| `publishedUrl` | url \| null | The real GitHub issue after publishing |

## evals.json

| Field | Type | Notes |
|---|---|---|
| `runId`, `week` | string \| null | The run that was evaluated |
| `checks` | `[{ id, label, score, passed, details, method }]` | `score` is 0 to 1; `method` is `code` or `future-agi` |
| `costPer100Items` | number \| null | USD |

---

## Local API

Start it with `npm run serve` (in the project root, not `dashboard/`). It listens on
**`http://127.0.0.1:8787/api`** and allows browser calls from `http://localhost:5173` (Vite's default).
Change these with `API_PORT` and `DASHBOARD_ORIGIN` in `.env`. Until the API is running, read the
files in `samples/`: the GET responses have exactly the same shape.

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/api/health` | | `{ ok, contractVersion }` |
| GET | `/api/runs` | | `runs.json` |
| GET | `/api/radar?week=2026-W51` | | `radar.json` for a week (latest when omitted); 404 before the first run |
| GET | `/api/approvals` | | `approvals.json` |
| GET | `/api/evals` | | `evals.json` (empty `checks` until evals have run) |
| GET | `/api/jobs/current` | | `{ busy, current: { kind, startedAt } \| null, last: { kind, finishedAt, ok, runId, error } \| null }` |
| POST | `/api/run` | `{ "live"?: false, "week"?: "2026-W51", "crashAfter"?: 12 }` | **202** `{ accepted, week }`; the run continues in the background |
| POST | `/api/resume` | `{ "runId": "..." }` | **202** `{ accepted, runId }`; continues in the background |
| POST | `/api/approvals/:draftId` | `{ "decision": "approve" \| "reject", "note"?, "editedBody"?, "by"? }` | `{ draft: { draftId, status, publishedUrl }, runStatus }` after a few seconds |
| POST | `/api/evals` | `{ "runId"?: "..." }` | `evals.json`, freshly computed |

**Actions must be JSON:** every `POST` needs `Content-Type: application/json` (send `{}` when there is no
body). This, plus the `Origin` check, stops other websites from triggering runs on your machine.

**Long jobs:** `run` and `resume` take a minute or two. After the 202, poll `GET /api/jobs/current`
(and `GET /api/runs` for progress) every 2-3 seconds until `busy` is false, then check `last.ok` and
`last.error`. Only one job runs at a time.

**Errors** are always JSON: `{ "error": "message to show the user", "code": "..." }`

| Status | `code` | When |
|---|---|---|
| 400 | `invalid_request` | Bad body or query |
| 400 | `not_configured` | e.g. `live: true` without GitHub settings in `.env` |
| 403 | `forbidden_origin` | The browser's `Origin` isn't in `DASHBOARD_ORIGIN` |
| 415 | `unsupported_media_type` | A `POST` without `Content-Type: application/json` |
| 404 | `not_found` | Unknown draft, run or route |
| 409 | `busy` | Another job is running; try again shortly |
| 409 | `conflict` | e.g. that week's run is still waiting for approval, or the draft was already decided |

Show `error` as is; it is written for people.

## Note on the samples

Counts, trends, plans, channels, quotes and the ticket body in `samples/` come from the real demo
data, the real spike rules and the real ticket renderer. Token counts, costs and eval scores are
illustrative until the pipeline runs. Regenerate with `npm run demo:samples`.
