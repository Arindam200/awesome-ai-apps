import type { TokenPrices } from "../config/env";
import {
  type ApprovalsFile,
  CONTRACT_VERSION,
  type Draft,
  type RadarFile,
  type RadarTheme,
  type Run,
  type RunsFile,
} from "../contract/schemas";
import type { RunRecord } from "../db/run-repo";
import type { TicketDraftRecord } from "../db/ticket-repo";
import { reporterKey } from "../domain/feedback";
import { compareWeeks } from "../domain/week";
import type { Repositories } from "../pipeline/context";
import { selectQuotes } from "../pipeline/quotes";
import { reportersInWeek, themeWeekStats } from "../pipeline/theme-stats";

/** Builds the dashboard files from the database. Pure reads: safe to call at any time. */

const QUOTES_PER_THEME = 3;

export function estimateCost(
  inputTokens: number,
  outputTokens: number,
  prices: TokenPrices | null,
): number | null {
  if (!prices) {
    return null;
  }
  return (
    Math.round(((inputTokens * prices.input + outputTokens * prices.output) / 1_000_000) * 10_000) / 10_000
  );
}

function toRun(repos: Repositories, run: RunRecord, prices: TokenPrices | null): Run {
  const done = Math.min(repos.triage.listByWeek(run.week).length, run.itemsTotal);
  const waitingOn =
    run.status === "paused"
      ? repos.tickets
          .listByRun(run.runId)
          .filter((d) => d.status === "PENDING")
          .map((d) => d.draftId)
      : [];
  return {
    runId: run.runId,
    week: run.week,
    status: run.status,
    startedAt: run.startedAt,
    finishedAt: run.finishedAt,
    items: { total: run.itemsTotal, done, failed: run.status === "failed" ? run.itemsTotal - done : 0 },
    tokens: { input: run.inputTokens, output: run.outputTokens },
    costUsd: estimateCost(run.inputTokens, run.outputTokens, prices),
    sources: run.sources,
    waitingOn,
    traceUrl: null,
    error: run.error,
  };
}

export function buildRunsFile(repos: Repositories, prices: TokenPrices | null, now = new Date()): RunsFile {
  return {
    schemaVersion: CONTRACT_VERSION,
    generatedAt: now.toISOString(),
    runs: repos.runs.list().map((run) => toRun(repos, run, prices)),
  };
}

function toTheme(
  repos: Repositories,
  themeId: string,
  week: string,
  weeks: readonly string[],
): RadarTheme | null {
  const theme = repos.themes.getTheme(themeId);
  const stored = repos.themes.listWeek(week).find((w) => w.themeId === themeId);
  if (!theme || !stored) {
    return null;
  }
  const stats = themeWeekStats(repos, themeId, week);
  return {
    themeId,
    title: theme.title,
    category: theme.category,
    urgency: stored.urgency,
    firstSeenWeek: theme.firstSeenWeek,
    reporters: stored.reporters,
    items: stored.items,
    weightedImpact: stored.weightedImpact,
    baselineAvg: stored.baselineAvg,
    spikeRatio: stored.spikeRatio,
    isSpike: stored.isSpike,
    tiers: stats.tiers,
    sources: stats.sources,
    history: weeks
      .filter((w) => compareWeeks(w, week) <= 0)
      .map((w) => ({ week: w, reporters: reportersInWeek(repos, themeId, w) })),
    grounding: { status: stored.grounding, ref: stored.groundingRef },
    quotes: selectQuotes(stats.members, QUOTES_PER_THEME),
    draftId: repos.tickets.findByThemeWeek(themeId, week)?.draftId ?? null,
  };
}

/** The radar for one week; the latest processed week when none is given. Null before any run. */
export function buildRadarFile(repos: Repositories, week?: string, now = new Date()): RadarFile | null {
  // Only weeks whose run reached the trend step; a run still in progress would show half a week.
  const processed = repos.runs
    .list()
    .filter((run) => run.status === "paused" || run.status === "completed")
    .map((run) => run.week);
  const target = week ?? [...new Set(processed)].sort(compareWeeks).at(-1);
  if (!target) {
    return null;
  }
  // The week list and each theme's history use processed weeks too: feedback from a run that failed
  // part-way is stored, but its themes are incomplete. The requested week is shown either way.
  const weeks = [...new Set([...processed, target])].sort(compareWeeks);
  const themes = repos.themes
    .listWeek(target)
    .map((w) => toTheme(repos, w.themeId, target, weeks))
    .filter((t): t is RadarTheme => t !== null)
    .sort((a, b) => b.weightedImpact - a.weightedImpact || b.reporters - a.reporters);
  const items = repos.feedback.listByWeek(target);
  return {
    schemaVersion: CONTRACT_VERSION,
    generatedAt: now.toISOString(),
    week: target,
    weeks: weeks.filter((w) => compareWeeks(w, target) <= 0),
    totals: {
      items: items.length,
      reporters: new Set(items.map(reporterKey)).size,
      themes: themes.length,
      spikes: themes.filter((t) => t.isSpike).length,
      drafts: themes.filter((t) => t.draftId !== null).length,
    },
    themes,
  };
}

function toDraft(draft: TicketDraftRecord): Draft {
  return {
    draftId: draft.draftId,
    runId: draft.runId,
    themeId: draft.themeId,
    week: draft.week,
    reason: draft.reason,
    status: draft.status,
    title: draft.title,
    bodyMarkdown: draft.bodyMarkdown,
    labels: draft.labels,
    quotes: draft.quotes,
    createdAt: draft.createdAt,
    decidedAt: draft.decidedAt,
    decidedBy: draft.decidedBy,
    publishedUrl: draft.publishedUrl,
  };
}

export function buildApprovalsFile(repos: Repositories, now = new Date()): ApprovalsFile {
  return {
    schemaVersion: CONTRACT_VERSION,
    generatedAt: now.toISOString(),
    drafts: repos.tickets.list().map(toDraft),
  };
}
