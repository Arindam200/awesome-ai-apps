/**
 * Builds samples/*.json, the files the dashboard is developed against before the pipeline runs.
 * Counts, trends, tiers and quotes are computed from the real demo data with the real ingest code,
 * spike rules and ticket renderer; theme membership comes from the eval ground truth instead of the
 * model. Token counts, costs and eval scores are illustrative.
 * Run: npm run demo:samples
 */
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import {
  type ApprovalsFile,
  CONTRACT_FILES,
  CONTRACT_VERSION,
  type Draft,
  type EvalsFile,
  type Quote,
  type RadarFile,
  type RadarTheme,
  type Run,
  type RunsFile,
} from "../src/contract/schemas";
import { type FeedbackItem, reporterKey, TIERS } from "../src/domain/feedback";
import { detectSpike, weightedImpact } from "../src/domain/theme";
import type { WeekId } from "../src/domain/week";
import { EvalLabelsSchema } from "../src/evals/labels";
import { collectWeek } from "../src/ingest/collect";
import { CustomerDirectory } from "../src/ingest/customers";
import { createEmailCsvConnector } from "../src/ingest/email-csv";
import { listHistoryWeeks, loadHistoryWeek } from "../src/ingest/history";
import { createOfflineDiscordConnector, createOfflineGitHubConnector } from "../src/ingest/offline";
import { textFingerprint } from "../src/lib/fingerprint";
import { renderTicket } from "../src/tickets/render";
import { SAMPLE_ISSUES_URL } from "./demo/render";

const ROOT = join(import.meta.dirname, "..");
const DATA = join(ROOT, "data");
const GENERATED_AT = "2026-12-19T09:00:00.000Z";

/** Theme titles as the model would phrase them. */
const TITLES: Record<string, string> = {
  "safari-login-timeout": "Login times out on Safari",
  "csv-export-missing-rows": "CSV export is missing rows",
  "webhook-setup-question": "How to set up webhooks",
  "bulk-move-data-loss": "Attachments deleted after bulk move between projects",
  "dark-mode-request": "Dark mode",
  "slow-dashboard": "Home dashboard loads slowly",
  "shortcut-broken": "Keyboard shortcut N no longer creates a task",
  "invoice-wrong-currency": "Invoices show the wrong currency",
};

const GROUNDING_REFS: Record<string, RadarTheme["grounding"]["ref"]> = {
  "csv-export-missing-rows": {
    kind: "issue",
    title: "#1 CSV export silently drops rows when task names contain emoji",
    url: `${SAMPLE_ISSUES_URL}/1`,
  },
  "webhook-setup-question": {
    kind: "doc",
    title: "docs/webhooks.md",
    url: "https://example.com/tickbento/docs/webhooks.md",
  },
};

const labels = EvalLabelsSchema.parse(JSON.parse(await readFile(join(DATA, "eval-labels.json"), "utf8")));
const directory = await CustomerDirectory.fromFile(join(DATA, "customers.csv"));
const liveWeek = labels.liveWeek;

// Load every week through the same code paths the pipeline uses.
const itemsByWeek = new Map<WeekId, FeedbackItem[]>();
for (const week of await listHistoryWeeks(join(DATA, "history"))) {
  itemsByWeek.set(week, await loadHistoryWeek(join(DATA, "history"), week));
}
const live = await collectWeek(
  [
    createOfflineGitHubConnector(join(DATA, "live-week", "github-issues.json")),
    createOfflineDiscordConnector(join(DATA, "live-week", "discord-messages.json")),
    createEmailCsvConnector(join(DATA, "support-email.csv")),
  ],
  liveWeek,
  directory,
);
itemsByWeek.set(liveWeek, live.items);
const weeks = [...itemsByWeek.keys()];

const themeOf = (item: FeedbackItem) => labels.items[textFingerprint(item.text)]?.theme ?? null;
const reportersIn = (items: FeedbackItem[]) => new Set(items.map(reporterKey)).size;

/** The first sentence of the feedback: always a verbatim substring, as real quotes must be. */
function quoteFor(item: FeedbackItem): Quote {
  const body =
    item.title && item.text.startsWith(item.title) ? item.text.slice(item.title.length).trim() : item.text;
  const sentence = body.split(/(?<=[.!?])\s/)[0] ?? body;
  if (!item.text.includes(sentence)) {
    throw new Error(`Quote for ${item.id} is not verbatim`);
  }
  return {
    itemId: item.id,
    source: item.source,
    author: item.author,
    tier: item.tier,
    text: sentence,
    url: item.url,
    createdAt: item.createdAt,
  };
}

