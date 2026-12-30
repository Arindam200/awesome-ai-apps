import { z } from "zod";
import { tagged } from "../../ai/prompts";
import type { GroundingRef } from "../../db/theme-repo";
import type { GroundingStatus } from "../../domain/theme";
import type { KnowledgeEntry } from "../../grounding/knowledge";
import { log } from "../../lib/logger";
import { cosineSimilarity } from "../../lib/vector";
import type { PipelineContext } from "../context";
import { themeWeekStats } from "../theme-stats";

/**
 * Only candidates at least this similar to a theme are shown to the judge model. Similarity alone is
 * never trusted for a match: it only decides which single issue and doc are worth asking about.
 */
export const CANDIDATE_THRESHOLD = 0.55;
const REPORT_SAMPLE = 4;
/** The judge reads what users actually wrote, not the model's summaries of it. */
const REPORT_CHARS = 400;

const JudgementSchema = z.object({ matches: z.boolean(), reason: z.string().max(300) });

export interface GroundingResult {
  readonly tracked: number;
  readonly answered: number;
  readonly checked: number;
}

interface Candidate {
  readonly entry: KnowledgeEntry;
  readonly score: number;
}

function best(
  entries: readonly KnowledgeEntry[],
  vectors: readonly number[][],
  query: readonly number[],
): Candidate | null {
  let top: Candidate | null = null;
  for (let i = 0; i < entries.length; i++) {
    const entry = entries[i];
    const vector = vectors[i];
    if (!entry || !vector) {
      continue;
    }
    const score = cosineSimilarity(vector, query);
    if (!top || score > top.score) {
      top = { entry, score };
    }
  }
  return top;
}

/**
 * Checks every theme of the week against the team's open issues and docs. An issue match makes it
 * ALREADY_TRACKED (no new ticket); a doc match makes it ANSWERED_IN_DOCS. Praise is skipped.
 */
export async function groundThemes(ctx: PipelineContext): Promise<GroundingResult> {
  const knowledge = await ctx.knowledge.load();
  // Tickets this tool filed are matched by their draft, not by similarity (see openEarlierTicket).
  const filed = knowledge.filter((entry) => entry.draftId !== undefined);
  const issues = knowledge.filter((entry) => entry.kind === "issue" && entry.draftId === undefined);
  const docs = knowledge.filter((entry) => entry.kind === "doc");
  const issueVectors = await ctx.embedder.embed(issues.map((entry) => entry.text));
  const docVectors = await ctx.embedder.embed(docs.map((entry) => entry.text));

  const result = { tracked: 0, answered: 0, checked: 0 };
  for (const themeWeek of ctx.repos.themes.listWeek(ctx.week)) {
    const theme = ctx.repos.themes.getTheme(themeWeek.themeId);
    if (!theme || theme.category === "praise") {
      continue;
    }
    const earlier = openEarlierTicket(ctx, theme.themeId, filed);
    if (earlier) {
      result.checked++;
      result.tracked++;
      ctx.repos.themes.setGrounding(theme.themeId, ctx.week, "ALREADY_TRACKED", {
        kind: "issue",
        title: earlier.title,
        url: earlier.url,
      });
      continue;
    }
    const stats = themeWeekStats(ctx.repos, theme.themeId, ctx.week);
    const reports = stats.members
      .slice(0, REPORT_SAMPLE)
      .map(({ item }) => `- ${item.text.slice(0, REPORT_CHARS)}`)
      .join("\n");
    const [query] = await ctx.embedder.embed([`${theme.title}\n${reports}`]);
    if (!query) {
      continue;
    }
    result.checked++;

    let status: GroundingStatus = "NEW";
    let ref: GroundingRef | null = null;
    const candidates: [GroundingStatus, Candidate | null][] = [
      ["ALREADY_TRACKED", best(issues, issueVectors, query)],
      ["ANSWERED_IN_DOCS", best(docs, docVectors, query)],
    ];
    for (const [candidateStatus, candidate] of candidates) {
      if (!candidate) {
        continue;
      }
      const considered = candidate.score >= CANDIDATE_THRESHOLD;
      const matches = considered && (await judge(ctx, reports, candidate.entry));
      log.debug("Grounding candidate", {
        theme: theme.title,
        candidate: candidate.entry.title,
        score: Number(candidate.score.toFixed(3)),
        considered,
        matches,
      });
      if (matches) {
        status = candidateStatus;
        ref = { kind: candidate.entry.kind, title: candidate.entry.title, url: candidate.entry.url };
        break;
      }
    }
    if (status === "ALREADY_TRACKED") {
      result.tracked++;
    } else if (status === "ANSWERED_IN_DOCS") {
      result.answered++;
    }
    ctx.repos.themes.setGrounding(theme.themeId, ctx.week, status, ref);
  }
  return result;
}

/**
 * A ticket this tool filed for the same theme in an earlier week that is still open: the theme is
 * tracked, so it isn't filed again. This week's own ticket doesn't count, so an approved draft whose
 * publishing was interrupted is still reconciled by the drafts step.
 */
function openEarlierTicket(
  ctx: PipelineContext,
  themeId: string,
  filed: readonly KnowledgeEntry[],
): KnowledgeEntry | null {
  const earlierDrafts = new Set(
    ctx.repos.tickets
      .listByTheme(themeId)
      .filter((draft) => draft.week < ctx.week)
      .map((draft) => draft.draftId),
  );
  return filed.find((entry) => entry.draftId !== undefined && earlierDrafts.has(entry.draftId)) ?? null;
}

async function judge(ctx: PipelineContext, reports: string, entry: KnowledgeEntry): Promise<boolean> {
  // The matching section is always included: a long doc's context is cut, and the answer may be past the cut.
  const body =
    entry.kind === "doc"
      ? `Matching section:\n${entry.text}\n\nFull document (may be cut):\n${entry.context}`
      : entry.context;
  const existing = tagged("existing", `${entry.kind}: ${entry.title}\n\n${body}`);
  const input = `${tagged("reports", reports)}\n${existing}`;
  const reply = await ctx.models.runJson("grounding-judge", input, JudgementSchema);
  ctx.repos.runs.addTokens(ctx.runId, reply.usage.inputTokens, reply.usage.outputTokens);
  return reply.value.matches;
}
