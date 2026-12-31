import { readFile } from "node:fs/promises";
import { z } from "zod";
import { GroundingStatusSchema } from "../domain/theme";
import { TicketReasonSchema } from "../domain/ticket";
import { CategorySchema, UrgencySchema } from "../domain/triage";
import { WeekIdSchema } from "../domain/week";

/**
 * Ground truth for the evals (`data/eval-labels.json`), generated with the demo data from the same
 * scenario definitions. Items are keyed by `textFingerprint(item.text)`, so labels match the same
 * feedback whether it was read offline (sample ids) or live (real GitHub and Discord ids).
 */
export const EvalLabelsSchema = z.object({
  liveWeek: WeekIdSchema,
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
export type ItemLabel = EvalLabels["items"][string];
export type ThemeLabel = EvalLabels["themes"][number];

export async function loadEvalLabels(path: string): Promise<EvalLabels> {
  return EvalLabelsSchema.parse(JSON.parse(await readFile(path, "utf8")));
}
