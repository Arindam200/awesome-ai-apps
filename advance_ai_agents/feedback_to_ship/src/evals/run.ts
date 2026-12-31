import { join } from "node:path";
import { hasFutureAgiKeys, loadPrices } from "../config/env";
import { CONTRACT_VERSION, type EvalsFile } from "../contract/schemas";
import type { RunRecord } from "../db/run-repo";
import { estimateCost } from "../export/build";
import { writeContractFile } from "../export/write";
import type { Repositories } from "../pipeline/context";
import { runCodeChecks } from "./checks";
import { ticketGroundedness } from "./future-agi";
import { loadEvalLabels } from "./labels";
import { buildRunView, pickRun } from "./view";

export interface EvalOutcome {
  readonly run: RunRecord;
  readonly file: EvalsFile;
  /** Checks with nothing to judge in this run. */
  readonly notApplicable: string[];
  /** Why the Future AGI check has no result (missing keys, no drafts, a failed request), or null. */
  readonly futureAgiSkipped: string | null;
}

/**
 * Scores a run against the planted ground truth and writes `out/evals.json`. Shared by `npm run eval`
 * and the API. Code checks need no keys; the Future AGI check runs only when its keys are set.
 */
export async function evaluateRun(
  repos: Repositories,
  paths: { dataDir: string; outDir: string },
  runId?: string,
): Promise<EvalOutcome> {
  const labels = await loadEvalLabels(join(paths.dataDir, "eval-labels.json"));
  const run = pickRun(repos, runId);
  const { checks, notApplicable } = runCodeChecks(buildRunView(repos, labels, run));

  let futureAgiSkipped: string | null =
    "set FI_API_KEY and FI_SECRET_KEY to grade ticket text with turing_flash";
  if (hasFutureAgiKeys()) {
    const outcome = await ticketGroundedness(repos, run.week, {
      apiKey: process.env.FI_API_KEY ?? "",
      secretKey: process.env.FI_SECRET_KEY ?? "",
    });
    if ("check" in outcome) {
      checks.push(outcome.check);
      futureAgiSkipped = null;
    } else {
      futureAgiSkipped = outcome.skipped;
    }
  }

  const cost = estimateCost(run.inputTokens, run.outputTokens, loadPrices());
  const file: EvalsFile = {
    schemaVersion: CONTRACT_VERSION,
    generatedAt: new Date().toISOString(),
    runId: run.runId,
    week: run.week,
    checks,
    costPer100Items:
      cost === null || run.itemsTotal === 0
        ? null
        : Math.round((cost / run.itemsTotal) * 100 * 10_000) / 10_000,
  };
  await writeContractFile(paths.outDir, "evals.json", file);
  return { run, file, notApplicable, futureAgiSkipped };
}
