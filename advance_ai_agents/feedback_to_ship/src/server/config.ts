import { z } from "zod";
import { ConfigError } from "../config/env";
import { parseWeeklySlot, type WeeklySlot } from "./scheduler";

/**
 * API server settings. It listens on localhost only by default: approving a draft publishes to GitHub,
 * so the API must not be reachable from the network unless you deliberately allow it (and set a token).
 */
const ServerEnvSchema = z.object({
  API_HOST: z.string().trim().min(1).default("127.0.0.1"),
  API_PORT: z.coerce.number().int().min(1).max(65_535).default(8787),
  /** Comma-separated origins allowed to call the API from a browser (the dashboard's dev server). */
  DASHBOARD_ORIGIN: z.string().trim().default("http://localhost:5173,http://127.0.0.1:5173"),
  /** Weekly automatic live run, e.g. "mon 09:00" (UTC); "off" by default. */
  WEEKLY_RUN: z.string().default("off"),
  /** When set, every request needs `Authorization: Bearer <API_TOKEN>`. */
  API_TOKEN: z
    .string()
    .trim()
    .optional()
    .transform((value) => value || null),
});

export interface ServerConfig {
  readonly host: string;
  readonly port: number;
  readonly allowedOrigins: string[];
  readonly token: string | null;
  readonly weeklyRun: WeeklySlot | null;
}

const LOCAL_HOSTS = new Set(["127.0.0.1", "localhost", "::1"]);

export function loadServerConfig(env: NodeJS.ProcessEnv = process.env): ServerConfig {
  const parsed = ServerEnvSchema.safeParse(env);
  if (!parsed.success) {
    const problems = parsed.error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`);
    throw new ConfigError(`Invalid API settings:\n- ${problems.join("\n- ")}`);
  }
  const config = parsed.data;
  if (!LOCAL_HOSTS.has(config.API_HOST) && !config.API_TOKEN) {
    throw new ConfigError(
      `API_HOST=${config.API_HOST} exposes the API beyond this machine; set API_TOKEN as well, or keep the default 127.0.0.1.`,
    );
  }
  return {
    host: config.API_HOST,
    port: config.API_PORT,
    allowedOrigins: config.DASHBOARD_ORIGIN.split(",")
      .map((origin) => origin.trim())
      .filter(Boolean),
    token: config.API_TOKEN,
    weeklyRun: parseWeeklySlot(config.WEEKLY_RUN),
  };
}
