import type { PipelineContext } from "../context";

export interface PublishOutcome {
  readonly draftId: string;
  /** What is stored after this step; an approved draft that a stale "no" reaches stays APPROVED. */
  readonly status: "PUBLISHED" | "REJECTED" | "APPROVED";
  readonly url: string | null;
}

/**
 * Runs after the approval step said yes. Safe to repeat: a published draft returns its stored link, and
 * the publisher itself refuses to create a second ticket for the same draft.
 */
export async function publishDraft(ctx: PipelineContext, draftId: string): Promise<PublishOutcome> {
  let draft = ctx.repos.tickets.require(draftId);
  if (draft.status === "PUBLISHED") {
    return { draftId, status: "PUBLISHED", url: draft.publishedUrl };
  }
  // The stored decision wins: a draft someone rejected is never published, whatever the workflow says.
  if (draft.status === "REJECTED") {
    return { draftId, status: "REJECTED", url: null };
  }
  if (draft.status === "PENDING") {
    // The decision arrived through Omega directly (not the CLI or API): record it too.
    draft = ctx.repos.tickets.decide(draftId, { approved: true, by: "workflow" });
  }
  const { url } = await ctx.publisher.publish(draft);
  const published = ctx.repos.tickets.markPublished(draftId, url);
  return { draftId, status: "PUBLISHED", url: published.publishedUrl };
}

/** Runs after the approval step said no. An approved draft is left as it is. */
export function rejectDraft(ctx: PipelineContext, draftId: string): PublishOutcome {
  const draft = ctx.repos.tickets.require(draftId);
  if (draft.status === "PENDING") {
    ctx.repos.tickets.decide(draftId, { approved: false, by: "workflow" });
    return { draftId, status: "REJECTED", url: null };
  }
  // Report what is actually stored rather than claiming a rejection that didn't happen.
  return { draftId, status: draft.status, url: draft.publishedUrl };
}
