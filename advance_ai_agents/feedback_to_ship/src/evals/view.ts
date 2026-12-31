import type { RunRecord } from "../db/run-repo";
import type { ThemeWeekRecord } from "../db/theme-repo";
import type { FeedbackItem } from "../domain/feedback";
import type { TriageResult } from "../domain/triage";
import { textFingerprint } from "../lib/fingerprint";
import type { Repositories } from "../pipeline/context";
import type { EvalLabels, ItemLabel } from "./labels";

/** One live-week item with everything the checks compare: its label, triage and theme. */
export interface EvaluatedItem {
  readonly item: FeedbackItem;
  readonly label: ItemLabel | null;
  readonly triage: TriageResult | null;
  readonly themeId: string | null;
}

/** A finished run joined with the ground truth. Built once; every check reads it. */
export interface RunView {
  readonly run: RunRecord;
  readonly labels: EvalLabels;
  readonly items: EvaluatedItem[];
  readonly themeWeeks: Map<string, ThemeWeekRecord>;
  /** Theme ids that got a ticket draft this week. */
  readonly draftedThemes: Set<string>;
}

/**
 * The run to evaluate: the given one, or the latest offline or live run that is paused or completed
 * (a run still in progress has nothing final to grade). Live
 * runs can happen in a later week than the sample, which is fine: labels match items by their text.
 */
export function pickRun(repos: Repositories, runId?: string): RunRecord {
  if (runId) {
    const run = repos.runs.require(runId);
    // Results are stored per week: after a newer run of the same week, the older run's own inputs
    // can't be told apart any more, so grading it would mix in the newer run's feedback.
    const latest = repos.runs.latestForWeek(run.week);
    if (latest && latest.runId !== run.runId) {
      throw new Error(
        `${run.runId} was replaced by a newer run for ${run.week} (${latest.runId}); evaluate that one.`,
      );
    }
    return run;
  }
  // Only each week's latest run: an older run of a week that was run again can't be graded on its own.
  const run = repos.runs
    .list()
    .find(
      (c) =>
        c.mode !== "history" &&
        (c.status === "paused" || c.status === "completed") &&
        repos.runs.latestForWeek(c.week)?.runId === c.runId,
    );
  if (!run) {
    throw new Error("No finished or paused run yet. Run the pipeline first.");
  }
  return run;
}

export function buildRunView(repos: Repositories, labels: EvalLabels, run: RunRecord): RunView {
  const feedback = repos.feedback.listByWeek(run.week);
  const membership = repos.themes.membershipOf(feedback.map((item) => item.id));
  const themeWeeks = new Map(repos.themes.listWeek(run.week).map((week) => [week.themeId, week]));
  const draftedThemes = new Set(
    repos.tickets
      .list()
      .filter((draft) => draft.week === run.week)
      .map((draft) => draft.themeId),
  );
  return {
    run,
    labels,
    themeWeeks,
    draftedThemes,
    items: feedback.map((item) => ({
      item,
      label: labels.items[textFingerprint(item.text)] ?? null,
      triage: repos.triage.get(item.id),
      themeId: membership.get(item.id) ?? null,
    })),
  };
}

/** The theme holding most of a planted scenario's items (its "home" theme). */
export function dominantTheme(view: RunView, scenario: string): string | null {
  const counts = new Map<string, number>();
  for (const { label, themeId } of view.items) {
    if (label?.theme === scenario && themeId) {
      counts.set(themeId, (counts.get(themeId) ?? 0) + 1);
    }
  }
  let best: string | null = null;
  for (const [themeId, count] of counts) {
    if (best === null || count > (counts.get(best) ?? 0)) {
      best = themeId;
    }
  }
  return best;
}

/** The planted scenario most of a theme's items belong to (null for noise). */
export function scenarioOfTheme(view: RunView, themeId: string): string | null {
  const counts = new Map<string, number>();
  for (const { label, themeId: id } of view.items) {
    if (id === themeId && label?.theme) {
      counts.set(label.theme, (counts.get(label.theme) ?? 0) + 1);
    }
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
}
