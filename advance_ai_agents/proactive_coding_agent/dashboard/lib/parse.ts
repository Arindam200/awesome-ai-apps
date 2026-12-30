// Turns raw run records into DashboardData. Shared by the two data sources:
// the local folder (lib/data.ts, on the server) and a GitHub repo (lib/github.ts, in the browser),
// so both read records exactly the same way.

import type { DashboardData, Result, Routine, Run } from "./types";

const RESULTS: Result[] = ["acted", "quiet", "failed"];

export const str = (v: unknown, fallback = ""): string => (typeof v === "string" ? v : fallback);
const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};

/** Fill in anything a run record leaves out, so the UI never has to guard. */
export function toRun(raw: unknown, file: string): Run | null {
  const r = obj(raw);
  const started = str(r.started_at);
  if (!str(r.routine) || Number.isNaN(Date.parse(started))) return null;
  const trigger = obj(r.trigger);
  const tokens = obj(r.tokens);
  const result = RESULTS.includes(r.result as Result) ? (r.result as Result) : "failed";
  return {
    id: str(r.id, file.replace(/\.json$/, "")),
    routine: str(r.routine),
    trigger: { type: str(trigger.type), value: str(trigger.value) },
    started_at: started,
    duration_s: num(r.duration_s),
    result,
    summary: str(r.summary),
    details: str(r.details),
    outputs: (Array.isArray(r.outputs) ? r.outputs : []).map((o) => {
      const out = obj(o);
      return { kind: str(out.kind), title: str(out.title, str(out.url)), url: str(out.url) };
    }),
    tokens: { input: num(tokens.input), cached: num(tokens.cached), output: num(tokens.output) },
    cost_usd: num(r.cost_usd),
    actions_run_url: str(r.actions_run_url),
    model: str(r.model) || undefined,
    error: str(r.error) || null,
  };
}

function toRoutine(raw: unknown): Routine | null {
  const r = obj(raw);
  const name = str(r.name);
  if (!name) return null;
  const trigger = obj(r.trigger);
  return {
    name,
    title: str(r.title, name),
    description: str(r.description),
    trigger: {
      type: str(trigger.type),
      value: str(trigger.value),
      label: str(trigger.label) || undefined,
    },
    next_run_at: str(r.next_run_at) || null,
    enabled: r.enabled !== false,
  };
}

export interface RawRun {
  file: string;
  /** Parsed JSON, or undefined if the file could not be read or parsed. */
  json: unknown;
}

/** Build the dashboard data from routines.json and the run files. */
export function buildDashboardData(routinesJson: unknown, rawRuns: RawRun[]): DashboardData {
  const meta = obj(routinesJson);
  const prices = obj(meta.prices_usd_per_1m_tokens);

  const runs: Run[] = [];
  const skipped: string[] = [];
  for (const { file, json } of rawRuns) {
    const run = json === undefined ? null : toRun(json, file);
    if (run) runs.push(run);
    else skipped.push(file);
  }
  runs.sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at));

  return {
    repo: str(meta.repo),
    model: str(meta.model),
    provider: str(meta.provider),
    prices: meta.prices_usd_per_1m_tokens
      ? { input: num(prices.input), cached_input: num(prices.cached_input), output: num(prices.output) }
      : null,
    routines: (Array.isArray(meta.routines) ? meta.routines : [])
      .map(toRoutine)
      .filter((r): r is Routine => r !== null),
    runs,
    skipped: skipped.sort(),
  };
}
