/**
 * Feedback-to-Ship command line.
 *
 *   npm run cli -- seed-history                 process the prepared history weeks (spike baseline)
 *   npm run cli -- run [--week 2026-W51] [--live] [--crash-after 12]
 *   npm run cli -- resume <runId>
 *   npm run cli -- show <draftId>
 *   npm run cli -- approve <draftId> [--note "..."] [--body-file edited.md]
 *   npm run cli -- reject <draftId> [--note "..."]
 *   npm run cli -- status
 *   npm run cli -- export [--week 2026-W51]
 */
import { parseArgs } from "node:util";
import { ConfigError } from "../config/env";
import { RunConflictError } from "../pipeline/runner";
import { openServices } from "../pipeline/setup";
import * as commands from "./commands";

const USAGE = `Usage: npm run cli -- <command> [options]

Commands:
  seed-history                 Process the prepared history weeks (the spike baseline)
  run                          Ingest a week and run the pipeline
      --week <2026-W51>        Week to process (offline: the sample's week; live: this week)
      --live                   Read real GitHub/Discord and publish to GitHub (needs .env settings)
      --crash-after <n>        Simulate a crash after n items, to demo resume
  resume <runId>               Continue a crashed or failed run from its last checkpoint
  show <draftId>               Print a ticket draft
  approve <draftId>            Approve and publish a draft  [--note "..."] [--body-file edited.md]
  reject <draftId>             Reject a draft  [--note "..."]
  status                       List runs and drafts
  export                       Rewrite the dashboard JSON in out/  [--week <2026-W51>]`;

function positiveInt(value: string | undefined, flag: string): number | undefined {
  if (value === undefined) {
    return undefined;
  }
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 0) {
    throw new ConfigError(`${flag} must be a non-negative whole number`);
  }
  return parsed;
}

function requireArg(value: string | undefined, name: string): string {
  if (!value) {
    throw new ConfigError(`Missing <${name}>.\n\n${USAGE}`);
  }
  return value;
}

async function main(argv: string[]): Promise<void> {
  const { values, positionals } = parseArgs({
    args: argv,
    allowPositionals: true,
    options: {
      week: { type: "string" },
      live: { type: "boolean", default: false },
      "crash-after": { type: "string" },
      note: { type: "string" },
      "body-file": { type: "string" },
      help: { type: "boolean", short: "h", default: false },
    },
  });
  const [command, target] = positionals;
  if (!command || values.help) {
    process.stdout.write(`${USAGE}\n`);
    return;
  }
  const options: commands.CommandOptions = {
    week: values.week,
    live: values.live,
    crashAfter: positiveInt(values["crash-after"], "--crash-after"),
    note: values.note,
    bodyFile: values["body-file"],
  };

  const services = await openServices();
  try {
    switch (command) {
      case "seed-history":
        return await commands.seedHistory(services);
      case "run":
        return await commands.run(services, options);
      case "resume":
        return await commands.resume(services, requireArg(target, "runId"), options);
      case "show":
        return commands.show(services, requireArg(target, "draftId"));
      case "approve":
        return await commands.decide(services, requireArg(target, "draftId"), true, options);
      case "reject":
        return await commands.decide(services, requireArg(target, "draftId"), false, options);
      case "status":
        return commands.status(services);
      case "export":
        return await commands.exportOnly(services, options);
      default:
        throw new ConfigError(`Unknown command '${command}'.\n\n${USAGE}`);
    }
  } finally {
    services.close();
  }
}

main(process.argv.slice(2)).catch((error: unknown) => {
  // Expected problems get a clean message; anything else keeps its stack for debugging.
  if (error instanceof ConfigError || error instanceof RunConflictError) {
    process.stderr.write(`${error.message}\n`);
  } else {
    process.stderr.write(`${error instanceof Error ? (error.stack ?? error.message) : String(error)}\n`);
  }
  process.exitCode = 1;
});
