import { z } from "zod";
import type { Tier } from "./feedback";

export const GROUNDING_STATUSES = ["NEW", "ALREADY_TRACKED", "ANSWERED_IN_DOCS"] as const;
export const GroundingStatusSchema = z.enum(GROUNDING_STATUSES);
export type GroundingStatus = z.infer<typeof GroundingStatusSchema>;

/** How much one reporter on each plan adds to a theme's impact score. */
export const TIER_WEIGHTS: Readonly<Record<Tier, number>> = { free: 1, pro: 3, enterprise: 10, unknown: 1 };

export const SPIKE_RULES = {
  /** A theme needs at least this many reporters this week to count as a spike. */
  minReporters: 5,
  /** ...and at least this many times its baseline. */
  minRatio: 3,
  /** Baseline = average reporters over this many earlier processed weeks. */
  baselineWeeks: 3,
} as const;

export interface SpikeInput {
  readonly reporters: number;
  /** Reporters in each earlier processed week, most recent first; may be shorter than `baselineWeeks`. */
  readonly previous: readonly number[];
}

export interface SpikeResult {
  readonly baselineAvg: number;
  readonly ratio: number;
  readonly isSpike: boolean;
}

/**
 * Week-over-week spike check. The baseline is floored at 1, so a brand-new theme with 5+ reporters
 * reads as a spike while a theme going from 1 to 4 reporters does not (below `minReporters`).
 */
export function detectSpike({ reporters, previous }: SpikeInput): SpikeResult {
  const window = previous.slice(0, SPIKE_RULES.baselineWeeks);
  const baselineAvg = window.length === 0 ? 0 : window.reduce((sum, n) => sum + n, 0) / window.length;
  const ratio = reporters / Math.max(baselineAvg, 1);
  const isSpike = reporters >= SPIKE_RULES.minReporters && ratio >= SPIKE_RULES.minRatio;
  return { baselineAvg: round2(baselineAvg), ratio: round2(ratio), isSpike };
}

export function weightedImpact(tiers: Iterable<Tier>): number {
  let total = 0;
  for (const tier of tiers) {
    total += TIER_WEIGHTS[tier];
  }
  return total;
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}
