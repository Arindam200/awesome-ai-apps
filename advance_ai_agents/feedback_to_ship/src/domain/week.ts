import { z } from "zod";

/**
 * ISO-8601 weeks (Monday to Sunday, UTC), written as `2026-W51`.
 * One pipeline run processes exactly one week.
 */
export const WEEK_ID_PATTERN = /^(\d{4})-W(\d{2})$/;
const DAY_MS = 86_400_000;

export const WeekIdSchema = z
  .string()
  .regex(WEEK_ID_PATTERN, "expected an ISO week like 2026-W51")
  .refine((value) => isRealWeek(value), "this week doesn't exist in its ISO year");

/** 2026-W53 exists, 2027-W53 and 2026-W00 don't. */
function isRealWeek(weekId: string): boolean {
  try {
    parseWeekId(weekId);
    return true;
  } catch {
    return false;
  }
}
export type WeekId = z.infer<typeof WeekIdSchema>;

export interface WeekRange {
  /** Monday 00:00 UTC, inclusive. */
  readonly start: Date;
  /** The next Monday 00:00 UTC, exclusive. */
  readonly end: Date;
}

/** Monday 00:00 UTC of ISO week 1 of the given ISO year (the week holding January 4th). */
function week1Monday(isoYear: number): Date {
  const jan4 = new Date(Date.UTC(isoYear, 0, 4));
  const weekday = (jan4.getUTCDay() + 6) % 7;
  return new Date(jan4.getTime() - weekday * DAY_MS);
}

function weeksInYear(isoYear: number): number {
  return Math.round((week1Monday(isoYear + 1).getTime() - week1Monday(isoYear).getTime()) / (7 * DAY_MS));
}

function format(isoYear: number, week: number): WeekId {
  return `${isoYear}-W${String(week).padStart(2, "0")}`;
}

export function parseWeekId(weekId: string): { isoYear: number; week: number } {
  const match = WEEK_ID_PATTERN.exec(weekId);
  if (!match) {
    throw new RangeError(`Invalid week id '${weekId}', expected e.g. 2026-W51`);
  }
  const isoYear = Number(match[1]);
  const week = Number(match[2]);
  if (week < 1 || week > weeksInYear(isoYear)) {
    throw new RangeError(`Week ${week} does not exist in ISO year ${isoYear}`);
  }
  return { isoYear, week };
}

export function weekOf(date: Date): WeekId {
  if (Number.isNaN(date.getTime())) {
    throw new RangeError("Invalid date");
  }
  const day = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()));
  const weekday = (day.getUTCDay() + 6) % 7;
  // The ISO year is the year of this week's Thursday.
  const thursday = new Date(day.getTime() + (3 - weekday) * DAY_MS);
  const isoYear = thursday.getUTCFullYear();
  const week = 1 + Math.floor((day.getTime() - week1Monday(isoYear).getTime()) / (7 * DAY_MS));
  return format(isoYear, week);
}

export function weekRange(weekId: WeekId): WeekRange {
  const { isoYear, week } = parseWeekId(weekId);
  const start = new Date(week1Monday(isoYear).getTime() + (week - 1) * 7 * DAY_MS);
  return { start, end: new Date(start.getTime() + 7 * DAY_MS) };
}

export function isInWeek(date: Date, weekId: WeekId): boolean {
  const { start, end } = weekRange(weekId);
  return date >= start && date < end;
}

/** The week `offset` weeks after (positive) or before (negative) the given one. */
export function shiftWeek(weekId: WeekId, offset: number): WeekId {
  const { start } = weekRange(weekId);
  return weekOf(new Date(start.getTime() + offset * 7 * DAY_MS));
}

/** Compares week ids chronologically; usable with `Array.prototype.sort`. */
export function compareWeeks(a: WeekId, b: WeekId): number {
  return weekRange(a).start.getTime() - weekRange(b).start.getTime();
}
