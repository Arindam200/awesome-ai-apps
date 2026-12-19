import { agent, createOmega, createProviderFromModel } from "@future-agi/omega-core";
import type { z } from "zod";
import { log } from "../lib/logger";
import { GROUNDING_JUDGE_INSTRUCTIONS, THEME_NAMER_INSTRUCTIONS, TRIAGE_INSTRUCTIONS } from "./prompts";

export type AgentName = "triage" | "theme-namer" | "grounding-judge";

export interface ModelUsage {
  readonly inputTokens: number;
  readonly outputTokens: number;
}

export interface ModelReply<T> {
  readonly value: T;
  readonly usage: ModelUsage;
}

/** Structured model calls. Pipeline steps depend on this interface, so tests can use a fake. */
export interface ModelClient {
  runJson<T>(agentName: AgentName, input: string, schema: z.ZodType<T>): Promise<ModelReply<T>>;
}

const INSTRUCTIONS: Record<AgentName, string> = {
  triage: TRIAGE_INSTRUCTIONS,
  "theme-namer": THEME_NAMER_INSTRUCTIONS,
  "grounding-judge": GROUNDING_JUDGE_INSTRUCTIONS,
};

const MAX_ATTEMPTS = 3;
const BASE_BACKOFF_MS = 1_000;

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * Omega app with one agent per job, all on the same model. `runJson` validates every reply against the
 * Zod schema (with Omega's repair turn); transient failures such as rate limits are retried here.
 */
export function createModelClient(modelSpec: string): ModelClient {
  const provider = createProviderFromModel(modelSpec);
  const agents = (Object.keys(INSTRUCTIONS) as AgentName[]).map((id) =>
    agent({ id, name: id, instructions: INSTRUCTIONS[id], model: provider.id, tools: [], temperature: 0 }),
  );
  const app = createOmega({ providers: [provider], agents });

  return {
    async runJson<T>(agentName: AgentName, input: string, schema: z.ZodType<T>): Promise<ModelReply<T>> {
      for (let attempt = 1; ; attempt++) {
        try {
          const result = await app.runJson(agentName, input, { output: schema });
          const usage = result.run.usage;
          return {
            value: result.value as T,
            usage: { inputTokens: usage?.inputTokens ?? 0, outputTokens: usage?.outputTokens ?? 0 },
          };
        } catch (error) {
          if (attempt >= MAX_ATTEMPTS) {
            throw error;
          }
          const message = error instanceof Error ? error.message : String(error);
          log.warn("Model call failed, retrying", {
            agent: agentName,
            attempt,
            error: message.slice(0, 200),
          });
          await sleep(BASE_BACKOFF_MS * 2 ** (attempt - 1));
        }
      }
    },
  };
}
