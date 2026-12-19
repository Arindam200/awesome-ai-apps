import { z } from "zod";

export const CATEGORIES = ["bug", "feature", "ux", "billing", "question", "praise", "other"] as const;
export const CategorySchema = z.enum(CATEGORIES);
export type Category = z.infer<typeof CategorySchema>;

export const URGENCIES = ["p0", "p1", "p2"] as const;
export const UrgencySchema = z.enum(URGENCIES);
export type Urgency = z.infer<typeof UrgencySchema>;

/**
 * What the model returns for one feedback item. Kept small on purpose: every field is either
 * checked by code later (the quote) or used directly by the pipeline.
 */
export const TriageOutputSchema = z.object({
  category: CategorySchema,
  urgency: UrgencySchema,
  summary: z.string().min(1).max(160),
  /** Must be copied word for word from the feedback; verified by code, never trusted. */
  exactQuote: z.string().min(1).max(400),
});
export type TriageOutput = z.infer<typeof TriageOutputSchema>;

export interface TriageResult extends TriageOutput {
  readonly itemId: string;
  readonly runId: string;
  /** False when `exactQuote` is not found in the original text; such quotes are never shown. */
  readonly quoteVerified: boolean;
  readonly inputTokens: number;
  readonly outputTokens: number;
}

const URGENCY_RANK: Record<Urgency, number> = { p0: 0, p1: 1, p2: 2 };

/** The most urgent of the given levels; `p2` for an empty list. */
export function highestUrgency(levels: Iterable<Urgency>): Urgency {
  let best: Urgency = "p2";
  for (const level of levels) {
    if (URGENCY_RANK[level] < URGENCY_RANK[best]) {
      best = level;
    }
  }
  return best;
}
