import type { Quote, RadarTheme } from "../contract/schemas";
import type { TicketReason } from "../domain/ticket";
import { blockquote, inline, linkUrl } from "./markdown";

/** Label added to every issue this tool publishes, so its own tickets are never read back as feedback. */
export const TOOL_LABEL = "feedback-to-ship";

export interface TicketInput {
  readonly theme: Pick<
    RadarTheme,
    | "title"
    | "category"
    | "urgency"
    | "reporters"
    | "items"
    | "weightedImpact"
    | "baselineAvg"
    | "spikeRatio"
    | "tiers"
    | "sources"
  >;
  readonly week: string;
  readonly reason: TicketReason;
  /** Verified quotes only. */
  readonly quotes: readonly Quote[];
}

export interface RenderedTicket {
  readonly title: string;
  readonly bodyMarkdown: string;
  readonly labels: string[];
}

const REASON_LINE: Record<TicketReason, string> = {
  p0: "Flagged as **P0**: at least one report describes data loss, a security problem or a full outage.",
  spike: "Flagged as a **spike**: far more people reported this than in earlier weeks.",
};

function tierSummary(tiers: TicketInput["theme"]["tiers"]): string {
  const parts = (["enterprise", "pro", "free", "unknown"] as const)
    .filter((tier) => tiers[tier] > 0)
    .map((tier) => `${tiers[tier]} ${tier}`);
  return parts.join(", ") || "none";
}

function sourceSummary(sources: TicketInput["theme"]["sources"]): string {
  const parts = (["github", "discord", "email"] as const)
    .filter((source) => sources[source] > 0)
    .map((source) => `${source} ${sources[source]}`);
  return parts.join(", ") || "none";
}

function quoteBlock(quote: Quote): string {
  const origin = quote.url ? `[${quote.source}](${linkUrl(quote.url)})` : quote.source;
  return `${blockquote(quote.text)}\n\n<sub>${origin} · ${quote.tier} plan · ${quote.createdAt.slice(0, 10)}</sub>`;
}

/** Renders the GitHub issue a person approves. Pure: the same input always gives the same output. */
export function renderTicket({ theme, week, reason, quotes }: TicketInput): RenderedTicket {
  const prefix = reason === "p0" ? "[P0] " : "";
  const title = `${prefix}${inline(theme.title, 100)}`;
  const spikeLine =
    theme.baselineAvg > 0
      ? `${theme.spikeRatio}x the ${theme.baselineAvg}/week baseline`
      : "new this week (no earlier reports)";

  const body = [
    REASON_LINE[reason],
    "",
    `| Week | Reporters | Reports | Impact score | Trend | Plans | Channels |`,
    `| --- | --- | --- | --- | --- | --- | --- |`,
    `| ${week} | ${theme.reporters} | ${theme.items} | ${theme.weightedImpact} | ${spikeLine} | ${tierSummary(theme.tiers)} | ${sourceSummary(theme.sources)} |`,
    "",
    "### What users say",
    "",
    quotes.length > 0 ? quotes.map(quoteBlock).join("\n\n") : "_No verified quotes._",
    "",
    "---",
    `<sub>Drafted by Feedback-to-Ship and approved by a person. Every quote was checked word for word against the original feedback.</sub>`,
  ].join("\n");

  const labels = [TOOL_LABEL, theme.category === "bug" ? "bug" : theme.category, theme.urgency];
  return { title, bodyMarkdown: body, labels: [...new Set(labels)] };
}
