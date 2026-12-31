import type { Category, Draft, RadarTheme, Run, RunStatus, Source, Tier } from "./types";

const DAY_MS = 86_400_000;
const LOCALE = "en-GB";

/** Monday of an ISO week such as "2026-W51" (UTC), or null when the text isn't one. */
function mondayOf(week: string): Date | null {
  const match = /^(\d{4})-W(\d{2})$/.exec(week);
  if (!match) {
    return null;
  }
  // January 4th is always in ISO week 1.
  const jan4 = Date.UTC(Number(match[1]), 0, 4);
  const week1 = jan4 - ((new Date(jan4).getUTCDay() + 6) % 7) * DAY_MS;
  return new Date(week1 + (Number(match[2]) - 1) * 7 * DAY_MS);
}

/** "2026-W51" → "Week 51". */
export function weekName(week: string): string {
  const number = /-W(\d{2})$/.exec(week)?.[1];
  return number ? `Week ${Number(number)}` : week;
}

/** "2026-W51" → "W51", for tight spots such as chart axes. */
export const weekShort = (week: string): string => week.split("-").at(-1) ?? week;

const weekDay = new Intl.DateTimeFormat(LOCALE, { day: "numeric", month: "short", timeZone: "UTC" });

/** "2026-W51" → "14 to 20 Dec", or "30 Nov to 6 Dec" across months. */
export function weekDates(week: string): string {
  const monday = mondayOf(week);
  if (!monday) {
    return week;
  }
  const sunday = new Date(monday.getTime() + 6 * DAY_MS);
  const sameMonth = monday.getUTCMonth() === sunday.getUTCMonth();
  return `${sameMonth ? monday.getUTCDate() : weekDay.format(monday)} to ${weekDay.format(sunday)}`;
}

const shortDay = new Intl.DateTimeFormat(LOCALE, { day: "numeric", month: "short" });
const dayAndTime = new Intl.DateTimeFormat(LOCALE, {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

/** "15 Dec", in the reader's time zone. */
export const day = (timestamp: string): string => shortDay.format(new Date(timestamp));
/** "19 Dec, 14:10", in the reader's time zone. */
export const dateTime = (timestamp: string): string => dayAndTime.format(new Date(timestamp));

export const number = (value: number): string => value.toLocaleString("en-US");

/** "1 report", "47 reports". */
export const count = (value: number, noun: string, plural = `${noun}s`): string =>
  `${number(value)} ${value === 1 ? noun : plural}`;

/** "18 people, 13.5x usual"; the second half only for spikes. */
export const peopleLine = (theme: RadarTheme): string =>
  `${count(theme.reporters, "person", "people")}${theme.isSpike ? `, ${theme.spikeRatio}x usual` : ""}`;

/** Small amounts keep the digits that matter: $0.0024, $1.50. */
export function usd(value: number): string {
  const digits = value > 0 && value < 0.01 ? 4 : 2;
  return `$${value.toFixed(digits)}`;
}

/** 0.979 → "97.9%", 1 → "100%". Never rounds an imperfect score up to 100%. */
export const percent = (score: number): string => `${Math.floor(score * 1000) / 10}%`;

export const SOURCES: readonly Source[] = ["github", "discord", "email"];
export const SOURCE_NAME: Record<Source, string> = { github: "GitHub", discord: "Discord", email: "Email" };

export const TIERS: readonly Tier[] = ["enterprise", "pro", "free", "unknown"];
export const TIER_NAME: Record<Tier, string> = {
  enterprise: "Enterprise",
  pro: "Pro",
  free: "Free",
  unknown: "Unknown plan",
};

export const CATEGORY_NAME: Record<Category, string> = {
  bug: "Bug",
  billing: "Billing",
  ux: "UX",
  feature: "Feature request",
  question: "Question",
  praise: "Praise",
  other: "Other",
};

export const RUN_STATUS: Record<RunStatus, { label: string; icon: "ok" | "waiting" | "failed" | "running" }> =
  {
    completed: { label: "Done", icon: "ok" },
    paused: { label: "Waiting for approval", icon: "waiting" },
    failed: { label: "Failed", icon: "failed" },
    running: { label: "Running", icon: "running" },
  };

/** True once a run has read its whole week, so the week has themes to show. */
export const isProcessed = (run: Run): boolean => run.status === "paused" || run.status === "completed";

/**
 * Whether "no week picked" (null) shows this week on every page. The radar reads null as the latest
 * processed calendar week; the Journey, Runs and Evals read it as the newest run's week. Only when both
 * are this week may a pick be stored as null; otherwise (a backfill of an older week, or a failed newest
 * run, which the radar's default skips) it stays explicit. A newest run still being read counts as
 * default, so the page moves along with it.
 */
export function isDefaultWeek(runs: readonly Run[], week: string): boolean {
  const newest = runs[0];
  if (!newest || newest.week !== week || newest.status === "failed") {
    return false;
  }
  if (!isProcessed(newest)) {
    return true;
  }
  return runs.filter(isProcessed).map((run) => run.week).sort().at(-1) === week;
}

/** What a run is up to, in a few words. */
export function runHeadline(run: Run): string {
  const week = weekName(run.week);
  switch (run.status) {
    case "paused":
      return `${week} is waiting for you`;
    case "running":
      return `${week} is being read`;
    case "failed":
      return `${week} stopped early`;
    case "completed":
      return `${week} is done`;
  }
}

/** One sentence more than the headline. */
export function runSummary(run: Run): string {
  const { total, done } = run.items;
  switch (run.status) {
    case "paused":
      return `All ${count(total, "report")} are read. The run finishes once you decide on ${
        run.waitingOn.length === 1 ? "the ticket" : `the ${run.waitingOn.length} tickets`
      } it drafted.`;
    case "running":
      return `${number(done)} of ${count(total, "report")} so far.`;
    case "failed":
      return `${number(done)} of ${count(total, "report")} were read before it failed.`;
    case "completed":
      return `${count(total, "report")} read and grouped into themes.`;
  }
}

export const DECIDED: Record<
  Exclude<Draft["status"], "PENDING">,
  { label: string; icon: "ok" | "failed" }
> = {
  APPROVED: { label: "Approved", icon: "ok" },
  PUBLISHED: { label: "Published", icon: "ok" },
  REJECTED: { label: "Rejected", icon: "failed" },
};

/**
 * Source names are free text from the pipeline, such as "GitHub owner/repo" or
 * "email CSV C:\exports\support.csv". Splits off the channel and shortens file paths to the file name.
 */
export function describeSource(name: string): {
  source: Source | null;
  label: string;
  detail: string | null;
} {
  const source = SOURCES.find((key) => name.toLowerCase().startsWith(key)) ?? null;
  if (!source) {
    return { source, label: name.charAt(0).toUpperCase() + name.slice(1), detail: null };
  }
  const detail = name
    .slice(source.length)
    .replace(/(^|\s)(?:[A-Za-z]:[\\/]|\\\\|\/)(?:[^\\/]*[\\/])*([^\\/]+)$/, "$1$2")
    .trim();
  return { source, label: SOURCE_NAME[source], detail: detail || null };
}
