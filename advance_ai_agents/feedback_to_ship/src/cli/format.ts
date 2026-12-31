import type { RunRecord } from "../db/run-repo";
import type { TicketDraftRecord } from "../db/ticket-repo";
import type { RunSummary } from "../pipeline/runner";

/** Plain-text output for the terminal. */

export function formatRun(run: RunRecord): string {
  const tokens = `${run.inputTokens.toLocaleString()} in / ${run.outputTokens.toLocaleString()} out tokens`;
  const failedSources = run.sources.filter((source) => source.error);
  const lines = [
    `${run.runId}  ${run.week}  ${run.mode}  ${run.status.toUpperCase()}`,
    `  items: ${run.itemsTotal}   ${tokens}`,
    ...run.sources.map(
      (s) =>
        `  source: ${s.name}: ${s.error ? `FAILED (${s.error})` : `${s.accepted} accepted, ${s.rejected} skipped`}`,
    ),
  ];
  if (run.error) {
    lines.push(`  error: ${run.error}`);
  }
  if (failedSources.length > 0) {
    lines.push("  warning: some sources failed; this week's numbers may be incomplete");
  }
  return lines.join("\n");
}

export function formatDraft(draft: TicketDraftRecord): string {
  const url = draft.publishedUrl ? `  ${draft.publishedUrl}` : "";
  return `  ${draft.draftId}  [${draft.reason}]  ${draft.status}  ${draft.title}${url}`;
}

export function formatSummary(summary: RunSummary): string {
  const lines = [formatRun(summary.run)];
  if (summary.pending.length > 0) {
    lines.push("", "Waiting for your decision:");
    lines.push(...summary.pending.map(formatDraft));
    lines.push(
      "",
      "Review with:  npm run cli -- show <draftId>",
      "Decide with:  npm run cli -- approve <draftId>   or   npm run cli -- reject <draftId>",
    );
  }
  return lines.join("\n");
}
