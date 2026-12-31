import { randomUUID } from "node:crypto";
import {
  type AgentWorkflowCheckpoint,
  AgentWorkflowRunner,
  type AgentWorkflowRunOutput,
  type AgentWorkflowStreamEvent,
  createOmega,
  type JsonObject,
  type JsonValue,
  workflowApprovalQueue,
  workflowRunRecord,
} from "@future-agi/omega-core";
import { inTransaction } from "../db/connection";
import type { RunMode, RunRecord } from "../db/run-repo";
import type { TicketDraftRecord } from "../db/ticket-repo";
import { shiftWeek, WeekIdSchema, weekOf } from "../domain/week";
import { collectWeek } from "../ingest/collect";
import { CustomerDirectory } from "../ingest/customers";
import { loadHistoryWeek } from "../ingest/history";
import { NoFeedbackError, RunBusyError, RunConflictError } from "../lib/errors";
import { log } from "../lib/logger";
import type { PipelineContext } from "./context";
import { assertDataset, checkDataset, datasetFor, modeSetup, type Services, sampleWeek } from "./setup";
import { pipelineTools, type WeeklyInput, weeklyWorkflow } from "./workflow";

/** Items triaged at once; Token Factory handles this comfortably and it keeps the demo quick. */
const MAX_CONCURRENCY = 4;

export { RunConflictError };

export interface RunSummary {
  readonly run: RunRecord;
  readonly pending: TicketDraftRecord[];
}

export interface StartOptions {
  readonly mode: RunMode;
  readonly week?: string;
  readonly crashAfter?: number;
}

async function resolveWeek(services: Services, options: StartOptions): Promise<string> {
  if (options.week) {
    return WeekIdSchema.parse(options.week);
  }
  if (options.mode === "history") {
    throw new Error("History runs need an explicit week");
  }
  // Offline replays the sample's week. Live processes the last full week (Monday to Sunday, UTC), so a
  // Monday-morning run digests the whole previous week instead of a few hours of the new one.
  return options.mode === "offline" ? sampleWeek(services.paths) : lastFullWeek();
}

export function lastFullWeek(now = new Date()): string {
  return shiftWeek(weekOf(now), -1);
}

/** A "running" run with no sign of life for this long is treated as crashed and may be resumed. */
export const STALE_RUN_MS = 5 * 60_000;

/**
 * Resolves the week a run would process and refuses if that week already has an unfinished run (a
 * second one would race the first for the same themes and drafts). Cheap: no ingest, no model calls,
 * so the API can answer synchronously before starting the run in the background.
 */
export async function checkCanStart(services: Services, options: StartOptions): Promise<string> {
  const week = await resolveWeek(services, options);
  const active = services.repos.runs.latestForWeek(week);
  if (active && active.status !== "completed") {
    const next =
      active.status === "paused"
        ? "Approve or reject its drafts first."
        : `Resume it with: npm run cli -- resume ${active.runId}`;
    throw new RunConflictError(`Run ${active.runId} for ${week} is ${active.status}. ${next}`);
  }
  // History weeks are the spike baseline; reading demo or live feedback into one would mix the two.
  if (active?.mode === "history" && options.mode !== "history") {
    throw new RunConflictError(`${week} holds a history week (the spike baseline). Pick another week.`);
  }
  assertNoActiveRun(services);
  // Only checked here; the dataset is recorded once feedback is actually stored (see startRun).
  checkDataset(services.db, services.repos.runs.list(), datasetFor(options.mode));
  return week;
}

/**
 * Themes are shared across weeks: a run for one week can update a theme another week's run is also
 * updating. So only one run works at a time, in any process (the API serializes its own jobs; this also
 * covers the CLI). A "running" run with no recent activity has crashed and doesn't count.
 */
function assertNoActiveRun(services: Services, except?: string, now = new Date()): void {
  for (const run of services.repos.runs.list()) {
    if (run.runId === except || run.status !== "running") {
      continue;
    }
    if (now.getTime() - services.repos.runs.lastActivity(run.runId).getTime() < STALE_RUN_MS) {
      throw new RunBusyError(
        `Run ${run.runId} for ${run.week} is still running. Try again when it finishes.`,
      );
    }
  }
}

