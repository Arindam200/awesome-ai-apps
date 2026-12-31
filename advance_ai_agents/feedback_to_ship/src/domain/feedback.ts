import { z } from "zod";
import { WeekIdSchema } from "./week";

export const SOURCES = ["github", "discord", "email"] as const;
export const SourceSchema = z.enum(SOURCES);
export type Source = z.infer<typeof SourceSchema>;

/** Prefix of every feedback id, so ids never collide across sources. */
export const SOURCE_ID_PREFIX: Record<Source, string> = { github: "gh", discord: "dc", email: "em" };

export const TIERS = ["free", "pro", "enterprise", "unknown"] as const;
export const TierSchema = z.enum(TIERS);
export type Tier = z.infer<typeof TierSchema>;

/** Longest feedback text kept, in characters. Longer text is cut, never rejected. */
export const MAX_FEEDBACK_CHARS = 4_000;

export const FeedbackItemSchema = z.object({
  /** `<prefix>-<source id>`, e.g. `gh-128`, `dc-1319...`, `em-4f2a...`. */
  id: z.string().regex(/^(gh|dc|em)-[A-Za-z0-9._-]{1,120}$/),
  source: SourceSchema,
  week: WeekIdSchema,
  /** The reporter as the source knows them: GitHub login or form email, Discord name, sender email. */
  author: z.string().min(1).max(200),
  /** CRM account the author belongs to, when the customer directory knows them. */
  accountId: z.string().min(1).nullable(),
  tier: TierSchema,
  createdAt: z.iso.datetime({ offset: true }),
  /** GitHub issue title or email subject; null for chat messages. */
  title: z.string().max(300).nullable(),
  text: z.string().min(1).max(MAX_FEEDBACK_CHARS),
  url: z.url().nullable(),
});
export type FeedbackItem = z.infer<typeof FeedbackItemSchema>;

/**
 * Who counts as one reporter: their CRM account when known, otherwise their handle on that source.
 * This is what makes the same customer posting on Discord and by email count once.
 */
export function reporterKey(item: Pick<FeedbackItem, "accountId" | "source" | "author">): string {
  return item.accountId ? `account:${item.accountId}` : `${item.source}:${item.author.toLowerCase()}`;
}
