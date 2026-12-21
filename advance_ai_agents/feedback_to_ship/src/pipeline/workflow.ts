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

/** The pipeline steps as Omega tools, bound to one run's context. No model ever chooses these tools: the graph calls them. */
export function pipelineTools(ctx: PipelineContext): ToolDefinition[] {
  // Every step records a heartbeat, so another process can tell this run is alive and won't resume it.
  const beat = <T>(work: () => T): T => {
    ctx.repos.runs.heartbeat(ctx.runId);
    return work();
  };
  const noInput = { type: "object", properties: {}, additionalProperties: false } as const;
  return [
    tool({
      name: "triage_item",
      description: "Classify one feedback item and verify its quote.",
      inputSchema: { itemId: "string" },
      execute: async ({ itemId }: { itemId: string }) => json(await beat(() => triageItem(ctx, itemId))),
    }),
    tool({
      name: "assign_themes",
      description: "Group this week's triaged items into themes.",
      inputSchema: noInput,
      execute: async () => json(await beat(() => assignThemes(ctx))),
    }),
    tool({
      name: "compute_trends",
      description: "Compare each theme with earlier weeks.",
      inputSchema: noInput,
      execute: () => json(beat(() => computeTrends(ctx))),
    }),
    tool({
      name: "ground_themes",
      description: "Check themes against open issues and docs.",
      inputSchema: noInput,
      execute: async () => json(await beat(() => groundThemes(ctx))),
    }),
    tool({
      name: "draft_tickets",
      description: "Draft tickets for P0 themes and new spikes.",
      inputSchema: noInput,
      execute: async () => json(await beat(() => createDrafts(ctx))),
    }),
    tool({
      name: "publish_ticket",
      description: "Publish an approved ticket draft.",
      inputSchema: { draftId: "string" },
      execute: async ({ draftId }: { draftId: string }) => json(await beat(() => publishDraft(ctx, draftId))),
    }),
    tool({
      name: "reject_ticket",
      description: "Record a rejected ticket draft.",
      inputSchema: { draftId: "string" },
      execute: ({ draftId }: { draftId: string }) => json(beat(() => rejectDraft(ctx, draftId))),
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
