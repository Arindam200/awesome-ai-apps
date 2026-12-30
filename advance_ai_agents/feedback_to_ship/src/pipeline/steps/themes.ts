import { z } from "zod";
import { tagged } from "../../ai/prompts";
import { inTransaction } from "../../db/connection";
import type { ThemeRecord } from "../../db/theme-repo";
import type { Category } from "../../domain/triage";
import { textFingerprint } from "../../lib/fingerprint";
import { cosineSimilarity } from "../../lib/vector";
import type { PipelineContext } from "../context";

/**
 * Two items belong to the same theme when their summaries are at least this similar. Tuned on the
 * demo data with Qwen3-Embedding-8B: paraphrases of one complaint score about 0.8-0.9, while related but
 * different problems score below 0.7.
 */
export const THEME_SIMILARITY_THRESHOLD = 0.75;
const NAMING_SAMPLE = 5;

const ThemeTitleSchema = z.object({ title: z.string().min(3).max(80) });

interface Cluster {
  readonly themeId: string;
  readonly isNew: boolean;
  title: string;
  category: Category;
  readonly firstSeenWeek: string;
  centroid: number[];
  memberCount: number;
  readonly added: { itemId: string; similarity: number; summary: string }[];
}

export interface ThemeAssignmentResult {
  readonly assigned: number;
  readonly newThemes: number;
  readonly themesThisWeek: number;
}

/**
 * Text that represents an item for clustering. Only the summary: the same question is sometimes
 * labeled `question` and sometimes `feature`, and the label must not split one theme in two.
 */
export const embeddingText = (summary: string) => summary;

function addToCentroid(centroid: readonly number[], count: number, vector: readonly number[]): number[] {
  return centroid.map((value, i) => (value * count + (vector[i] ?? 0)) / (count + 1));
}

function bestMatch(
  clusters: readonly Cluster[],
  vector: readonly number[],
): { cluster: Cluster; score: number } | null {
  let best: { cluster: Cluster; score: number } | null = null;
  for (const cluster of clusters) {
    const score = cosineSimilarity(cluster.centroid, vector);
    if (!best || score > best.score) {
      best = { cluster, score };
    }
  }
  return best;
}

/**
 * Assigns this week's triaged items to themes. An item joins the most similar existing theme (from any
 * week) above the threshold, otherwise it starts a new theme. Matching against earlier weeks' themes is
 * what lets the trend step say "same Safari bug as week 1". Clustering happens in memory and everything
 * is written in one transaction, so a crash mid-step leaves nothing half-assigned.
 */
export async function assignThemes(ctx: PipelineContext): Promise<ThemeAssignmentResult> {
  const results = ctx.repos.triage.listByWeek(ctx.week);
  const already = ctx.repos.themes.membershipOf(results.map((r) => r.itemId));
  const pending = results.filter((r) => !already.has(r.itemId));

  const vectors = await ctx.embedder.embed(pending.map((r) => embeddingText(r.summary)));
  const clusters: Cluster[] = ctx.repos.themes.listThemes().map((theme: ThemeRecord) => ({
    ...theme,
    isNew: false,
    added: [],
  }));

  pending.forEach((result, index) => {
    const vector = vectors[index] as number[];
    const match = bestMatch(clusters, vector);
    if (match && match.score >= THEME_SIMILARITY_THRESHOLD) {
      const { cluster } = match;
      cluster.centroid = addToCentroid(cluster.centroid, cluster.memberCount, vector);
      cluster.memberCount++;
      cluster.added.push({ itemId: result.itemId, similarity: match.score, summary: result.summary });
      return;
    }
    clusters.push({
      themeId: `thm_${textFingerprint(`${ctx.week}:${result.itemId}`).slice(0, 12)}`,
      isNew: true,
      title: result.summary.slice(0, 80),
      category: result.category,
      firstSeenWeek: ctx.week,
      centroid: vector,
      memberCount: 1,
      added: [{ itemId: result.itemId, similarity: 1, summary: result.summary }],
    });
  });

  const created = clusters.filter((cluster) => cluster.isNew);
  for (const cluster of created) {
    cluster.title = await nameTheme(
      ctx,
      cluster.added.map((a) => a.summary),
    );
  }

  inTransaction(ctx.db, () => {
    for (const cluster of clusters) {
      if (cluster.added.length === 0) {
        continue;
      }
      if (cluster.isNew) {
        ctx.repos.themes.createTheme(cluster);
      } else {
        ctx.repos.themes.updateCentroid(cluster.themeId, cluster.centroid, cluster.memberCount, ctx.week);
      }
      for (const member of cluster.added) {
        ctx.repos.themes.addMember(member.itemId, cluster.themeId, ctx.week, member.similarity);
      }
    }
  });

  return {
    assigned: pending.length,
    newThemes: created.length,
    themesThisWeek: ctx.repos.themes.themeIdsInWeek(ctx.week).length,
  };
}

async function nameTheme(ctx: PipelineContext, summaries: readonly string[]): Promise<string> {
  const sample = summaries
    .slice(0, NAMING_SAMPLE)
    .map((summary) => `- ${summary}`)
    .join("\n");
  const reply = await ctx.models.runJson("theme-namer", tagged("summaries", sample), ThemeTitleSchema);
  ctx.repos.runs.addTokens(ctx.runId, reply.usage.inputTokens, reply.usage.outputTokens);
  return reply.value.title.replace(/[."']+$/g, "").trim();
}
