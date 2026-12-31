import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, describe, it } from "node:test";
import { openDatabase } from "../src/db/connection";
import type { RunRecord } from "../src/db/run-repo";
import { SettingsRepository } from "../src/db/settings-repo";
import { parseEmailCsv } from "../src/ingest/email-csv";
import { RunBusyError } from "../src/lib/errors";
import { HttpError, requestJson } from "../src/lib/http";
import { checkCanStart, decideDraft, startRun } from "../src/pipeline/runner";
import { assertDataset, checkDataset } from "../src/pipeline/setup";
import { JobRunner } from "../src/server/jobs";
import { WeeklyScheduler } from "../src/server/scheduler";
import { testServices } from "./helpers/fakes";

describe("HTTP client", () => {
  it("never puts a webhook token in an error message", async () => {
    const fetchImpl = (async () => new Response("nope", { status: 404 })) as typeof fetch;
    const url = "https://discord.com/api/webhooks/123456/s3cr3t-token";
    const error = await requestJson(url, { fetchImpl, maxRetries: 0 }).catch((e: unknown) => e);
    assert.ok(error instanceof HttpError);
    assert.ok(!error.message.includes("s3cr3t-token"));
    assert.match(error.message, /webhooks\/123456\/\[redacted\]/);
  });

  it("retries a response whose body breaks off, but not malformed JSON", async () => {
    let calls = 0;
    const broken = () =>
      new Response(
        new ReadableStream({
          start(controller) {
            controller.error(new Error("connection reset"));
          },
        }),
      );
    const fetchImpl = (async () => (++calls === 1 ? broken() : Response.json({ ok: true }))) as typeof fetch;
    const { data } = await requestJson<{ ok: boolean }>("https://api.example/x", {
      fetchImpl,
      sleep: async () => {},
    });
    assert.deepEqual(data, { ok: true });
    assert.equal(calls, 2);

    let jsonCalls = 0;
    const badJson = (async () => {
      jsonCalls++;
      return new Response("{not json", { status: 200 });
    }) as typeof fetch;
    await assert.rejects(
      requestJson("https://api.example/y", { fetchImpl: badJson, sleep: async () => {} }),
      SyntaxError,
    );
    assert.equal(jsonCalls, 1);
  });
});

describe("email CSV line numbers", () => {
  it("are physical lines with CRLF and LF alike", () => {
    const rows = [
      "message_id,received_at,from_email,from_name,subject,body",
      '<a@x>,not-a-date,maya@northwind.example,Maya,Login,"one\r\ntwo"',
      "<b@x>,2026-12-15T10:00:00Z,not-an-email,Maya,Login,Body",
    ];
    for (const newline of ["\n", "\r\n"]) {
      const { rejected } = parseEmailCsv(rows.join(newline));
      assert.deepEqual(
        rejected.map((r) => r.line),
        [2, 4],
        JSON.stringify(newline),
      );
    }
  });
});

describe("run guards", () => {
  it("leaves an empty database unbound when a start is only checked", async () => {
    const services = testServices();
    try {
      await checkCanStart(services, { mode: "offline" });
      assert.equal(new SettingsRepository(services.db).get("dataset"), null);
    } finally {
      services.close();
    }
  });

  it("refuses a decision without storing it when the run can't resume", async () => {
    const services = testServices();
    try {
      const { pending } = await startRun(services, { mode: "offline" });
      const draft = pending[0];
      assert.ok(draft);
      // Another week's run is working (fresh heartbeat), so resuming this one now is refused.
      services.repos.runs.create({
        runId: "run_other",
        week: "2026-W40",
        mode: "offline",
        createDrafts: true,
        itemsTotal: 1,
        sources: [],
      });
      await assert.rejects(
        decideDraft(services, draft.draftId, { approved: true, by: "test" }),
        RunBusyError,
      );
      assert.equal(services.repos.tickets.require(draft.draftId).status, "PENDING");
    } finally {
      services.close();
    }
  });
});

describe("weekly schedule retries", () => {
  const liveEnv = { GITHUB_TOKEN: "t", GITHUB_REPO: "acme/app" };
  const saved: Record<string, string | undefined> = {};
  before(() => {
    for (const [key, value] of Object.entries(liveEnv)) {
      saved[key] = process.env[key];
      process.env[key] = value;
    }
  });
  after(() => {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) {
        delete process.env[key];
      } else {
        process.env[key] = value;
      }
    }
  });

  it("keeps the slot's week and retries while another week's run is busy", async () => {
    const services = testServices();
    const jobs = new JobRunner();
    const weeks: (string | undefined)[] = [];
    const busy = async (_services: unknown, options: { week?: string }) => {
      weeks.push(options.week);
      throw new RunBusyError("Run run_x for 2026-W40 is still running.");
    };
    // Sunday 23:55 UTC: the run is for the week that ended a week earlier, even if retried on Monday.
    const slot = { day: 0, hour: 23, minute: 55 };
    try {
      const scheduler = new WeeklyScheduler(services, jobs, slot, busy as never);
      await scheduler.tick(new Date("2026-12-13T12:00:00Z")); // anchor
      assert.equal(await scheduler.tick(new Date("2026-12-20T23:56:00Z")), "started");
      await jobs.idle();
      assert.ok(new SettingsRepository(services.db).get("schedule.weekly.retry"), "busy is retried");
      // Retried after midnight: still the same slot, so still the same week.
      assert.equal(await scheduler.tick(new Date("2026-12-21T00:12:00Z")), "started");
      await jobs.idle();
      assert.deepEqual(weeks, ["2026-W50", "2026-W50"]);
    } finally {
      services.close();
    }
  });
});

describe("dataset claims", () => {
  const run = (mode: "offline" | "live", source: string) =>
    ({ runId: `r-${mode}`, mode, sources: [{ name: source }] }) as unknown as RunRecord;

  it("refuses an older database that already mixes demo and live data", () => {
    const db = openDatabase(":memory:");
    const runs = [
      run("live", "GitHub Acme/App"),
      run("offline", "GitHub sample data/live-week/github-issues.json"),
    ];
    assert.throws(() => checkDataset(db, runs, "github:acme/app"), /already mixes/);
    assert.throws(() => assertDataset(db, runs, "demo"), /already mixes/);
    db.close();
  });

  it("lets only the first of two processes claim an empty database", () => {
    const file = join(mkdtempSync(join(tmpdir(), "fts-claim-")), "engine.db");
    const first = openDatabase(file);
    const second = openDatabase(file);
    try {
      // Both connections see an unbound database; the claims are atomic, so the second one loses.
      checkDataset(first, [], "demo");
      checkDataset(second, [], "github:acme/app");
      assertDataset(first, [], "demo");
      assert.throws(() => assertDataset(second, [], "github:acme/app"), /holds the demo data/);
      assert.equal(new SettingsRepository(second).get("dataset"), "demo");
    } finally {
      first.close();
      second.close();
    }
  });
});
