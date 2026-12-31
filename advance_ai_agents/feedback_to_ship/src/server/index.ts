/**
 * Starts the local API for the dashboard.
 *
 *   npm run serve            http://127.0.0.1:8787  (API_HOST, API_PORT, DASHBOARD_ORIGIN, API_TOKEN in .env)
 */
import { serve } from "@hono/node-server";
import { ConfigError } from "../config/env";
import { log } from "../lib/logger";
import { openServices } from "../pipeline/setup";
import { createApi } from "./app";
import { loadServerConfig } from "./config";
import { WeeklyScheduler } from "./scheduler";

async function main(): Promise<void> {
  const config = loadServerConfig();
  const services = await openServices();
  const { app, jobs } = createApi(services, config);
  const scheduler = config.weeklyRun ? new WeeklyScheduler(services, jobs, config.weeklyRun) : null;
  scheduler?.start();

  const server = serve({ fetch: app.fetch, hostname: config.host, port: config.port }, (info) => {
    log.info(`Feedback-to-Ship API on http://${config.host}:${info.port}/api`, {
      dashboardOrigins: config.allowedOrigins,
      auth: config.token ? "bearer token" : "none (localhost only)",
      weeklyRun: process.env.WEEKLY_RUN ?? "off",
    });
  });

  // Finish the running job before closing the database, so a Ctrl+C never leaves a half-written step.
  let stopping = false;
  const shutdown = (signal: string) => {
    if (stopping) {
      return;
    }
    stopping = true;
    log.info(`${signal} received; finishing the current job before exiting`);
    scheduler?.stop();
    server.close();
    jobs
      .idle()
      .finally(() => services.close())
      .then(
        () => process.exit(0),
        () => process.exit(1),
      );
  };
  process.on("SIGINT", () => shutdown("SIGINT"));
  process.on("SIGTERM", () => shutdown("SIGTERM"));
}

main().catch((error: unknown) => {
  process.stderr.write(
    `${error instanceof ConfigError ? error.message : error instanceof Error ? (error.stack ?? error.message) : String(error)}\n`,
  );
  process.exitCode = 1;
});