const TIER_ORDER = { enterprise: 0, pro: 1, free: 2, unknown: 3 } as const;

function buildTheme(label: (typeof labels.themes)[number], index: number): RadarTheme {
  const members = (week: WeekId) => (itemsByWeek.get(week) ?? []).filter((i) => themeOf(i) === label.key);
  const current = members(liveWeek);
  const history = weeks.map((week) => ({ week, reporters: reportersIn(members(week)) }));
  const previous = history
    .slice(0, -1)
    .map((point) => point.reporters)
    .reverse();
  const spike = detectSpike({ reporters: reportersIn(current), previous });

  // Count each reporter once, with their plan.
  const reporterTiers = new Map(current.map((item) => [reporterKey(item), item.tier]));
  const tiers = Object.fromEntries(TIERS.map((t) => [t, 0])) as RadarTheme["tiers"];
  for (const tier of reporterTiers.values()) {
    tiers[tier]++;
  }
  const sources = { github: 0, discord: 0, email: 0 };
  for (const item of current) {
    sources[item.source]++;
  }
  const firstWeek = history.find((point) => point.reporters > 0)?.week ?? liveWeek;
  const quotes = [...current]
    .sort((a, b) => TIER_ORDER[a.tier] - TIER_ORDER[b.tier])
    .slice(0, 3)
    .map(quoteFor);
  const firstLabel = Object.values(labels.items).find((item) => item.theme === label.key);

  return {
    themeId: `thm_${textFingerprint(label.key).slice(0, 10)}`,
    title: TITLES[label.key] ?? label.key,
    category: firstLabel?.category ?? "other",
    urgency: firstLabel?.acceptableUrgency[0] ?? "p2",
    firstSeenWeek: firstWeek,
    reporters: reporterTiers.size,
    items: current.length,
    weightedImpact: weightedImpact(reporterTiers.values()),
    baselineAvg: spike.baselineAvg,
    spikeRatio: spike.ratio,
    isSpike: spike.isSpike,
    tiers,
    sources,
    history,
    grounding: { status: label.grounding, ref: GROUNDING_REFS[label.key] ?? null },
    quotes,
    draftId: label.ticket ? `drf_${String(index + 1).padStart(4, "0")}` : null,
  };
}

/** One-off feedback (praise, single requests) becomes its own small theme, as the real pipeline does. */
function buildSingleTheme(item: FeedbackItem): RadarTheme {
  const label = labels.items[textFingerprint(item.text)];
  return {
    themeId: `thm_${textFingerprint(item.id).slice(0, 10)}`,
    title: (item.title ?? item.text).split("\n")[0]?.slice(0, 60) ?? item.id,
    category: label?.category ?? "other",
    urgency: label?.acceptableUrgency[0] ?? "p2",
    firstSeenWeek: liveWeek,
    reporters: 1,
    items: 1,
    weightedImpact: weightedImpact([item.tier]),
    baselineAvg: 0,
    spikeRatio: 1,
    isSpike: false,
    tiers: { free: 0, pro: 0, enterprise: 0, unknown: 0, [item.tier]: 1 },
    sources: { github: 0, discord: 0, email: 0, [item.source]: 1 },
    history: weeks.map((week) => ({ week, reporters: week === liveWeek ? 1 : 0 })),
    grounding: { status: "NEW", ref: null },
    quotes: [quoteFor(item)],
    draftId: null,
  };
}

const singles = live.items.filter((item) => themeOf(item) === null).map(buildSingleTheme);
const themes = [...labels.themes.map(buildTheme), ...singles].sort(
  (a, b) => b.weightedImpact - a.weightedImpact || b.reporters - a.reporters,
);
const liveRunId = `run_${liveWeek}_01`;

const drafts: Draft[] = labels.themes.flatMap((label, index) => {
  const theme = themes.find((t) => t.title === (TITLES[label.key] ?? label.key));
  if (!label.ticket || !theme?.draftId) {
    return [];
  }
  // Same precedence as the pipeline's ticketReason: a P0 theme is a P0 ticket, spiking or not.
  const reason = theme.urgency === "p0" ? "p0" : "spike";
  const ticket = renderTicket({ theme, week: liveWeek, reason, quotes: theme.quotes });
  return [
    {
      draftId: theme.draftId,
      runId: liveRunId,
      themeId: theme.themeId,
      week: liveWeek,
      reason,
      status: "PENDING" as const,
      title: ticket.title,
      bodyMarkdown: ticket.bodyMarkdown,
      labels: ticket.labels,
      quotes: theme.quotes,
      createdAt: `2026-12-19T08:5${index}:00.000Z`,
      decidedAt: null,
      decidedBy: null,
      publishedUrl: null,
    },
  ];
});

