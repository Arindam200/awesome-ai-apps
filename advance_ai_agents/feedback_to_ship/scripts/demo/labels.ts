import type { z } from "zod";
import { type FeedbackItemSchema, reporterKey } from "../../src/domain/feedback";
import { type EvalLabels, EvalLabelsSchema } from "../../src/evals/labels";
import { textFingerprint } from "../../src/lib/fingerprint";
import type { PlannedItem } from "./plan";
import { DEMO_THEMES } from "./themes";

export interface LabeledItem {
  readonly plan: PlannedItem;
  readonly item: z.infer<typeof FeedbackItemSchema>;
}

/** Ground truth generated from the same scenario definitions as the demo data. */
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
