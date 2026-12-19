/**
 * Scores a run against the planted ground truth and writes out/evals.json for the dashboard.
 *
 *   npm run eval                       latest run of the labeled week
 *   npm run eval -- --run <runId>      a specific run
 *   npm run eval -- --strict           exit with code 1 if any check fails (for CI)
 *
 * Code checks need no API keys. The Future AGI check runs when FI_API_KEY and FI_SECRET_KEY are set.
 */
import { join } from "node:path";
import { parseArgs } from "node:util";
import { hasFutureAgiKeys, loadPrices } from "../config/env";
import { CONTRACT_VERSION, type EvalCheck, type EvalsFile } from "../contract/schemas";
import { openDatabase } from "../db/connection";
import { estimateCost } from "../export/build";
import { writeContractFile } from "../export/write";
import { createRepositories } from "../pipeline/context";
import { defaultPaths } from "../pipeline/setup";
import { runCodeChecks } from "./checks";
import { ticketGroundedness } from "./future-agi";
import { loadEvalLabels } from "./labels";
import { buildRunView, pickRun } from "./view";

const print = (text: string) => process.stdout.write(`${text}\n`);

function formatCheck(check: EvalCheck): string {
  const mark = check.passed ? "PASS" : "FAIL";
  const score = `${Math.round(check.score * 100)}%`.padStart(4);
  return `  ${mark}  ${score}  ${check.label.padEnd(44)} ${check.details}`;
}

async function main(): Promise<void> {
  const { values } = parseArgs({
    options: { run: { type: "string" }, strict: { type: "boolean", default: false } },
  });
  const paths = defaultPaths();
  const labels = await loadEvalLabels(join(paths.dataDir, "eval-labels.json"));
  const db = openDatabase(paths.database);
  try {
    const repos = createRepositories(db);
    const run = pickRun(repos, values.run);
    const view = buildRunView(repos, labels, run);
    const { checks, notApplicable } = runCodeChecks(view);

    if (hasFutureAgiKeys()) {
      const fiCheck = await ticketGroundedness(repos, run.week, {
        apiKey: process.env.FI_API_KEY ?? "",
        secretKey: process.env.FI_SECRET_KEY ?? "",
      });
      if (fiCheck) {
        checks.push(fiCheck);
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

    const passed = checks.filter((c) => c.passed).length;
    print(`Evals for ${run.runId} (${run.week}, ${run.status}): ${passed}/${checks.length} passed\n`);
    print(checks.map(formatCheck).join("\n"));
    for (const label of notApplicable) {
      print(`  n/a        ${label.padEnd(44)} nothing to judge in this run`);
    }
    if (!hasFutureAgiKeys()) {
      print(
        "\n  Future AGI check skipped: set FI_API_KEY and FI_SECRET_KEY to grade ticket text with turing_flash.",
      );
    }
    print("\nWrote out/evals.json");
    if (values.strict && passed < checks.length) {
      process.exitCode = 1;
    }
  } finally {
    db.close();
  }
}

main().catch((error: unknown) => {
  process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
  process.exitCode = 1;
});
