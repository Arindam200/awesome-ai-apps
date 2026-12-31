import { log } from "../lib/logger";
import type { RunSummary } from "../pipeline/runner";

/** What the pipeline is doing right now, for the dashboard's progress indicator. */
export interface JobStatus {
  readonly busy: boolean;
  readonly current: { readonly kind: string; readonly startedAt: string } | null;
  readonly last: {
    readonly kind: string;
    readonly finishedAt: string;
    readonly ok: boolean;
    readonly runId: string | null;
    readonly error: string | null;
  } | null;
}

export class BusyError extends Error {
  override readonly name = "BusyError";
}

/**
 * The job result for a run: a run that ended "failed" makes the job fail too, so the dashboard shows
 * why. A paused run (waiting for approval) is a success.
 */
export function runOutcome(summary: RunSummary): { runId: string } {
  const { run } = summary;
  if (run.status === "failed") {
    throw new Error(
      `Run ${run.runId} failed: ${run.error ?? "unknown error"}. It can be resumed from the Runs page.`,
    );
  }
  return { runId: run.runId };
}

/**
 * Runs one pipeline job at a time. Runs and resumes take minutes, so they start in the background and
 * the dashboard polls; decisions are short and run in the foreground. Both share the same lock, so two
 * jobs never write to the database at once.
 */
export class JobRunner {
  private current: { kind: string; startedAt: string; done: Promise<void> } | null = null;
  private last: JobStatus["last"] = null;

  status(): JobStatus {
    return {
      busy: this.current !== null,
      current: this.current ? { kind: this.current.kind, startedAt: this.current.startedAt } : null,
      last: this.last,
    };
  }

  /** Starts `work` in the background. Throws BusyError if another job is running. */
  start(kind: string, work: () => Promise<{ runId?: string } | undefined>): void {
    this.claim(kind, async () => {
      await this.record(kind, work);
    });
  }

  /** Runs `work` in the foreground under the same lock and returns its result. */
  async run<T>(kind: string, work: () => Promise<T>): Promise<T> {
    let result: T | undefined;
    let failure: unknown;
    const done = this.claim(kind, async () => {
      try {
        result = await work();
      } catch (error) {
        failure = error;
      }
    });
    await done;
    if (failure !== undefined) {
      throw failure;
    }
    return result as T;
  }

  /** Resolves when no job is running (used by tests and graceful shutdown). */
  async idle(): Promise<void> {
    while (this.current) {
      await this.current.done;
    }
  }

  private claim(kind: string, body: () => Promise<void>): Promise<void> {
    if (this.current) {
      throw new BusyError(
        `The pipeline is busy (${this.current.kind} since ${this.current.startedAt}). Try again shortly.`,
      );
    }
    const startedAt = new Date().toISOString();
    const done = body().finally(() => {
      this.current = null;
    });
    this.current = { kind, startedAt, done };
    return done;
  }

  private async record(kind: string, work: () => Promise<{ runId?: string } | undefined>): Promise<void> {
    try {
      const result = await work();
      this.last = {
        kind,
        finishedAt: new Date().toISOString(),
        ok: true,
        runId: result?.runId ?? null,
        error: null,
      };
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      log.error("Background job failed", { kind, error: message });
      this.last = { kind, finishedAt: new Date().toISOString(), ok: false, runId: null, error: message };
    }
  }
}
