import { inTransaction } from "../../db/connection";
import { detectSpike, SPIKE_RULES } from "../../domain/theme";
import type { PipelineContext } from "../context";
import { earlierWeeks, reportersInWeek, themeWeekStats } from "../theme-stats";

export interface TrendResult {
  readonly themes: number;
  readonly spikes: number;
}

/**
 * Computes each theme's numbers for the week and compares them with the previous processed weeks.
 * Pure SQL and arithmetic, no model calls. Grounding starts as NEW and is refined by the next step.
 */
export function computeTrends(ctx: PipelineContext): TrendResult {
  const baselineWeeks = earlierWeeks(ctx.repos, ctx.week, SPIKE_RULES.baselineWeeks);
  let spikes = 0;
  const themeIds = ctx.repos.themes.themeIdsInWeek(ctx.week);

  inTransaction(ctx.db, () => {
    for (const themeId of themeIds) {
      const stats = themeWeekStats(ctx.repos, themeId, ctx.week);
      const previous = baselineWeeks.map((week) => reportersInWeek(ctx.repos, themeId, week));
      const spike = detectSpike({ reporters: stats.reporters, previous });
      if (spike.isSpike) {
        spikes++;
      }
      ctx.repos.themes.saveWeek({
        themeId,
        week: ctx.week,
        reporters: stats.reporters,
        items: stats.items,
        weightedImpact: stats.weightedImpact,
        baselineAvg: spike.baselineAvg,
        spikeRatio: spike.ratio,
        isSpike: spike.isSpike,
        urgency: stats.urgency,
        grounding: "NEW",
        groundingRef: null,
      });
    }
  });

  return { themes: themeIds.length, spikes };
}
