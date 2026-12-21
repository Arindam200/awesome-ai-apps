import { type FeedbackItem, reporterKey, type Source, type Tier } from "../domain/feedback";
import { weightedImpact } from "../domain/theme";
import { highestUrgency, type TriageResult, type Urgency } from "../domain/triage";
import { compareWeeks } from "../domain/week";
import type { Repositories } from "./context";

export interface ThemeMember {
  readonly item: FeedbackItem;
  readonly triage: TriageResult | null;
}

export interface ThemeWeekStats {
  readonly members: ThemeMember[];
  /** Unique people; the same customer on two channels counts once. */
  readonly reporters: number;
  readonly items: number;
  readonly weightedImpact: number;
  readonly urgency: Urgency;
  readonly tiers: Record<Tier, number>;
  readonly sources: Record<Source, number>;
}

/** All numbers about one theme in one week, computed from stored items so every view agrees. */
export function themeWeekStats(repos: Repositories, themeId: string, week: string): ThemeWeekStats {
  const members: ThemeMember[] = [];
  for (const itemId of repos.themes.memberIds(themeId, week)) {
    const item = repos.feedback.getById(itemId);
    if (item) {
      members.push({ item, triage: repos.triage.get(itemId) });
    }
  }

  // One plan per reporter: the first item seen for them decides it.
  const reporterTiers = new Map<string, Tier>();
  const sources: Record<Source, number> = { github: 0, discord: 0, email: 0 };
  for (const { item } of members) {
    const key = reporterKey(item);
    if (!reporterTiers.has(key)) {
      reporterTiers.set(key, item.tier);
    }
    sources[item.source]++;
  }
  const tiers: Record<Tier, number> = { free: 0, pro: 0, enterprise: 0, unknown: 0 };
  for (const tier of reporterTiers.values()) {
    tiers[tier]++;
  }

  return {
    members,
    reporters: reporterTiers.size,
    items: members.length,
    weightedImpact: weightedImpact(reporterTiers.values()),
    urgency: highestUrgency(members.flatMap(({ triage }) => (triage ? [triage.urgency] : []))),
    tiers,
    sources,
  };
}

/** Unique reporters of a theme in a week. */
export function reportersInWeek(repos: Repositories, themeId: string, week: string): number {
  return themeWeekStats(repos, themeId, week).reporters;
}

/** Fully processed weeks before `week`, most recent first. */
export function earlierWeeks(repos: Repositories, week: string, limit: number): string[] {
  // Only weeks whose run got past the trend step count: a week that was imported but crashed before
  // theming would look like "zero reports" and drag the baseline down into false spikes.
  const processed = new Set(
    repos.runs
      .list()
      .filter((run) => run.status === "completed" || run.status === "paused")
      .map((run) => run.week),
  );
  return [...processed]
    .filter((candidate) => compareWeeks(candidate, week) < 0)
    .sort((a, b) => compareWeeks(b, a))
    .slice(0, limit);
}
