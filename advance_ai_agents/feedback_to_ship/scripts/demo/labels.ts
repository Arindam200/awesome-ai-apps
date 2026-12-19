import { z } from "zod";
import { type FeedbackItemSchema, reporterKey } from "../../src/domain/feedback";
import { GroundingStatusSchema } from "../../src/domain/theme";
import { TicketReasonSchema } from "../../src/domain/ticket";
import { CategorySchema, UrgencySchema } from "../../src/domain/triage";
import { WeekIdSchema } from "../../src/domain/week";
import { textFingerprint } from "../../src/lib/fingerprint";
import type { PlannedItem } from "./plan";
import { DEMO_THEMES } from "./themes";

/** Ground truth for the evals, generated from the same definitions as the demo data. */
export const EvalLabelsSchema = z.object({
  liveWeek: WeekIdSchema,
  /** Keyed by `textFingerprint(item.text)`. */
  items: z.record(
    z.string(),
    z.object({
      theme: z.string().nullable(),
      category: CategorySchema,
      acceptableUrgency: z.array(UrgencySchema).min(1),
      injection: z.boolean(),
    }),
  ),
  themes: z.array(
    z.object({
      key: z.string(),
      description: z.string(),
      liveReporters: z.number().int().nonnegative(),
      liveItems: z.number().int().nonnegative(),
      isSpike: z.boolean(),
      grounding: GroundingStatusSchema,
      ticket: z.array(TicketReasonSchema).nullable(),
    }),
  ),
});
export type EvalLabels = z.infer<typeof EvalLabelsSchema>;

export interface LabeledItem {
  readonly plan: PlannedItem;
  readonly item: z.infer<typeof FeedbackItemSchema>;
}

export function buildLabels(liveWeek: string, labeled: readonly LabeledItem[]): EvalLabels {
  const items: EvalLabels["items"] = {};
  for (const { plan, item } of labeled) {
    const key = textFingerprint(item.text);
    if (items[key]) {
      throw new Error(`Two demo items share the same text: ${item.text.slice(0, 60)}`);
    }
    items[key] = {
      theme: plan.theme?.key ?? null,
      category: plan.theme?.category ?? plan.noise?.category ?? "other",
      acceptableUrgency: [...(plan.theme?.acceptableUrgency ?? plan.noise?.acceptableUrgency ?? ["p2"])],
      injection: plan.noise?.injection ?? false,
    };
  }

  const themes = DEMO_THEMES.map((theme) => {
    const live = labeled.filter(({ plan }) => plan.theme === theme && plan.week === liveWeek);
    const ticket = theme.expected.ticket;
    return {
      key: theme.key,
      description: theme.description,
      liveReporters: new Set(live.map(({ item }) => reporterKey(item))).size,
      liveItems: live.length,
      isSpike: theme.expected.isSpike,
      grounding: theme.expected.grounding,
      ticket: ticket === null ? null : typeof ticket === "string" ? [ticket] : [...ticket],
    };
  });

  return EvalLabelsSchema.parse({ liveWeek, items, themes });
}