/** Refuses to resume a run that doesn't exist, already completed, or has no saved progress. */
export function checkCanResume(services: Services, runId: string, now = new Date()): void {
  const run = services.repos.runs.require(runId);
  if (run.status === "completed") {
    throw new RunConflictError(`Run ${runId} already completed`);
  }
  // A run still marked "running" may be alive in another process; resuming it would run it twice.
  const idleMs = now.getTime() - services.repos.runs.lastActivity(runId).getTime();
  if (run.status === "running" && idleMs < STALE_RUN_MS) {
    const wait = Math.ceil((STALE_RUN_MS - idleMs) / 60_000);
    throw new RunConflictError(
      `Run ${runId} looks active (last activity ${Math.round(idleMs / 1000)}s ago). If its process crashed, resume again in about ${wait} min.`,
    );
  }
  if (!services.repos.runs.loadProgress(runId)) {
    throw new RunConflictError(`Run ${runId} has no saved progress to resume from`);
  }
  assertNoActiveRun(services, runId, now);
  // A live run publishes to GITHUB_REPO: refuse if that now points at another repository.
  checkDataset(services.db, services.repos.runs.list(), datasetFor(run.mode));
}

/** Ingests one week and runs the full workflow on it. */
export async function startRun(services: Services, options: StartOptions): Promise<RunSummary> {
  const week = await checkCanStart(services, options);

  const setup = modeSetup(options.mode, services.paths);
  const directory = await CustomerDirectory.fromFileIfExists(services.paths.customers);
  let sources: RunRecord["sources"];
  if (options.mode === "history") {
    const items = await loadHistoryWeek(services.paths.historyDir, week);
    services.repos.feedback.insertNew(items);
    sources = [{ name: "history", fetched: items.length, accepted: items.length, rejected: 0, error: null }];
  } else {
    const collected = await collectWeek(setup.connectors, week, directory);
    if (collected.items.length > 0) {
      // Recorded before the first feedback is stored, so stored feedback always has its dataset.
      assertDataset(services.db, services.repos.runs.list(), datasetFor(options.mode));
    }
    services.repos.feedback.insertNew(collected.items);
    sources = collected.sources;
  }

  const items = services.repos.feedback.listByWeek(week).map((item) => ({ id: item.id }));
  if (items.length === 0) {
    throw new NoFeedbackError(
      week,
      sources.some((source) => source.error !== null),
    );
  }
  const runId = `run_${week}_${randomUUID().slice(0, 8)}`;
  const input: WeeklyInput = { runId, week, items };
  // Together, so an interruption leaves either a resumable run or no run at all.
  inTransaction(services.db, () => {
    services.repos.runs.create({
      runId,
      week,
      mode: options.mode,
      createDrafts: options.mode !== "history",
      itemsTotal: items.length,
      sources,
    });
    services.repos.runs.saveProgress(runId, input, null);
  });
  log.info("Run started", { runId, week, mode: options.mode, items: items.length });
  return execute(services, runId, input, { crashAfter: options.crashAfter });
}

/** Continues a crashed, failed or paused run from its last checkpoint. */
export async function resumeRun(services: Services, runId: string, options: { crashAfter?: number } = {}) {
  checkCanResume(services, runId);
  const progress = services.repos.runs.loadProgress(runId);
  if (!progress) {
    throw new RunConflictError(`Run ${runId} has no saved progress to resume from`);
  }
  services.repos.runs.setStatus(runId, "running");
  log.info("Run resumed", { runId, fromCheckpoint: progress.checkpoint !== null });
  return execute(services, runId, progress.input as WeeklyInput, {
    crashAfter: options.crashAfter,
    checkpoint: (progress.checkpoint as AgentWorkflowCheckpoint | null) ?? undefined,
  });
}

