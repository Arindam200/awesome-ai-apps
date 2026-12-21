import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";
import { CONTRACT_FILES } from "../src/contract/schemas";
import { listHistoryWeeks } from "../src/ingest/history";
import { startRun } from "../src/pipeline/runner";
import { createApi } from "../src/server/app";
import { loadServerConfig } from "../src/server/config";
import { testServices } from "./helpers/fakes";

const ORIGIN = "http://localhost:5173";

describe("local API", { concurrency: false }, () => {
  const services = testServices();
  const { app, jobs } = createApi(services, loadServerConfig({}));

  const get = (path: string) => app.request(path, { headers: { origin: ORIGIN } });
  const post = (path: string, body: unknown) =>
    app.request(path, {
      method: "POST",
      body: JSON.stringify(body),
      headers: { "content-type": "application/json", origin: ORIGIN },
    });

  before(async () => {
    for (const week of await listHistoryWeeks(services.paths.historyDir)) {
      await startRun(services, { mode: "history", week });
    }
  });
  after(() => services.close());

  it("reports health and allows the dashboard origin", async () => {
    const response = await get("/api/health");
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("access-control-allow-origin"), ORIGIN);
  });

  it("does not grant CORS to other origins", async () => {
    const response = await app.request("/api/health", { headers: { origin: "https://evil.example" } });
    assert.equal(response.headers.get("access-control-allow-origin"), null);
  });

  it("serves contract-valid runs and approvals", async () => {
    CONTRACT_FILES["runs.json"].parse(await (await get("/api/runs")).json());
    CONTRACT_FILES["approvals.json"].parse(await (await get("/api/approvals")).json());
  });

  it("rejects bad input with 400 and a reason", async () => {
    const unknownField = await post("/api/run", { live: false, surprise: true });
    assert.equal(unknownField.status, 400);
    const badWeek = await post("/api/run", { week: "next week" });
    assert.equal(badWeek.status, 400);
    const notJson = await app.request("/api/run", {
      method: "POST",
      body: "{oops",
      headers: { "content-type": "application/json" },
    });
    assert.equal(((await notJson.json()) as { code: string }).code, "invalid_request");
  });

  it("refuses cross-site actions: plain-text bodies and foreign origins", async () => {
    const plain = await app.request("/api/run", {
      method: "POST",
      body: '{"live":true}',
      headers: { "content-type": "text/plain", origin: ORIGIN },
    });
    assert.equal(plain.status, 415);
    const foreign = await app.request("/api/run", {
      method: "POST",
      body: '{"live":true}',
      headers: { "content-type": "application/json", origin: "https://evil.example" },
    });
    assert.equal(foreign.status, 403);
    const status = (await (await get("/api/jobs/current")).json()) as { busy: boolean };
    assert.equal(status.busy, false, "nothing was started");
  });

  it("explains a live run that isn't configured instead of failing later", async () => {
    const saved = { token: process.env.GITHUB_TOKEN, repo: process.env.GITHUB_REPO };
    delete process.env.GITHUB_TOKEN;
    delete process.env.GITHUB_REPO;
    try {
      const response = await post("/api/run", { live: true });
      assert.equal(response.status, 400);
      assert.equal(((await response.json()) as { code: string }).code, "not_configured");
    } finally {
      Object.assign(
        process.env,
        Object.fromEntries(
          Object.entries({ GITHUB_TOKEN: saved.token, GITHUB_REPO: saved.repo }).filter(([, v]) => v),
        ),
      );
    }
  });

  it("starts a run in the background and refuses a second job while busy", async () => {
    const started = await post("/api/run", {});
    assert.equal(started.status, 202);
    const busy = await post("/api/run", {});
    assert.equal(busy.status, 409);
    assert.equal(((await (await get("/api/jobs/current")).json()) as { busy: boolean }).busy, true);
    await jobs.idle();
    const status = (await (await get("/api/jobs/current")).json()) as {
      busy: boolean;
      last: { ok: boolean };
    };
    assert.equal(status.busy, false);
    assert.equal(status.last.ok, true);
  });

  it("serves the radar for the processed week", async () => {
    const radar = CONTRACT_FILES["radar.json"].parse(await (await get("/api/radar")).json());
    assert.equal(radar.totals.spikes, 1);
    assert.equal((await get("/api/radar?week=bad")).status, 400);
  });

  it("refuses to start the same week again while its run waits for approval", async () => {
    const response = await post("/api/run", {});
    assert.equal(response.status, 409);
    assert.equal(((await response.json()) as { code: string }).code, "conflict");
  });

  it("approves and rejects drafts, then completes the run", async () => {
    const approvals = CONTRACT_FILES["approvals.json"].parse(await (await get("/api/approvals")).json());
    const [first, second] = approvals.drafts;
    assert.ok(first && second);

    const approved = await post(`/api/approvals/${first.draftId}`, { decision: "approve", by: "test" });
    assert.equal(approved.status, 200);
    const approvedBody = (await approved.json()) as { draft: { status: string }; runStatus: string };
    assert.equal(approvedBody.draft.status, "PUBLISHED");
    assert.equal(approvedBody.runStatus, "paused");

    const rejected = await post(`/api/approvals/${second.draftId}`, { decision: "reject", note: "dup" });
    assert.equal(((await rejected.json()) as { runStatus: string }).runStatus, "completed");

    const again = await post(`/api/approvals/${first.draftId}`, { decision: "approve" });
    assert.equal(again.status, 409);
    assert.equal((await post("/api/approvals/drf_missing", { decision: "approve" })).status, 404);
  });

  it("runs the evals and serves the result", async () => {
    const ran = CONTRACT_FILES["evals.json"].parse(await (await post("/api/evals", {})).json());
    assert.ok(ran.checks.length > 0);
    assert.ok(ran.checks.every((check) => check.passed));
    const served = CONTRACT_FILES["evals.json"].parse(await (await get("/api/evals")).json());
    assert.equal(served.runId, ran.runId);
  });

  it("answers unknown routes with JSON", async () => {
    const response = await get("/api/nope");
    assert.equal(response.status, 404);
    assert.equal(((await response.json()) as { code: string }).code, "not_found");
  });
});

describe("API security settings", () => {
  it("requires a bearer token when one is configured", async () => {
    const services = testServices();
    try {
      const { app } = createApi(services, loadServerConfig({ API_TOKEN: "s3cret" }));
      assert.equal((await app.request("/api/health")).status, 401);
      const ok = await app.request("/api/health", { headers: { authorization: "Bearer s3cret" } });
      assert.equal(ok.status, 200);
    } finally {
      services.close();
    }
  });

  it("refuses to listen beyond localhost without a token", () => {
    assert.throws(() => loadServerConfig({ API_HOST: "0.0.0.0" }), /API_TOKEN/);
    assert.equal(loadServerConfig({ API_HOST: "0.0.0.0", API_TOKEN: "t" }).host, "0.0.0.0");
  });
});