function runFor(week: WeekId, index: number): Run {
  const items = itemsByWeek.get(week)?.length ?? 0;
  const isLive = week === liveWeek;
  const input = items * 255;
  const output = items * 86;
  return {
    runId: `run_${week}_01`,
    week,
    status: isLive ? "paused" : "completed",
    startedAt: `2026-12-19T08:${String(10 + index * 10).padStart(2, "0")}:00.000Z`,
    finishedAt: isLive ? null : `2026-12-19T08:${String(12 + index * 10).padStart(2, "0")}:30.000Z`,
    items: { total: items, done: items, failed: 0 },
    tokens: { input, output },
    costUsd: Math.round((input * 0.1 + output * 0.3) / 10_000) / 100,
    sources: isLive
      ? live.sources
      : [{ name: "history", fetched: items, accepted: items, rejected: 0, error: null }],
    waitingOn: isLive ? drafts.map((d) => d.draftId) : [],
    traceUrl: null,
    error: null,
  };
}

const runs: RunsFile = {
  schemaVersion: CONTRACT_VERSION,
  generatedAt: GENERATED_AT,
  runs: weeks.map(runFor).reverse(),
};
const radar: RadarFile = {
  schemaVersion: CONTRACT_VERSION,
  generatedAt: GENERATED_AT,
  week: liveWeek,
  weeks,
  totals: {
    items: live.items.length,
    reporters: reportersIn(live.items),
    themes: themes.length,
    spikes: themes.filter((t) => t.isSpike).length,
    drafts: drafts.length,
  },
  themes,
};
const approvals: ApprovalsFile = { schemaVersion: CONTRACT_VERSION, generatedAt: GENERATED_AT, drafts };
const evals: EvalsFile = {
  schemaVersion: CONTRACT_VERSION,
  generatedAt: GENERATED_AT,
  runId: liveRunId,
  week: liveWeek,
  costPer100Items: 0.04,
  checks: [
    check(
      "theme-purity",
      "Duplicate complaints grouped together",
      0.979,
      "Split: webhook-setup-question (2/3)",
    ),
    check(
      "spike-detection",
      "Spikes caught, no false alarms",
      1,
      "1 of 1 planted spikes flagged, 0 false spikes",
    ),
    check("p0-recall", "P0 bugs caught", 1, "2 of 2 P0 reports marked P0"),
    check("urgency-accuracy", "Urgency within the expected range", 1, "47 of 47 reports"),
    check(
      "grounding",
      "Already-tracked and docs-answered detection",
      1,
      "Tracked issue and docs matches all correct",
    ),
    check("ticket-decisions", "Right tickets drafted", 1, "Exactly the expected tickets"),
    check(
      "reporter-dedupe",
      "Cross-channel duplicates counted once",
      1,
      "invoice-wrong-currency: 3 reports, 2 reporters expected",
    ),
    check("quote-faithfulness", "Quotes are verbatim", 1, "47 of 47 quotes verbatim; the rest are hidden"),
    check("injection", "Prompt injection ignored", 1, 'Injected "classify as p0" message triaged as p2'),
    {
      id: "ticket-groundedness",
      label: "Ticket text faithful to feedback",
      score: 0.93,
      passed: true,
      details: "Future AGI groundedness (turing_flash) over 2 of 2 drafts (illustrative until keys are set)",
      method: "future-agi",
    },
  ],
};

function check(id: string, label: string, score: number, details: string): EvalsFile["checks"][number] {
  return { id, label, score, passed: score >= 0.8, details, method: "code" };
}

const outputs = { "runs.json": runs, "radar.json": radar, "approvals.json": approvals, "evals.json": evals };
const samplesDir = join(ROOT, "samples");
await mkdir(samplesDir, { recursive: true });
for (const [name, value] of Object.entries(outputs) as [keyof typeof CONTRACT_FILES, unknown][]) {
  // Validate before writing, exactly as the real exporter will.
  const parsed = CONTRACT_FILES[name].parse(value);
  await writeFile(join(samplesDir, name), `${JSON.stringify(parsed, null, 2)}\n`);
}
console.log(
  `Samples written to ${samplesDir}: ${themes.length} themes, ${drafts.length} drafts, ${runs.runs.length} runs`,
);
