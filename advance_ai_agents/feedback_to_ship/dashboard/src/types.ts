/**
 * The data this dashboard reads, as described in ../../docs/DATA_CONTRACT.md. The source of truth is
 * ../../src/contract/schemas.ts; when that changes, change this file with it. Ids are opaque strings.
 */

export type Source = "github" | "discord" | "email";
export type Tier = "free" | "pro" | "enterprise" | "unknown";
export type Category = "bug" | "feature" | "ux" | "billing" | "question" | "praise" | "other";
export type Urgency = "p0" | "p1" | "p2";

interface Envelope {
  schemaVersion: number;
  generatedAt: string;
}

/** A word-for-word user quote. Untrusted text: always render it as plain text. */
export interface Quote {
  itemId: string;
  source: Source;
  author: string;
  tier: Tier;
  text: string;
  url: string | null;
  createdAt: string;
}

export type RunStatus = "running" | "paused" | "completed" | "failed";

export interface SourceReport {
  name: string;
  fetched: number;
  accepted: number;
  rejected: number;
  error: string | null;
}

export interface Run {
  runId: string;
  week: string;
  status: RunStatus;
  startedAt: string;
  finishedAt: string | null;
  items: { total: number; done: number; failed: number };
  tokens: { input: number; output: number };
  costUsd: number | null;
  sources: SourceReport[];
  /** Drafts a paused run is waiting on. */
  waitingOn: string[];
  traceUrl: string | null;
  error: string | null;
}

export interface RunsFile extends Envelope {
  /** Newest first. */
  runs: Run[];
}

export type GroundingStatus = "NEW" | "ALREADY_TRACKED" | "ANSWERED_IN_DOCS";

export interface RadarTheme {
  themeId: string;
  title: string;
  category: Category;
  urgency: Urgency;
  firstSeenWeek: string;
  /** Unique people this week: the main number. */
  reporters: number;
  /** Raw reports; one person can send several. */
  items: number;
  /** Reporters weighted by plan. */
  weightedImpact: number;
  baselineAvg: number;
  spikeRatio: number;
  isSpike: boolean;
  tiers: Record<Tier, number>;
  sources: Record<Source, number>;
  /** Reporters per week, oldest first, ending with the current week. */
  history: { week: string; reporters: number }[];
  grounding: { status: GroundingStatus; ref: { kind: "issue" | "doc"; title: string; url: string } | null };
  quotes: Quote[];
  draftId: string | null;
}

export interface RadarFile extends Envelope {
  week: string;
  weeks: string[];
  totals: { items: number; reporters: number; themes: number; spikes: number; drafts: number };
  /** Sorted by weighted impact, highest first. */
  themes: RadarTheme[];
}

export type DraftStatus = "PENDING" | "APPROVED" | "REJECTED" | "PUBLISHED";

export interface Draft {
  draftId: string;
  runId: string;
  themeId: string;
  week: string;
  reason: "p0" | "spike";
  status: DraftStatus;
  title: string;
  bodyMarkdown: string;
  labels: string[];
  quotes: Quote[];
  createdAt: string;
  decidedAt: string | null;
  decidedBy: string | null;
  publishedUrl: string | null;
}

export interface ApprovalsFile extends Envelope {
  drafts: Draft[];
}

export interface EvalCheck {
  id: string;
  label: string;
  /** 0 to 1. */
  score: number;
  passed: boolean;
  details: string;
  method: "code" | "future-agi";
}

export interface EvalsFile extends Envelope {
  runId: string | null;
  week: string | null;
  checks: EvalCheck[];
  costPer100Items: number | null;
}

export interface JobStatus {
  busy: boolean;
  current: { kind: string; startedAt: string } | null;
  last: { kind: string; finishedAt: string; ok: boolean; runId: string | null; error: string | null } | null;
}

export type Decision = { decision: "approve"; editedBody?: string } | { decision: "reject"; note?: string };
