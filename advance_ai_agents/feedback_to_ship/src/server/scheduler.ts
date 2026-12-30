import { runDueOmegaDurableTaskSchedules } from "@future-agi/omega-core";
import { ConfigError } from "../config/env";
import { SettingsRepository } from "../db/settings-repo";
import { NoFeedbackError, RunBusyError, RunConflictError } from "../lib/errors";
import { log } from "../lib/logger";
import { lastFullWeek, type RunSummary, startRun } from "../pipeline/runner";
import { modeSetup, type Services } from "../pipeline/setup";
import { BusyError, type JobRunner, runOutcome } from "./jobs";

/**
 * Starts the weekly live run on its own, using Omega's durable task schedule. The slot (weekday and
 * UTC time, e.g. "mon 09:00") anchors Omega's `weekly` cadence; the last run time is kept in the
 * database, so restarts neither skip a week nor run one twice. The run then pauses for approval as
 * usual; nothing is published until a person approves.
 */

const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"] as const;
const DAY_MS = 86_400_000;
const LAST_RUN_KEY = "schedule.weekly.lastRunAt";
const SLOT_KEY = "schedule.weekly.slot";
/** A weekly run that couldn't start because a source failed: which slot, how often, and when next. */
const RETRY_KEY = "schedule.weekly.retry";
const MAX_ATTEMPTS = 8;
const FIRST_RETRY_MS = 15 * 60_000;
const MAX_RETRY_MS = 6 * 60 * 60_000;

export interface WeeklySlot {
  /** 0 = Sunday ... 6 = Saturday (UTC). */
  readonly day: number;
  readonly hour: number;
  readonly minute: number;
}

/** "mon 09:00": the stored form of a slot, used to notice when WEEKLY_RUN changes. */
export function formatSlot(slot: WeeklySlot): string {
  return `${DAYS[slot.day]} ${String(slot.hour).padStart(2, "0")}:${String(slot.minute).padStart(2, "0")}`;
}

/** Parses "mon 09:00" (UTC). Returns null for "off" or an empty value. */
export function parseWeeklySlot(value: string | undefined): WeeklySlot | null {
  const text = value?.trim().toLowerCase() ?? "";
  if (text === "" || text === "off") {
    return null;
  }
  const match = /^(sun|mon|tue|wed|thu|fri|sat)\s+([01]\d|2[0-3]):([0-5]\d)$/.exec(text);
  if (!match) {
    throw new ConfigError(`WEEKLY_RUN must look like "mon 09:00" (UTC) or "off", got "${value}"`);
  }
  return {
    day: DAYS.indexOf(match[1] as (typeof DAYS)[number]),
    hour: Number(match[2]),
    minute: Number(match[3]),
  };
}

/** The most recent occurrence of the slot at or before `now`. */
export function previousSlot(slot: WeeklySlot, now: Date): Date {
  const candidate = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), slot.hour, slot.minute),
  );
  const daysBack = (candidate.getUTCDay() - slot.day + 7) % 7;
  let occurrence = new Date(candidate.getTime() - daysBack * DAY_MS);
  if (occurrence > now) {
    occurrence = new Date(occurrence.getTime() - 7 * DAY_MS);
  }
  return occurrence;
}

export type TickResult = "started" | "not-due" | "busy" | "skipped";

export class WeeklyScheduler {
  private readonly settings: SettingsRepository;
  private timer: NodeJS.Timeout | null = null;

  constructor(
    private readonly services: Services,
    private readonly jobs: JobRunner,
    private readonly slot: WeeklySlot,
    private readonly run: typeof startRun = startRun,
  ) {
    this.settings = new SettingsRepository(services.db);
  }

  /** Checks every few minutes; Omega decides whether the weekly run is due. */
  start(intervalMs = 5 * 60_000): void {
    void this.tick();
    this.timer = setInterval(() => void this.tick(), intervalMs);
    this.timer.unref();
  }

