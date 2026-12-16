// The shapes below mirror the JSON the kit writes: one file per run plus routines.json.

export type Result = "acted" | "quiet" | "failed";

export interface Trigger {
  type: string; // "schedule" | "event" | a GitHub event name such as "workflow_dispatch"
  value: string; // cron expression or event name
  label?: string; // human-readable, only present on routines
}

export interface Routine {
  name: string;
  title: string;
  description: string;
  trigger: Trigger;
  next_run_at: string | null;
  enabled: boolean;
}

export interface RunOutput {
  kind: string; // "issue" | "issue_comment" | "pr_comment" | "pull_request" | ...
  title: string;
  url: string;
}

export interface Tokens {
  input: number; // all input tokens, cached ones included
  cached: number;
  output: number;
}

export interface Run {
  id: string;
  routine: string;
  trigger: Trigger;
  started_at: string;
  duration_s: number;
  result: Result;
  summary: string;
  details: string;
  outputs: RunOutput[];
  tokens: Tokens;
  cost_usd: number;
  actions_run_url: string;
  model?: string;
  error: string | null;
}

export interface Prices {
  input: number;
  cached_input: number;
  output: number;
}

export interface DashboardData {
  repo: string;
  model: string;
  provider: string;
  prices: Prices | null;
  routines: Routine[];
  runs: Run[]; // newest first
  /** Run files that could not be read or parsed. */
  skipped: string[];
}
