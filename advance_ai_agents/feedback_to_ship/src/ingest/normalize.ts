import { createHash } from "node:crypto";
import { type FeedbackItem, FeedbackItemSchema, SOURCE_ID_PREFIX } from "../domain/feedback";
import type { WeekId } from "../domain/week";
import { cleanText, joinTitleAndBody } from "../lib/text";
import type { CustomerDirectory } from "./customers";
import type { RawFeedback } from "./types";

const SAFE_ID = /^[A-Za-z0-9._-]{1,120}$/;

/**
 * Source ids that are already safe (issue numbers, Discord snowflakes) are kept so ids stay readable.
 * Anything else, such as an email Message-ID, is replaced by a short stable hash.
 */
export function feedbackId(raw: Pick<RawFeedback, "source" | "sourceId">): string {
  const prefix = SOURCE_ID_PREFIX[raw.source];
  if (SAFE_ID.test(raw.sourceId)) {
    return `${prefix}-${raw.sourceId}`;
  }
  const digest = createHash("sha256").update(raw.sourceId).digest("hex").slice(0, 16);
  return `${prefix}-${digest}`;
}

export type NormalizeResult = { ok: true; item: FeedbackItem } | { ok: false; reason: string };

/** Cleans, attributes and validates one raw item. Invalid items are reported, never thrown. */
export function normalize(raw: RawFeedback, week: WeekId, directory: CustomerDirectory): NormalizeResult {
  const text = joinTitleAndBody(raw.title, raw.body);
  if (!text) {
    return { ok: false, reason: "empty text" };
  }
  const created = new Date(raw.createdAt);
  if (Number.isNaN(created.getTime())) {
    return { ok: false, reason: `invalid createdAt '${raw.createdAt}'` };
  }

  const author = cleanText(raw.author, 200) || "unknown";
  const customer = directory.lookup(raw.source, author);
  const candidate = {
    id: feedbackId(raw),
    source: raw.source,
    week,
    author,
    accountId: customer.accountId,
    tier: customer.tier,
    createdAt: created.toISOString(),
    title: raw.title ? cleanText(raw.title, 300) : null,
    text,
    url: raw.url,
  };
  const parsed = FeedbackItemSchema.safeParse(candidate);
  if (parsed.success) {
    return { ok: true, item: parsed.data };
  }
  const issue = parsed.error.issues[0];
  return { ok: false, reason: `${issue?.path.join(".") || "item"}: ${issue?.message ?? "invalid"}` };
}
