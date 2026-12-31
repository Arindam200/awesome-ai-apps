import type { Quote } from "../contract/schemas";
import { reporterKey, type Tier } from "../domain/feedback";
import type { ThemeMember } from "./theme-stats";

const TIER_ORDER: Record<Tier, number> = { enterprise: 0, pro: 1, free: 2, unknown: 3 };

/**
 * The quotes shown for a theme: only those verified word for word, one per reporter and no repeated
 * sentences, paying customers first, then oldest first.
 */
export function selectQuotes(members: readonly ThemeMember[], limit: number): Quote[] {
  const seen = new Set<string>();
  return [...members]
    .filter(({ triage }) => triage?.quoteVerified)
    .sort(
      (a, b) =>
        TIER_ORDER[a.item.tier] - TIER_ORDER[b.item.tier] || a.item.createdAt.localeCompare(b.item.createdAt),
    )
    .filter(({ item, triage }) => {
      // One quote per reporter, and never the same sentence twice (two people can write identical text).
      const reporter = `reporter:${reporterKey(item)}`;
      const text = `text:${(triage?.exactQuote ?? "").trim().toLowerCase()}`;
      if (seen.has(reporter) || seen.has(text)) {
        return false;
      }
      seen.add(reporter);
      seen.add(text);
      return true;
    })
    .slice(0, limit)
    .map(({ item, triage }) => ({
      itemId: item.id,
      source: item.source,
      author: item.author,
      tier: item.tier,
      text: triage?.exactQuote ?? "",
      url: item.url,
      createdAt: item.createdAt,
    }));
}
