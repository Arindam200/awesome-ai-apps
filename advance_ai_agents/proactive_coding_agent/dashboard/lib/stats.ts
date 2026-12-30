import type { Prices, Result, Routine, Run, Tokens } from "./types";

export const RESULT_LABEL: Record<Result, string> = {
  acted: "Acted",
  quiet: "Stayed quiet",
  failed: "Failed",
};

export interface Summary {
  total: number;
  acted: number;
  quiet: number;
  failed: number;
  cost: number;
  tokens: Tokens;
}

export function summarize(runs: Run[]): Summary {
  const s: Summary = {
    total: runs.length,
    acted: 0,
    quiet: 0,
    failed: 0,
    cost: 0,
    tokens: { input: 0, cached: 0, output: 0 },
  };
  for (const run of runs) {
    s[run.result] += 1;
    s.cost += run.cost_usd;
    s.tokens.input += run.tokens.input;
    s.tokens.cached += run.tokens.cached;
    s.tokens.output += run.tokens.output;
  }
  return s;
}

export const runsOf = (runs: Run[], routine: string) => runs.filter((r) => r.routine === routine);

/** Routines from routines.json, plus any routine that only shows up in run records. */
export function allRoutines(routines: Routine[], runs: Run[]): Routine[] {
  const known = new Set(routines.map((r) => r.name));
  const extra: Routine[] = [];
  for (const run of runs) {
    if (known.has(run.routine)) continue;
    known.add(run.routine);
    extra.push({
      name: run.routine,
      title: run.routine,
      description: "",
      trigger: { type: run.trigger.type, value: run.trigger.value },
      next_run_at: null,
      enabled: true,
    });
  }
  return [...routines, ...extra];
}

// ---- activity strip: one cell per day ----------------------------------

const DAY_MS = 86_400_000;
const dayOf = (iso: string) => Math.floor(Date.parse(iso) / DAY_MS);

/** Days in each activity strip. */
export const ACTIVITY_DAYS = 90;

export type DayLevel = Result | "none";

export interface Day {
  ts: number; // midnight UTC
  level: DayLevel; // worst result of the day: failed > acted > quiet
  acted: number;
  quiet: number;
  failed: number;
}

/** The `days` days ending on `endIso`'s day, oldest first. */
export function activityDays(runs: Run[], endIso: string, days = ACTIVITY_DAYS): Day[] {
  const end = dayOf(endIso);
  const out: Day[] = Array.from({ length: days }, (_, i) => ({
    ts: (end - days + 1 + i) * DAY_MS,
    level: "none",
    acted: 0,
    quiet: 0,
    failed: 0,
  }));
  for (const run of runs) {
    const day = out[dayOf(run.started_at) - (end - days + 1)];
    if (day) day[run.result] += 1;
  }
  for (const day of out) {
    day.level = day.failed ? "failed" : day.acted ? "acted" : day.quiet ? "quiet" : "none";
  }
  return out;
}

// ---- cost ---------------------------------------------------------------

export interface CostPart {
  key: "fresh" | "cached" | "output";
  label: string;
  tokens: number;
  cost: number;
}

/** Same formula as the kit: cached input is billed at its own, lower price. */
export function costParts(tokens: Tokens, prices: Prices): CostPart[] {
  const fresh = Math.max(tokens.input - tokens.cached, 0);
  const per = (n: number, price: number) => (n * price) / 1_000_000;
  return [
    { key: "fresh", label: "Input", tokens: fresh, cost: per(fresh, prices.input) },
    { key: "cached", label: "Cached input", tokens: tokens.cached, cost: per(tokens.cached, prices.cached_input) },
    { key: "output", label: "Output", tokens: tokens.output, cost: per(tokens.output, prices.output) },
  ];
}

// ---- triggers -----------------------------------------------------------

const TRIGGER_KIND: Record<string, string> = {
  schedule: "Schedule",
  event: "GitHub event",
  push: "GitHub event",
  workflow_run: "GitHub event",
  workflow_dispatch: "Started by hand",
};

export const isSchedule = (type: string) => type === "schedule";

/** "Schedule · Weekdays 09:00 UTC", using the routine's label when the trigger matches. */
export function describeTrigger(run: Run, routine: Routine | undefined): string {
  const kind = TRIGGER_KIND[run.trigger.type] ?? (run.trigger.type || "Unknown");
  const sameTrigger = routine && (!run.trigger.value || routine.trigger.value === run.trigger.value);
  const label = sameTrigger && run.trigger.type !== "workflow_dispatch" ? routine.trigger.label : undefined;
  return label ? `${kind} · ${label}` : kind;
}
