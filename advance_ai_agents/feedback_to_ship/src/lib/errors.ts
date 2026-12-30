/** A run, draft or other record that doesn't exist. The API maps it to HTTP 404. */
export class NotFoundError extends Error {
  override readonly name = "NotFoundError";
}

/** The action clashes with the current state (a run already active, a draft already decided). HTTP 409. */
export class RunConflictError extends Error {
  override readonly name: string = "RunConflictError";
}

/**
 * A week with nothing to process. `sourceFailed` says whether a failing source may have hidden feedback,
 * which tells a retry (the source may come back) from a week that was simply quiet.
 */
export class NoFeedbackError extends Error {
  override readonly name = "NoFeedbackError";
  constructor(
    readonly week: string,
    readonly sourceFailed: boolean,
  ) {
    super(
      sourceFailed
        ? `No feedback found for ${week}, and at least one source failed (see the run's sources)`
        : `No feedback found for ${week}`,
    );
  }
}

/**
 * Another week's run is working right now. Unlike other conflicts this one passes: the scheduler
 * retries it, while a conflict with the target week itself means that week is already handled.
 */
export class RunBusyError extends RunConflictError {
  override readonly name = "RunBusyError";
}
