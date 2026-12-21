import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { Hono } from "hono";
import { bearerAuth } from "hono/bearer-auth";
import { cors } from "hono/cors";
import { HTTPException } from "hono/http-exception";
import { z } from "zod";
import { loadPrices } from "../config/env";
import { CONTRACT_FILES, CONTRACT_VERSION, type EvalsFile } from "../contract/schemas";
import { WeekIdSchema } from "../domain/week";
import { evaluateRun } from "../evals/run";
import { buildApprovalsFile, buildRadarFile, buildRunsFile } from "../export/build";
import { exportAll } from "../export/write";
import { checkCanResume, checkCanStart, decideDraft, resumeRun, startRun } from "../pipeline/runner";
import { modeSetup, type Services } from "../pipeline/setup";
import type { ServerConfig } from "./config";
import { InvalidRequestError, toApiError } from "./errors";
import { JobRunner } from "./jobs";

const RunRequest = z
  .object({
    week: WeekIdSchema.optional(),
    live: z.boolean().default(false),
    crashAfter: z.number().int().min(0).max(10_000).optional(),
  })
  .strict();

const ResumeRequest = z.object({ runId: z.string().min(1).max(200) }).strict();

const DecisionRequest = z
  .object({
    decision: z.enum(["approve", "reject"]),
    note: z.string().max(2_000).optional(),
    editedBody: z.string().min(1).max(60_000).optional(),
    by: z.string().trim().min(1).max(100).default("dashboard"),
  })
  .strict();

async function jsonBody(request: Request): Promise<unknown> {
  const text = await request.text();
  if (!text.trim()) {
    return {};
  }
  try {
    return JSON.parse(text);
  } catch {
    throw new InvalidRequestError("Body must be valid JSON");
  }
}

/**
 * The local API the dashboard talks to. GET routes serve the same JSON shapes as `samples/` and
 * `out/`; POST routes start runs, resume them and record decisions through the same runner the CLI
 * uses. Every response is validated against the dashboard contract before it is sent.
 */
export function createApi(services: Services, config: ServerConfig, jobs = new JobRunner()) {
  const app = new Hono();
  const refreshOut = () => exportAll(services.repos, services.paths.outDir);

  app.use("/api/*", cors({ origin: config.allowedOrigins, allowMethods: ["GET", "POST"], maxAge: 600 }));
  // CORS only hides responses; it doesn't stop a browser from *sending* a request. Any page could post a
  // plain-text "simple request" to localhost, so actions require JSON (which forces a CORS preflight) and
  // a browser Origin, when present, must be the dashboard's.
  app.use("/api/*", async (c, next) => {
    if (c.req.method === "POST") {
      const origin = c.req.header("origin");
      if (origin && !config.allowedOrigins.includes(origin)) {
        return c.json({ error: `Origin ${origin} may not call this API`, code: "forbidden_origin" }, 403);
      }
      const type = c.req.header("content-type") ?? "";
      if (!type.toLowerCase().startsWith("application/json")) {
        return c.json(
          { error: "Send the request body as application/json", code: "unsupported_media_type" },
          415,
        );
      }
    }
    await next();
  });
  if (config.token) {
    app.use("/api/*", bearerAuth({ token: config.token }));
  }
  app.onError((error, c) => {
    // Hono's own HTTP errors (e.g. 401 from bearer auth) already carry the right response.
    if (error instanceof HTTPException) {
      return error.getResponse();
    }
    const { status, body } = toApiError(error);
    return c.json(body, status);
  });

  app.get("/api/health", (c) => c.json({ ok: true, contractVersion: CONTRACT_VERSION }));
  app.get("/api/jobs/current", (c) => c.json(jobs.status()));

  app.get("/api/runs", (c) =>
    c.json(CONTRACT_FILES["runs.json"].parse(buildRunsFile(services.repos, loadPrices()))),
  );

  app.get("/api/radar", (c) => {
    const week = c.req.query("week");
    const radar = buildRadarFile(services.repos, week ? WeekIdSchema.parse(week) : undefined);
    if (!radar) {
      return c.json({ error: "No processed week yet. Start a run first.", code: "not_found" }, 404);
    }
    return c.json(CONTRACT_FILES["radar.json"].parse(radar));
  });

  app.get("/api/approvals", (c) =>
    c.json(CONTRACT_FILES["approvals.json"].parse(buildApprovalsFile(services.repos))),
  );

  app.get("/api/evals", async (c) => {
    const stored = await readFile(join(services.paths.outDir, "evals.json"), "utf8").catch(() => null);
    const empty: EvalsFile = {
      schemaVersion: CONTRACT_VERSION,
      generatedAt: new Date().toISOString(),
      runId: null,
      week: null,
      checks: [],
      costPer100Items: null,
    };
    return c.json(CONTRACT_FILES["evals.json"].parse(stored ? JSON.parse(stored) : empty));
  });

  app.post("/api/evals", async (c) => {
    const body = z
      .object({ runId: z.string().optional() })
      .strict()
      .parse(await jsonBody(c.req.raw));
    const outcome = await jobs.run("eval", () => evaluateRun(services.repos, services.paths, body.runId));
    return c.json(outcome.file);
  });

  app.post("/api/run", async (c) => {
    const body = RunRequest.parse(await jsonBody(c.req.raw));
    const options = {
      mode: body.live ? ("live" as const) : ("offline" as const),
      week: body.week,
      crashAfter: body.crashAfter,
    };
    // Settings and conflicts are checked now; the run itself takes minutes, so it continues in the background.
    modeSetup(options.mode, services.paths);
    const week = await checkCanStart(services, options);
    jobs.start("run", async () => {
      const summary = await startRun(services, options).finally(refreshOut);
      return { runId: summary.run.runId };
    });
    return c.json({ accepted: true, week, poll: "/api/jobs/current" }, 202);
  });

  app.post("/api/resume", async (c) => {
    const body = ResumeRequest.parse(await jsonBody(c.req.raw));
    checkCanResume(services, body.runId);
    jobs.start("resume", async () => {
      const summary = await resumeRun(services, body.runId).finally(refreshOut);
      return { runId: summary.run.runId };
    });
    return c.json({ accepted: true, runId: body.runId, poll: "/api/jobs/current" }, 202);
  });

  app.post("/api/approvals/:draftId", async (c) => {
    const draftId = z.string().min(1).max(200).parse(c.req.param("draftId"));
    const body = DecisionRequest.parse(await jsonBody(c.req.raw));
    // A decision resumes the paused run (publish or reject); it takes seconds, so it runs in the foreground.
    const summary = await jobs.run("decision", () =>
      decideDraft(services, draftId, {
        approved: body.decision === "approve",
        by: body.by,
        note: body.note,
        editedBody: body.editedBody,
      }).finally(refreshOut),
    );
    const draft = services.repos.tickets.require(draftId);
    return c.json({
      draft: { draftId, status: draft.status, publishedUrl: draft.publishedUrl },
      runStatus: summary.run.status,
    });
  });

  app.notFound((c) =>
    c.json({ error: `No route for ${c.req.method} ${c.req.path}`, code: "not_found" }, 404),
  );
  return { app, jobs };
}
