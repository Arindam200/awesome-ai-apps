import {
  approvalStep,
  defineWorkflow,
  inputStep,
  type JsonValue,
  mapStep,
  outputStep,
  type ToolDefinition,
  tool,
  toolStep,
  workflowEdge,
} from "@future-agi/omega-core";
import type { PipelineContext } from "./context";
import { createDrafts } from "./steps/drafts";
import { groundThemes } from "./steps/grounding";
import { publishDraft, rejectDraft } from "./steps/publish";
import { assignThemes } from "./steps/themes";
import { computeTrends } from "./steps/trends";
import { triageItem } from "./steps/triage";

/** Approval id inside each per-draft child run; Omega prefixes it with the map path, e.g. `approvals[0]/ticket`. */
export const TICKET_APPROVAL_ID = "ticket";

/** Workflow input: the run's items by id (texts stay in SQLite, keeping checkpoints small). */
export interface WeeklyInput {
  readonly runId: string;
  readonly week: string;
  readonly items: { readonly id: string }[];
}

/** Omega needs plain JSON back from tools. */
const json = (value: unknown): JsonValue => JSON.parse(JSON.stringify(value)) as JsonValue;

/** How often a working step says it's alive; well under the runner's STALE_RUN_MS (5 minutes). */
const HEARTBEAT_MS = 60_000;

/**
 * The pipeline steps as Omega tools, bound to one run's context. No model ever chooses these tools: the
 * graph calls them.
 *
 * Every step is safe to repeat (stored triage is reused, themes skip assigned items, stats and grounding
 * are overwritten, drafts are created once, publishing finds an existing ticket first), so each is marked
 * idempotent: a run killed in the middle of a step re-runs that step on resume instead of being refused.
 */
export function pipelineTools(ctx: PipelineContext): ToolDefinition[] {
  // A heartbeat for the whole step, however long one model call takes, so another process can tell
  // this run is alive and won't resume it at the same time.
  const beat = async <T>(work: () => T | Promise<T>): Promise<JsonValue> => {
    ctx.repos.runs.heartbeat(ctx.runId);
    const timer = setInterval(() => ctx.repos.runs.heartbeat(ctx.runId), HEARTBEAT_MS);
    timer.unref();
    try {
      return json(await work());
    } finally {
      clearInterval(timer);
    }
  };
  const annotations = { idempotent: true } as const;
  const noInput = { type: "object", properties: {}, additionalProperties: false } as const;
  return [
    tool({
      name: "triage_item",
      description: "Classify one feedback item and verify its quote.",
      inputSchema: { itemId: "string" },
      annotations,
      execute: ({ itemId }: { itemId: string }) => beat(() => triageItem(ctx, itemId)),
    }),
    tool({
      name: "assign_themes",
      description: "Group this week's triaged items into themes.",
      inputSchema: noInput,
      annotations,
      execute: () => beat(() => assignThemes(ctx)),
    }),
    tool({
      name: "compute_trends",
      description: "Compare each theme with earlier weeks.",
      inputSchema: noInput,
      annotations,
      execute: () => beat(() => computeTrends(ctx)),
    }),
    tool({
      name: "ground_themes",
      description: "Check themes against open issues and docs.",
      inputSchema: noInput,
      annotations,
      execute: () => beat(() => groundThemes(ctx)),
    }),
    tool({
      name: "draft_tickets",
      description: "Draft tickets for P0 themes and new spikes.",
      inputSchema: noInput,
      annotations,
      execute: () => beat(() => createDrafts(ctx)),
    }),
    tool({
      name: "publish_ticket",
      description: "Publish an approved ticket draft.",
      inputSchema: { draftId: "string" },
      annotations,
      execute: ({ draftId }: { draftId: string }) => beat(() => publishDraft(ctx, draftId)),
    }),
    tool({
      name: "reject_ticket",
      description: "Record a rejected ticket draft.",
      inputSchema: { draftId: "string" },
      annotations,
      execute: ({ draftId }: { draftId: string }) => beat(() => rejectDraft(ctx, draftId)),
    }),
  ];
}

/** Child run per item: one checkpointed unit, so a crash keeps every finished item. */
export const triageOne = defineWorkflow({
  name: "Triage one item",
  outputNodeId: "result",
  steps: [
    inputStep(),
    toolStep("triage", "triage_item", { arguments: { itemId: "{{input.id}}" } }),
    outputStep("result", { inputFrom: "nodes.triage.content" }),
  ],
});

/** Child run per draft: waits for a person, then publishes or records the rejection. */
export const reviewOne = defineWorkflow({
  name: "Review one ticket",
  outputNodeId: "result",
  steps: [
    inputStep(),
    approvalStep("review", {
      approvalId: TICKET_APPROVAL_ID,
      reason: "Publish this ticket to GitHub?",
      inputFrom: "input",
    }),
    toolStep("publish", "publish_ticket", { arguments: { draftId: "{{input.draftId}}" } }),
    toolStep("reject", "reject_ticket", { arguments: { draftId: "{{input.draftId}}" } }),
    outputStep("result", { input: { draftId: "{{input.draftId}}", approved: "{{nodes.review.approved}}" } }),
  ],
  edges: [
    workflowEdge("input", "review"),
    workflowEdge("review", "publish", {
      kind: "branch",
      condition: { path: "output.approved", equals: true },
    }),
    workflowEdge("review", "reject", { kind: "fallback" }),
    workflowEdge("publish", "result"),
    workflowEdge("reject", "result"),
  ],
});

/** The weekly run: triage in parallel, then themes, trends, grounding, drafts and one approval per draft. */
export function weeklyWorkflow(maxConcurrency: number) {
  return defineWorkflow({
    name: "Feedback to ship weekly run",
    outputNodeId: "result",
    steps: [
      inputStep(),
      mapStep("triage", triageOne, { inputFrom: "input.items", maxConcurrency }),
      toolStep("themes", "assign_themes", { arguments: {} }),
      toolStep("trends", "compute_trends", { arguments: {} }),
      toolStep("grounding", "ground_themes", { arguments: {} }),
      toolStep("drafts", "draft_tickets", { arguments: {} }),
      mapStep("approvals", reviewOne, { inputFrom: "nodes.drafts.content.drafts" }),
      outputStep("result", {
        input: {
          themes: "{{nodes.themes.content}}",
          trends: "{{nodes.trends.content}}",
          grounding: "{{nodes.grounding.content}}",
          approvals: "{{nodes.approvals}}",
        },
      }),
    ],
  });
}
