import { runDueOmegaDurableTaskSchedules } from "@future-agi/omega-core";
import { ConfigError } from "../config/env";
import { SettingsRepository } from "../db/settings-repo";
import { log } from "../lib/logger";
import { startRun } from "../pipeline/runner";
import { modeSetup, type Services } from "../pipeline/setup";
import { BusyError, type JobRunner } from "./jobs";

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
   * Starts the run for the last full week. The schedule then jumps to the slot's latest occurrence, so
   * after a multi-week outage it runs once and catches up, instead of starting the same week again on
   * every tick. Missed weeks can still be processed by hand with `run --live --week <week>`.
   */
  private launch(now: Date): TickResult {
    const caughtUp = previousSlot(this.slot, now).toISOString();
    try {
      modeSetup("live", this.services.paths);
    } catch (error) {
      // Not configured for live mode: skip this week instead of retrying every few minutes.
      log.warn("Weekly run skipped: live mode is not configured", {
        error: error instanceof Error ? error.message : String(error),
      });
      this.settings.set(LAST_RUN_KEY, caughtUp);
      return "skipped";
    }
    try {
      this.jobs.start("scheduled-run", async () => {
        const summary = await this.run(this.services, { mode: "live" });
        return { runId: summary.run.runId };
      });
    } catch (error) {
      if (error instanceof BusyError) {
        return "busy"; // Try again on the next tick.
      }
      throw error;
    }
    this.settings.set(LAST_RUN_KEY, caughtUp);
    log.info("Weekly run started", { slot: caughtUp });
    return "started";
  }
}
