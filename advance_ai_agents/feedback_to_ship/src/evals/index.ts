/**
 * Scores a run against the planted ground truth and writes out/evals.json for the dashboard.
 *
 *   npm run eval                       latest offline or live run
 *   npm run eval -- --run <runId>      a specific run
 *   npm run eval -- --strict           exit with code 1 if any check fails (for CI)
 *
 * Code checks need no API keys. The Future AGI check runs when FI_API_KEY and FI_SECRET_KEY are set.
 */
import { parseArgs } from "node:util";
import type { EvalCheck } from "../contract/schemas";
import { openDatabase } from "../db/connection";
import { createRepositories } from "../pipeline/context";
import { defaultPaths } from "../pipeline/setup";
import { evaluateRun } from "./run";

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
  const db = openDatabase(paths.database);
  try {
    const { run, file, notApplicable, futureAgiSkipped } = await evaluateRun(
      createRepositories(db),
      paths,
      values.run,
    );
    const passed = file.checks.filter((c) => c.passed).length;
    print(`Evals for ${run.runId} (${run.week}, ${run.status}): ${passed}/${file.checks.length} passed\n`);
    print(file.checks.map(formatCheck).join("\n"));
    for (const label of notApplicable) {
      print(`  n/a        ${label.padEnd(44)} nothing to judge in this run`);
    }
    if (futureAgiSkipped) {
      print(
        "\n  Future AGI check skipped: set FI_API_KEY and FI_SECRET_KEY to grade ticket text with turing_flash.",
      );
    }
    print("\nWrote out/evals.json");
    if (values.strict && passed < file.checks.length) {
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
