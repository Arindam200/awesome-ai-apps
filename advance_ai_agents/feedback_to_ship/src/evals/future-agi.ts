import { Evaluator } from "@future-agi/agent-learning-kit";
import type { EvalCheck } from "../contract/schemas";
import { log } from "../lib/logger";
import type { Repositories } from "../pipeline/context";
import { themeWeekStats } from "../pipeline/theme-stats";

/**
 * Model-graded check on Future AGI: are the theme titles and summaries behind each ticket grounded in
 * what users actually wrote? Runs on Future AGI's own evaluator model (turing_flash) with Future AGI
 * credits, so no other model key is needed. Skipped when the Future AGI keys aren't set.
 */

export const FUTURE_AGI_TEMPLATE = "groundedness";
export const FUTURE_AGI_MODEL = "turing_flash";
const PASS_AT = 0.8;
const MAX_CONTEXT_CHARS = 6_000;

export interface FutureAgiKeys {
  readonly apiKey: string;
  readonly secretKey: string;
}

/** Normalises an evaluator output (number, boolean or pass/fail text) to 0..1, or null if unreadable. */
export function scoreOf(output: unknown): number | null {
  if (typeof output === "number" && Number.isFinite(output)) {
    return Math.min(Math.max(output, 0), 1);
  }
  if (typeof output === "boolean") {
    return output ? 1 : 0;
  }
  if (typeof output === "string") {
    const text = output.trim().toLowerCase();
    if (["passed", "pass", "true", "yes"].includes(text)) {
      return 1;
    }
    if (["failed", "fail", "false", "no"].includes(text)) {
      return 0;
    }
    const numeric = Number(text);
    return Number.isFinite(numeric) ? Math.min(Math.max(numeric, 0), 1) : null;
  }
  return null;
}

/** The Future AGI check, or why it has no result this time (shown by `npm run eval`). */
export type FutureAgiOutcome = { readonly check: EvalCheck } | { readonly skipped: string };

export async function ticketGroundedness(
  repos: Repositories,
  week: string,
  keys: FutureAgiKeys,
): Promise<FutureAgiOutcome> {
  const drafts = repos.tickets.list().filter((draft) => draft.week === week);
  if (drafts.length === 0) {
    return { skipped: "this run drafted no tickets to grade" };
  }
  const rows = drafts.map((draft) => {
    const stats = themeWeekStats(repos, draft.themeId, week);
    const summaries = stats.members.flatMap(({ triage }) => (triage ? [`- ${triage.summary}`] : []));
    return {
      query:
        "Do this ticket's title and summaries describe what the users reported, without adding anything?",
      response: `${draft.title}\n${summaries.join("\n")}`,
      context: stats.members
        .map(({ item }) => item.text)
        .join("\n---\n")
        .slice(0, MAX_CONTEXT_CHARS),
    };
  });

  try {
    const evaluator = new Evaluator({ fiApiKey: keys.apiKey, fiSecretKey: keys.secretKey });
    const result = await evaluator.evaluate(
      FUTURE_AGI_TEMPLATE,
      {
        query: rows.map((r) => r.query),
        response: rows.map((r) => r.response),
        context: rows.map((r) => r.context),
      },
      { modelName: FUTURE_AGI_MODEL },
    );
    const scores = result.eval_results.map((r) => scoreOf(r?.output)).filter((s): s is number => s !== null);
    if (scores.length === 0) {
      log.warn("Future AGI returned no readable scores", {
        status: result.status,
        reason: result.reasonCode,
      });
      return { skipped: "Future AGI returned no readable scores (see the log)" };
    }
    const score = Math.round((scores.reduce((sum, s) => sum + s, 0) / scores.length) * 1000) / 1000;
    const check: EvalCheck = {
      id: "ticket-groundedness",
      label: "Ticket text faithful to feedback",
      score,
      passed: score >= PASS_AT,
      details: `Future AGI ${FUTURE_AGI_TEMPLATE} (${FUTURE_AGI_MODEL}) over ${scores.length} of ${drafts.length} drafts`,
      method: "future-agi",
    };
    return { check };
  } catch (error) {
    // A Future AGI outage must not hide the code-graded results, so this check is skipped instead.
    const message = error instanceof Error ? error.message : String(error);
    log.error("Future AGI evaluation failed; skipping it", { error: message });
    return { skipped: `the Future AGI request failed: ${message}` };
  }
}