  stop(): void {
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  async tick(now = new Date()): Promise<TickResult> {
    // First start, or WEEKLY_RUN changed: anchor to the slot's last occurrence, so the next automatic
    // run is the next slot (not right now, and not on the old day).
    const slotKey = formatSlot(this.slot);
    if (this.settings.get(SLOT_KEY) !== slotKey || !this.settings.get(LAST_RUN_KEY)) {
      this.settings.set(SLOT_KEY, slotKey);
      this.settings.set(LAST_RUN_KEY, previousSlot(this.slot, now).toISOString());
      this.settings.delete(RETRY_KEY);
    }
    const retry = this.pendingRetry();
    if (retry && now < new Date(retry.at)) {
      return "not-due";
    }
    const lastRunAt = this.settings.get(LAST_RUN_KEY) ?? previousSlot(this.slot, now).toISOString();

    let result: TickResult = "not-due";
    await runDueOmegaDurableTaskSchedules({
      schedules: [
        { scheduleId: "weekly-feedback", taskId: "weekly-feedback-run", cadence: "weekly", lastRunAt },
      ],
      now: now.toISOString(),
      queue: {
        queueDueTask: async () => {
          result = this.launch(now);
          return result === "started";
        },
      },
    });
    return result;
  }

  /**
   * Starts the run for the last full week. The slot counts as handled only once the week has a run
   * (resumable if it fails later) or nothing could change the outcome; a source that was down gets
   * bounded retries. The schedule then jumps to the slot's latest occurrence, so after a multi-week
   * outage it runs once and catches up. Missed weeks can still be run by hand with `run --live --week`.
   */
  private launch(now: Date): TickResult {
    const caughtUp = previousSlot(this.slot, now).toISOString();
    // The week comes from the slot, not from the clock, so a retry after midnight on Sunday still
    // processes the week this slot was for.
    const week = lastFullWeek(new Date(caughtUp));
    try {
      modeSetup("live", this.services.paths);
    } catch (error) {
      // Not configured for live mode: skip this week instead of retrying every few minutes.
      log.warn("Weekly run skipped: live mode is not configured", {
        error: error instanceof Error ? error.message : String(error),
      });
      this.markHandled(caughtUp);
      return "skipped";
    }
    try {
      this.jobs.start("scheduled-run", async () => {
        let summary: RunSummary;
        try {
          summary = await this.run(this.services, { mode: "live", week });
        } catch (error) {
          this.afterFailedStart(caughtUp, error, now);
          throw error;
        }
        this.markHandled(caughtUp);
        return runOutcome(summary);
      });
    } catch (error) {
      if (error instanceof BusyError) {
        return "busy"; // Try again on the next tick.
      }
      throw error;
    }
    log.info("Weekly run started", { slot: caughtUp, week });
    return "started";
  }

  private markHandled(slot: string): void {
    this.settings.set(LAST_RUN_KEY, slot);
    this.settings.delete(RETRY_KEY);
  }

  /** The run never started. Retry later if a source was down, otherwise this week is done. */
  private afterFailedStart(slot: string, error: unknown, startedAt: Date): void {
    const message = error instanceof Error ? error.message : String(error);
    // A quiet week, a week that already has a run, or a setting to fix: retrying wouldn't change it.
    // Another week's run being busy (RunBusyError) passes, so that one is retried.
    const final =
      (error instanceof NoFeedbackError && !error.sourceFailed) ||
      (error instanceof RunConflictError && !(error instanceof RunBusyError)) ||
      error instanceof ConfigError;
    const previous = this.pendingRetry();
    const attempts = (previous?.slot === slot ? previous.attempts : 0) + 1;
    if (final || attempts >= MAX_ATTEMPTS) {
      log.warn("Weekly run not started; this week is skipped", { slot, attempts, error: message });
      this.markHandled(slot);
      return;
    }
    // Counted from the tick that launched the attempt, so the schedule runs on its own clock.
    const at = new Date(startedAt.getTime() + Math.min(FIRST_RETRY_MS * 2 ** (attempts - 1), MAX_RETRY_MS));
    this.settings.set(RETRY_KEY, JSON.stringify({ slot, attempts, at: at.toISOString() }));
    log.warn("Weekly run could not start; it will try again", {
      slot,
      attempts,
      retryAt: at,
      error: message,
    });
  }

  private pendingRetry(): { slot: string; attempts: number; at: string } | null {
    const stored = this.settings.get(RETRY_KEY);
    if (!stored) {
      return null;
    }
    try {
      return JSON.parse(stored) as { slot: string; attempts: number; at: string };
    } catch {
      return null;
    }
  }
}
