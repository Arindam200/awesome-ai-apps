import type { SourceReport } from "../ingest/collect";
import { NotFoundError, RunConflictError } from "../lib/errors";
import type { Database } from "./connection";

export type RunStatus = "running" | "paused" | "completed" | "failed";
export type RunMode = "offline" | "live" | "history";

export interface RunRecord {
  readonly runId: string;
  readonly week: string;
  readonly mode: RunMode;
  readonly createDrafts: boolean;
  readonly status: RunStatus;
  readonly startedAt: string;
  readonly finishedAt: string | null;
  readonly itemsTotal: number;
  readonly inputTokens: number;
  readonly outputTokens: number;
  readonly sources: SourceReport[];
  readonly traceId: string | null;
  readonly error: string | null;
}

interface RunRow {
  run_id: string;
  week: string;
  mode: RunMode;
  create_drafts: number;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
  items_total: number;
  input_tokens: number;
  output_tokens: number;
  sources_json: string;
  trace_id: string | null;
  error: string | null;
}

function fromRow(row: RunRow): RunRecord {
  return {
    runId: row.run_id,
    week: row.week,
    mode: row.mode,
    createDrafts: row.create_drafts === 1,
    status: row.status,
    startedAt: row.started_at,
    finishedAt: row.finished_at,
    itemsTotal: row.items_total,
    inputTokens: row.input_tokens,
    outputTokens: row.output_tokens,
    sources: JSON.parse(row.sources_json) as SourceReport[],
    traceId: row.trace_id,
    error: row.error,
  };
}

export interface SavedProgress {
  readonly input: unknown;
  readonly checkpoint: unknown;
}

export class RunRepository {
  constructor(private readonly db: Database) {}

  create(run: {
    runId: string;
    week: string;
    mode: RunMode;
    createDrafts: boolean;
    itemsTotal: number;
    sources: readonly SourceReport[];
    now?: Date;
  }): RunRecord {
    guardActiveRun(run.week, () =>
      this.db
        .prepare(
          `INSERT INTO runs (run_id, week, mode, create_drafts, status, started_at, items_total, sources_json)
         VALUES (?, ?, ?, ?, 'running', ?, ?, ?)`,
        )
        .run(
          run.runId,
          run.week,
          run.mode,
          run.createDrafts ? 1 : 0,
          (run.now ?? new Date()).toISOString(),
          run.itemsTotal,
          JSON.stringify(run.sources),
        ),
    );
    return this.require(run.runId);
  }

  get(runId: string): RunRecord | null {
    const row = this.db.prepare("SELECT * FROM runs WHERE run_id = ?").get(runId) as unknown as
      | RunRow
      | undefined;
    return row ? fromRow(row) : null;
  }

  require(runId: string): RunRecord {
    const run = this.get(runId);
    if (!run) {
      throw new NotFoundError(`Unknown run '${runId}'`);
    }
    return run;
  }

  /** Newest first. */
  list(): RunRecord[] {
    const rows = this.db.prepare("SELECT * FROM runs ORDER BY started_at DESC").all() as unknown as RunRow[];
    return rows.map(fromRow);
  }

  latestForWeek(week: string): RunRecord | null {
    const row = this.db
      .prepare("SELECT * FROM runs WHERE week = ? ORDER BY started_at DESC LIMIT 1")
      .get(week) as unknown as RunRow | undefined;
    return row ? fromRow(row) : null;
  }

  setStatus(runId: string, status: RunStatus, details: { error?: string | null; now?: Date } = {}): void {
    const finishedAt =
      status === "completed" || status === "failed" ? (details.now ?? new Date()).toISOString() : null;
    const week = this.require(runId).week;
    guardActiveRun(week, () =>
      this.db
        .prepare("UPDATE runs SET status = ?, finished_at = ?, error = ? WHERE run_id = ?")
        .run(status, finishedAt, details.error ?? null, runId),
    );
  }

  /** Records that the run's process is alive; called as the workflow makes progress. */
  heartbeat(runId: string, now = new Date()): void {
    this.db.prepare("UPDATE runs SET heartbeat_at = ? WHERE run_id = ?").run(now.toISOString(), runId);
  }

  /** The latest sign that a run's process was working on it: heartbeat, checkpoint or start. */
  lastActivity(runId: string): Date {
    const row = this.db
      .prepare(
        `SELECT r.started_at, r.heartbeat_at, p.updated_at
           FROM runs r LEFT JOIN run_progress p ON p.run_id = r.run_id WHERE r.run_id = ?`,
      )
      .get(runId) as
      | { started_at: string; heartbeat_at: string | null; updated_at: string | null }
      | undefined;
    if (!row) {
      throw new NotFoundError(`Unknown run '${runId}'`);
    }
    const times = [row.started_at, row.heartbeat_at, row.updated_at].filter((t): t is string => Boolean(t));
    return new Date(Math.max(...times.map((t) => Date.parse(t))));
  }

  setTraceId(runId: string, traceId: string): void {
    this.db.prepare("UPDATE runs SET trace_id = ? WHERE run_id = ?").run(traceId, runId);
  }

  addTokens(runId: string, input: number, output: number): void {
    this.db
      .prepare(
        "UPDATE runs SET input_tokens = input_tokens + ?, output_tokens = output_tokens + ? WHERE run_id = ?",
      )
      .run(input, output, runId);
  }

  saveProgress(runId: string, input: unknown, checkpoint: unknown, now = new Date()): void {
    this.db
      .prepare(
        `INSERT INTO run_progress (run_id, input_json, checkpoint_json, updated_at) VALUES (?, ?, ?, ?)
         ON CONFLICT (run_id) DO UPDATE SET
           input_json = excluded.input_json,
           checkpoint_json = excluded.checkpoint_json,
           updated_at = excluded.updated_at`,
      )
      .run(
        runId,
        JSON.stringify(input),
        checkpoint === null ? null : JSON.stringify(checkpoint),
        now.toISOString(),
      );
  }

  loadProgress(runId: string): SavedProgress | null {
    const row = this.db
      .prepare("SELECT input_json, checkpoint_json FROM run_progress WHERE run_id = ?")
      .get(runId) as { input_json: string; checkpoint_json: string | null } | undefined;
    if (!row) {
      return null;
    }
    return {
      input: JSON.parse(row.input_json),
      checkpoint: row.checkpoint_json === null ? null : JSON.parse(row.checkpoint_json),
    };
  }
}

/** Turns the database's one-active-run-per-week constraint into a readable conflict. */
function guardActiveRun(week: string, write: () => unknown): void {
  try {
    write();
  } catch (error) {
    if (error instanceof Error && error.message.includes("idx_runs_one_active_per_week")) {
      throw new RunConflictError(`Another run for ${week} is already running or waiting for approval`);
    }
    if (error instanceof Error && /UNIQUE constraint failed: runs\.week/.test(error.message)) {
      throw new RunConflictError(`Another run for ${week} is already running or waiting for approval`);
    }
    throw error;
  }
}
