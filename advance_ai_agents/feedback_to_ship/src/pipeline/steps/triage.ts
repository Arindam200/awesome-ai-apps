import { tagged } from "../../ai/prompts";
import { TriageOutputSchema, type TriageResult } from "../../domain/triage";
import { log } from "../../lib/logger";
import type { PipelineContext } from "../context";

export class SimulatedCrashError extends Error {
  override readonly name = "SimulatedCrashError";
}

/** Whether `quote` appears in `text`, ignoring differences in whitespace only. */
export function isVerbatim(quote: string, text: string): boolean {
  const squash = (value: string) => value.replace(/\s+/g, " ").trim();
  const needle = squash(quote);
  return needle.length > 0 && squash(text).includes(needle);
}

/**
 * Triages one item. A stored result is returned as is, so an item is never sent to the model twice,
 * not even after a hard kill between Omega checkpoints. The quote is verified by code, never trusted.
 */
export async function triageItem(ctx: PipelineContext, itemId: string): Promise<TriageResult> {
  const existing = ctx.repos.triage.get(itemId);
  if (existing) {
    return existing;
  }
  const item = ctx.repos.feedback.getById(itemId);
  if (!item) {
    throw new Error(`Feedback item ${itemId} not found`);
  }
  if (ctx.crash && ctx.crash.triaged >= ctx.crash.after) {
    throw new SimulatedCrashError(`Simulated crash after ${ctx.crash.after} items (resume demo)`);
  }

  const reply = await ctx.models.runJson("triage", tagged("feedback", item.text), TriageOutputSchema);
  const result: TriageResult = {
    ...reply.value,
    itemId,
    runId: ctx.runId,
    quoteVerified: isVerbatim(reply.value.exactQuote, item.text),
    inputTokens: reply.usage.inputTokens,
    outputTokens: reply.usage.outputTokens,
  };
  if (!result.quoteVerified) {
    log.warn("Model quote is not verbatim; it will not be shown", { itemId });
  }
  ctx.repos.triage.save(result);
  ctx.repos.runs.addTokens(ctx.runId, result.inputTokens, result.outputTokens);
  if (ctx.crash) {
    ctx.crash.triaged++;
  }
  return result;
}
