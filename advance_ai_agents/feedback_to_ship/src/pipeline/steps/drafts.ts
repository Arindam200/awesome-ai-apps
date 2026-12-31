import type { ThemeWeekRecord } from "../../db/theme-repo";
import type { TicketReason } from "../../domain/ticket";
import { textFingerprint } from "../../lib/fingerprint";
import { log } from "../../lib/logger";
import { renderTicket } from "../../tickets/render";
import type { PipelineContext } from "../context";
import { selectQuotes } from "../quotes";
import { themeWeekStats } from "../theme-stats";
import { publishDraft } from "./publish";

const QUOTES_PER_TICKET = 5;

export interface DraftSummary {
  readonly draftId: string;
  readonly title: string;
  readonly reason: TicketReason;
}

/**
 * Why a theme needs a ticket this week, or null. P0 always does; a spike does when nobody tracks it
 * yet. Anything already tracked never gets a second ticket.
 */
export function ticketReason(
  week: Pick<ThemeWeekRecord, "urgency" | "isSpike" | "grounding">,
): TicketReason | null {
  if (week.grounding === "ALREADY_TRACKED") {
    return null;
  }
  if (week.urgency === "p0") {
    return "p0";
  }
  return week.isSpike && week.grounding === "NEW" ? "spike" : null;
}

/**
 * Drafts one ticket per qualifying theme; drafts are created once per theme and week. Returns only the
 * drafts still waiting for a decision, so they are the only ones the approval step pauses for.
 */
export async function createDrafts(ctx: PipelineContext): Promise<{ drafts: DraftSummary[] }> {
  if (!ctx.createDrafts) {
    return { drafts: [] };
  }
  const drafts: DraftSummary[] = [];
  for (const week of ctx.repos.themes.listWeek(ctx.week)) {
    const reason = ticketReason(week);
    const theme = reason ? ctx.repos.themes.getTheme(week.themeId) : null;
    if (!reason || !theme) {
      continue;
    }
    const stats = themeWeekStats(ctx.repos, theme.themeId, ctx.week);
    const quotes = selectQuotes(stats.members, QUOTES_PER_TICKET);
    const ticket = renderTicket({
      week: ctx.week,
      reason,
      quotes,
      theme: { ...stats, ...week, title: theme.title, category: theme.category },
    });
    const stored = ctx.repos.tickets.createOnce({
      draftId: `drf_${textFingerprint(`${theme.themeId}:${ctx.week}`).slice(0, 12)}`,
      runId: ctx.runId,
      themeId: theme.themeId,
      week: ctx.week,
      reason,
      title: ticket.title,
      bodyMarkdown: ticket.bodyMarkdown,
      labels: ticket.labels,
      quotes,
    });
    // A re-run never asks again about a decided draft. An approved draft whose publishing failed last
    // time (e.g. GitHub was down) is published now; rejected and published ones are left alone.
    if (stored.status === "APPROVED") {
      try {
        await publishDraft(ctx, stored.draftId);
      } catch (error) {
        // One old ticket that still can't be published must not block this week's new drafts.
        log.warn("Couldn't publish an earlier approved draft; it will be retried on the next run", {
          draftId: stored.draftId,
          error: error instanceof Error ? error.message : String(error),
        });
      }
      continue;
    }
    if (stored.status !== "PENDING") {
      continue;
    }
    const owned = stored.runId === ctx.runId ? stored : ctx.repos.tickets.adopt(stored.draftId, ctx.runId);
    drafts.push({ draftId: owned.draftId, title: owned.title, reason: owned.reason });
  }
  return { drafts };
}