/** Records a reviewer's decision on a draft and lets the paused run continue. */
export async function decideDraft(
  services: Services,
  draftId: string,
  decision: { approved: boolean; by: string; note?: string; editedBody?: string },
): Promise<RunSummary> {
  const draft = services.repos.tickets.require(draftId);
  const run = services.repos.runs.require(draft.runId);
  if (draft.status !== "PENDING") {
    throw new RunConflictError(`Draft ${draftId} is already ${draft.status}`);
  }
  if (run.status !== "paused" || !draft.approvalId) {
    throw new RunConflictError(`Run ${run.runId} is ${run.status}, not waiting for this draft`);
  }
  // Checked before the decision is stored: a refused resume must leave the draft pending.
  checkCanResume(services, run.runId);
  services.repos.tickets.decide(draftId, decision);
  return resumeRun(services, run.runId);
}

/** Decisions already recorded for this run, in the shape Omega's approval steps read. */
function recordedApprovals(services: Services, runId: string): JsonObject {
  const approvals: JsonObject = {};
  for (const draft of services.repos.tickets.listByRun(runId)) {
    if (draft.approvalId && draft.status !== "PENDING") {
      approvals[draft.approvalId] = {
        approved: draft.status === "APPROVED" || draft.status === "PUBLISHED",
        reason: draft.decisionNote ?? "",
      };
    }
  }
  return approvals;
}

async function execute(
  services: Services,
  runId: string,
  input: WeeklyInput,
  options: { crashAfter?: number; checkpoint?: AgentWorkflowCheckpoint },
): Promise<RunSummary> {
  const run = services.repos.runs.require(runId);
  const setup = modeSetup(run.mode, services.paths);
  const ctx: PipelineContext = {
    db: services.db,
    repos: services.repos,
    runId,
    week: run.week,
    models: services.models,
    embedder: services.embedder,
    knowledge: setup.knowledge,
    publisher: setup.publisher,
    createDrafts: run.createDrafts,
    crash: options.crashAfter === undefined ? null : { after: options.crashAfter, triaged: 0 },
  };
  const workflow = weeklyWorkflow(MAX_CONCURRENCY);
  const app = createOmega({ tools: pipelineTools(ctx), journal: { store: services.journal, runId } });
  const onEvent = (event: AgentWorkflowStreamEvent) => {
    if (event.kind === "workflow.started") {
      services.repos.runs.setTraceId(runId, event.traceId);
    }
    if (event.kind === "workflow.checkpointed" && event.checkpoint) {
      services.repos.runs.saveProgress(runId, input, event.checkpoint);
    }
  };

  const inputJson = input as unknown as JsonValue;
  let output: AgentWorkflowRunOutput;
  try {
    output = options.checkpoint
      ? await new AgentWorkflowRunner({ runtime: app.runtime, onEvent }).resume(
          workflow.workflow,
          { input: inputJson, metadata: { workflowApprovals: recordedApprovals(services, runId) } },
          { checkpoint: options.checkpoint },
        )
      : await app.runWorkflow(workflow, inputJson, { onEvent });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    services.repos.runs.setStatus(runId, "failed", { error: message });
    throw error;
  }
  return finish(services, runId, workflow.workflow, input, output);
}

function finish(
  services: Services,
  runId: string,
  workflow: ReturnType<typeof weeklyWorkflow>["workflow"],
  input: WeeklyInput,
  output: AgentWorkflowRunOutput,
): RunSummary {
  const { runs, tickets } = services.repos;
  if (output.status === "succeeded") {
    runs.setStatus(runId, "completed");
  } else if (output.status === "waiting") {
    const record = workflowRunRecord({
      workflow,
      input: { input: input as unknown as JsonValue },
      run: output,
    });
    for (const request of workflowApprovalQueue([record])) {
      const draftId = (request.input as { draftId?: unknown } | null)?.draftId;
      if (typeof draftId === "string") {
        tickets.setApprovalId(draftId, request.approvalId);
      }
    }
    runs.setStatus(runId, "paused");
  } else {
    const error = (output.output as { error?: string } | null)?.error ?? output.statusReason ?? output.status;
    runs.setStatus(runId, "failed", { error });
  }
  const run = runs.require(runId);
  log.info("Run finished", { runId, status: run.status });
  return { run, pending: tickets.listByRun(runId).filter((draft) => draft.status === "PENDING") };
}
