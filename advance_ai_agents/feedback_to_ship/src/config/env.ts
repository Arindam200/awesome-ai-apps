import { z } from "zod";

/**
 * Environment settings, read lazily per feature so a command only fails for the keys it needs
 * (the offline demo needs none of the GitHub or Discord ones). Secrets are never logged.
 */

const nonEmpty = z.string().trim().min(1);

const ModelEnvSchema = z.object({
  NEBIUS_API_KEY: nonEmpty,
  FEEDBACK_MODEL: nonEmpty.default("nebius:Qwen/Qwen3-30B-A3B-Instruct-2507"),
  EMBEDDING_MODEL: nonEmpty.default("Qwen/Qwen3-Embedding-8B"),
});

const GitHubEnvSchema = z.object({
  GITHUB_TOKEN: nonEmpty,
  GITHUB_REPO: z.string().regex(/^[\w.-]+\/[\w.-]+$/, "GITHUB_REPO must look like owner/repo"),
  /** Label your feedback issue form applies; only issues with it are read as feedback. */
  GITHUB_FEEDBACK_LABEL: nonEmpty.default("feedback"),
});

const DiscordEnvSchema = z.object({
  DISCORD_BOT_TOKEN: nonEmpty,
  DISCORD_CHANNEL_ID: z.string().regex(/^\d{17,20}$/, "DISCORD_CHANNEL_ID must be a numeric channel id"),
});

export type ModelEnv = z.infer<typeof ModelEnvSchema>;
export type GitHubEnv = z.infer<typeof GitHubEnvSchema>;
export type DiscordEnv = z.infer<typeof DiscordEnvSchema>;

export class ConfigError extends Error {
  override readonly name = "ConfigError";
}

function load<T>(schema: z.ZodType<T>, feature: string, env: NodeJS.ProcessEnv): T {
  const parsed = schema.safeParse(env);
  if (parsed.success) {
    return parsed.data;
  }
  // Only the variable names and rules go into the message, never the values.
  const problems = parsed.error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`);
  throw new ConfigError(
    `Missing or invalid settings for ${feature} (see .env.example):\n- ${problems.join("\n- ")}`,
  );
}

export const loadModelEnv = (env = process.env): ModelEnv => load(ModelEnvSchema, "the model", env);
export const loadGitHubEnv = (env = process.env): GitHubEnv => load(GitHubEnvSchema, "GitHub", env);
export const loadDiscordEnv = (env = process.env): DiscordEnv => load(DiscordEnvSchema, "Discord", env);

export interface TokenPrices {
  /** USD per 1M input tokens. */
  readonly input: number;
  /** USD per 1M output tokens. */
  readonly output: number;
}

const PriceSchema = z.coerce.number().nonnegative();

/** Model prices for cost estimates; null unless both are set (costs then show as unknown). */
export function loadPrices(env = process.env): TokenPrices | null {
  if (!env.PRICE_INPUT_PER_M || !env.PRICE_OUTPUT_PER_M) {
    return null;
  }
  return {
    input: PriceSchema.parse(env.PRICE_INPUT_PER_M),
    output: PriceSchema.parse(env.PRICE_OUTPUT_PER_M),
  };
}

/** True when both Future AGI keys are set; tracing and platform evals are optional. */
export function hasFutureAgiKeys(env = process.env): boolean {
  return Boolean(env.FI_API_KEY?.trim() && env.FI_SECRET_KEY?.trim());
}
