import { readFile } from "node:fs/promises";
import { exportAll } from "../export/write";
import { listHistoryWeeks } from "../ingest/history";
import { decideDraft, resumeRun, startRun } from "../pipeline/runner";
import type { Services } from "../pipeline/setup";
import { formatDraft, formatRun, formatSummary } from "./format";

export interface CommandOptions {
  readonly week?: string;
  readonly live?: boolean;
  readonly crashAfter?: number;
  readonly note?: string;
  readonly bodyFile?: string;
}

const print = (text: string) => process.stdout.write(`${text}\n`);

/** A failed run must fail the command too, so cron jobs and scripts notice. Paused is not a failure. */
function exitStatusFor(summary: { run: { status: string } }): void {
  if (summary.run.status === "failed") {
    process.exitCode = 1;
  }
}

async function exportAndReport(services: Services): Promise<void> {
  const written = await exportAll(services.repos, services.paths.outDir);
  print(`\nDashboard data updated: ${written.map((name) => `out/${name}`).join(", ")}`);
}

/** Runs every prepared history week that hasn't been processed yet, building the spike baseline. */
export async function seedHistory(services: Services): Promise<void> {
  const weeks = await listHistoryWeeks(services.paths.historyDir);
  for (const week of weeks) {
    const latest = services.repos.runs.latestForWeek(week);
    if (latest?.status === "completed") {
      print(`${week}: already processed (${latest.runId})`);
      continue;
    }
    const summary = await startRun(services, { mode: "history", week });
    print(formatRun(summary.run));
    exitStatusFor(summary);
  }
  await exportAndReport(services);
}

export async function run(services: Services, options: CommandOptions): Promise<void> {
  const summary = await startRun(services, {
    mode: options.live ? "live" : "offline",
    week: options.week,
    crashAfter: options.crashAfter,
  });
  print(formatSummary(summary));
  if (summary.run.status === "failed") {
    print(`\nResume with:  npm run cli -- resume ${summary.run.runId}`);
  }
  await exportAndReport(services);
  exitStatusFor(summary);
}

export async function resume(services: Services, runId: string, options: CommandOptions): Promise<void> {
  const summary = await resumeRun(services, runId, { crashAfter: options.crashAfter });
  print(formatSummary(summary));
  await exportAndReport(services);
  exitStatusFor(summary);
}

export async function decide(
  services: Services,
  draftId: string,
  approved: boolean,
  options: CommandOptions,
): Promise<void> {
  const editedBody = options.bodyFile ? await readFile(options.bodyFile, "utf8") : undefined;
  const summary = await decideDraft(services, draftId, {
    approved,
    by: process.env.USER ?? process.env.USERNAME ?? "cli",
    note: options.note,
    editedBody,
  });
  const draft = services.repos.tickets.require(draftId);
  print(formatDraft(draft));
  print("");
  print(formatSummary(summary));
  await exportAndReport(services);
  exitStatusFor(summary);
}

export function show(services: Services, draftId: string): void {
  const draft = services.repos.tickets.require(draftId);
  print(formatDraft(draft));
  print(`\nTitle: ${draft.title}\nLabels: ${draft.labels.join(", ")}\n`);
  print(draft.bodyMarkdown);
}

export function status(services: Services): void {
  const runs = services.repos.runs.list();
  if (runs.length === 0) {
    print("No runs yet. Start with:  npm run cli -- seed-history   then   npm run cli -- run");
    return;
  }
  for (const record of runs) {
    print(formatRun(record));
    for (const draft of services.repos.tickets.listByRun(record.runId)) {
      print(formatDraft(draft));
    }
    print("");
  }
}

export async function exportOnly(services: Services, options: CommandOptions): Promise<void> {
  const written = await exportAll(services.repos, services.paths.outDir, options.week);
  print(`Wrote ${written.map((name) => `out/${name}`).join(", ")}`);
}
