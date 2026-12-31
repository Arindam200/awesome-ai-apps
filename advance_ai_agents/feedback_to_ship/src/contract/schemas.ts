import { z } from "zod";
import { SourceSchema, TierSchema } from "../domain/feedback";
import { GroundingStatusSchema } from "../domain/theme";
import { TicketReasonSchema, TicketStatusSchema } from "../domain/ticket";
import { CategorySchema, UrgencySchema } from "../domain/triage";
import { WeekIdSchema } from "../domain/week";

/**
 * The JSON files the dashboard reads (`out/*.json`, mirrored in `samples/`). This module is the single
 * source of truth for their shape: the exporter validates against it before writing, and the tests
 * validate the committed samples against it. Bump CONTRACT_VERSION on any breaking change.
 */
export const CONTRACT_VERSION = 1;

const Envelope = {
  schemaVersion: z.literal(CONTRACT_VERSION),
  generatedAt: z.iso.datetime({ offset: true }),
};

const count = z.number().int().nonnegative();
const timestamp = z.iso.datetime({ offset: true });

/** A user quote shown in the UI. Only quotes verified word for word against the feedback appear. */
export const QuoteSchema = z.object({
  itemId: z.string(),
  source: SourceSchema,
  author: z.string(),
  tier: TierSchema,
  text: z.string().min(1),
  url: z.url().nullable(),
  createdAt: timestamp,
});

// ---------- out/runs.json ----------

export const RunStatusSchema = z.enum(["running", "paused", "completed", "failed"]);

export const RunSchema = z.object({
  runId: z.string(),
  week: WeekIdSchema,
  status: RunStatusSchema,
  startedAt: timestamp,
  finishedAt: timestamp.nullable(),
  items: z.object({ total: count, done: count, failed: count }),
  tokens: z.object({ input: count, output: count }),
  /** Estimated from token counts; null when prices aren't configured. */
  costUsd: z.number().nonnegative().nullable(),
  sources: z.array(
    z.object({
      name: z.string(),
      fetched: count,
      accepted: count,
      rejected: count,
      error: z.string().nullable(),
    }),
  ),
  /** Ticket drafts this run is waiting on (status "paused"). */
  waitingOn: z.array(z.string()),
  /** Future AGI Observe link; null when tracing is off. */
  traceUrl: z.url().nullable(),
  error: z.string().nullable(),
});

export const RunsFileSchema = z.object({ ...Envelope, runs: z.array(RunSchema) });

// ---------- out/radar.json ----------

export const ThemeWeekPointSchema = z.object({ week: WeekIdSchema, reporters: count });

export const RadarThemeSchema = z.object({
  themeId: z.string(),
  title: z.string(),
  category: CategorySchema,
  urgency: UrgencySchema,
  firstSeenWeek: WeekIdSchema,
  reporters: count,
  items: count,
  weightedImpact: count,
  baselineAvg: z.number().nonnegative(),
  spikeRatio: z.number().nonnegative(),
  isSpike: z.boolean(),
  tiers: z.object({ free: count, pro: count, enterprise: count, unknown: count }),
  sources: z.object({ github: count, discord: count, email: count }),
  /** Reporters per week, oldest first, ending with the current week. */
  history: z.array(ThemeWeekPointSchema),
  grounding: z.object({
    status: GroundingStatusSchema,
    ref: z.object({ kind: z.enum(["issue", "doc"]), title: z.string(), url: z.url() }).nullable(),
  }),
  quotes: z.array(QuoteSchema).max(5),
  /** Set when a ticket draft exists for this theme this week. */
  draftId: z.string().nullable(),
});

export const RadarFileSchema = z.object({
  ...Envelope,
  week: WeekIdSchema,
  /** All processed weeks, oldest first. */
  weeks: z.array(WeekIdSchema),
  totals: z.object({ items: count, reporters: count, themes: count, spikes: count, drafts: count }),
  /** Sorted by weighted impact, highest first. */
  themes: z.array(RadarThemeSchema),
});

// ---------- out/approvals.json ----------

export const DraftSchema = z.object({
  draftId: z.string(),
  runId: z.string(),
  themeId: z.string(),
  week: WeekIdSchema,
  reason: TicketReasonSchema,
  status: TicketStatusSchema,
  title: z.string(),
  bodyMarkdown: z.string(),
  labels: z.array(z.string()),
  quotes: z.array(QuoteSchema),
  createdAt: timestamp,
  decidedAt: timestamp.nullable(),
  decidedBy: z.string().nullable(),
  publishedUrl: z.url().nullable(),
});

export const ApprovalsFileSchema = z.object({ ...Envelope, drafts: z.array(DraftSchema) });

// ---------- out/evals.json ----------

export const EvalCheckSchema = z.object({
  id: z.string(),
  label: z.string(),
  /** 0 to 1. */
  score: z.number().min(0).max(1),
  passed: z.boolean(),
  details: z.string(),
  /** "code" checks run locally; "future-agi" checks use a Future AGI evaluator model. */
  method: z.enum(["code", "future-agi"]),
});

export const EvalsFileSchema = z.object({
  ...Envelope,
  runId: z.string().nullable(),
  week: WeekIdSchema.nullable(),
  checks: z.array(EvalCheckSchema),
  costPer100Items: z.number().nonnegative().nullable(),
});

export type Quote = z.infer<typeof QuoteSchema>;
export type Run = z.infer<typeof RunSchema>;
export type RunsFile = z.infer<typeof RunsFileSchema>;
export type RadarTheme = z.infer<typeof RadarThemeSchema>;
export type RadarFile = z.infer<typeof RadarFileSchema>;
export type Draft = z.infer<typeof DraftSchema>;
export type ApprovalsFile = z.infer<typeof ApprovalsFileSchema>;
export type EvalCheck = z.infer<typeof EvalCheckSchema>;
export type EvalsFile = z.infer<typeof EvalsFileSchema>;

/** File name → schema, used by the exporter, the API and the sample tests. */
export const CONTRACT_FILES = {
  "runs.json": RunsFileSchema,
  "radar.json": RadarFileSchema,
  "approvals.json": ApprovalsFileSchema,
  "evals.json": EvalsFileSchema,
} as const;
