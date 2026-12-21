import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { after, before, describe, it } from "node:test";
import { migrate } from "../src/db/connection";
import { MIGRATIONS } from "../src/db/migrations";
import { SettingsRepository } from "../src/db/settings-repo";
import type { TicketDraftRecord } from "../src/db/ticket-repo";
import { listHistoryWeeks } from "../src/ingest/history";
import { startRun } from "../src/pipeline/runner";
import { createGitHubPublisher } from "../src/publishers/github";
import { draftMarker } from "../src/publishers/types";
import { JobRunner } from "../src/server/jobs";
import { WeeklyScheduler } from "../src/server/scheduler";
import { testServices } from "./helpers/fakes";

const draft: TicketDraftRecord = {
  draftId: "drf_1",
  runId: "r",
  themeId: "t",
  week: "2026-W51",
  reason: "spike",
  title: "Login times out on Safari",
  bodyMarkdown: "Body",
  labels: ["feedback-to-ship", "bug"],
  quotes: [],
  status: "APPROVED",
  approvalId: null,
  createdAt: "2026-12-19T00:00:00.000Z",
  decidedAt: null,
  decidedBy: null,
  decisionNote: null,
  publishedUrl: null,
};

describe("GitHub duplicate check", () => {
  it("refuses to publish when it can't check every labelled ticket", async () => {
    let posted = false;
    const fetchImpl = (async (url: string | URL | Request, init?: RequestInit) => {
      if (init?.method === "POST") {
        posted = true;
      }
      // Every labelled page links to another one: the labelled pass never completes.
      return Response.json([], { headers: { link: `<${String(url)}&more=1>; rel="next"` } });
    }) as typeof fetch;
    const publisher = createGitHubPublisher({ token: "t", repo: "acme/app", fetchImpl });
    await assert.rejects(publisher.publish(draft), /not publishing/);
    assert.equal(posted, false);
  });

  it("finds an unlabelled earlier copy among recent issues", async () => {
    let posted = false;
    const fetchImpl = (async (url: string | URL | Request, init?: RequestInit) => {
      if (init?.method === "POST") {
        posted = true;
      }
      const labelled = String(url).includes("labels=");
      return Response.json(
        labelled
          ? []
          : [{ html_url: "https://github.com/acme/app/issues/3", body: `x ${draftMarker("drf_1")}` }],
      );
    }) as typeof fetch;
    const result = await createGitHubPublisher({ token: "t", repo: "acme/app", fetchImpl }).publish(draft);
    assert.equal(result.url, "https://github.com/acme/app/issues/3");
    assert.equal(posted, false);
  });
});

describe("weekly schedule edge cases", () => {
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

  const fakeRun = (counter: { n: number }) => async () => {
    counter.n++;
    return { run: { runId: `run_${counter.n}` }, pending: [] } as never;
  };

  it("catches up once after a long outage instead of re-running every tick", async () => {
    const services = testServices();
    const jobs = new JobRunner();
    const runs = { n: 0 };
    const slot = { day: 1, hour: 9, minute: 0 };
    try {
      await new WeeklyScheduler(services, jobs, slot, fakeRun(runs)).tick(new Date("2026-12-14T10:00:00Z"));
      const scheduler = new WeeklyScheduler(services, jobs, slot, fakeRun(runs));
      // Four weeks later: one catch-up run, then nothing until the next slot.
      assert.equal(await scheduler.tick(new Date("2027-01-11T12:00:00Z")), "started");
      await jobs.idle();
      assert.equal(await scheduler.tick(new Date("2027-01-11T12:05:00Z")), "not-due");
      assert.equal(await scheduler.tick(new Date("2027-01-12T12:00:00Z")), "not-due");
      assert.equal(runs.n, 1);
    } finally {
      services.close();
    }
  });

  it("follows a changed WEEKLY_RUN instead of the old day", async () => {
    const services = testServices();
    const jobs = new JobRunner();
    const runs = { n: 0 };
    try {
      const monday = new WeeklyScheduler(services, jobs, { day: 1, hour: 9, minute: 0 }, fakeRun(runs));
      await monday.tick(new Date("2026-12-21T10:00:00Z"));
      const tuesday = new WeeklyScheduler(services, jobs, { day: 2, hour: 10, minute: 0 }, fakeRun(runs));
      // Switching to Tuesday re-anchors: the next run is next Tuesday, not Monday's old slot.
      assert.equal(await tuesday.tick(new Date("2026-12-28T09:30:00Z")), "not-due");
      assert.equal(await tuesday.tick(new Date("2026-12-29T10:05:00Z")), "started");
      await jobs.idle();
      assert.equal(runs.n, 1);
      assert.equal(new SettingsRepository(services.db).get("schedule.weekly.slot"), "tue 10:00");
    } finally {
      services.close();
    }
  });
});

describe("upgrading an older database", () => {
  it("retires duplicate unfinished runs so the one-run-per-week rule can be added", () => {
    const db = new DatabaseSync(":memory:");
    db.exec(MIGRATIONS[0] as string);
    db.exec("PRAGMA user_version = 1");
    const insert = db.prepare(
      "INSERT INTO runs (run_id, week, mode, create_drafts, status, started_at) VALUES (?, '2026-W51', 'offline', 1, ?, ?)",
    );
    insert.run("old", "paused", "2026-12-15T10:00:00.000Z");
    insert.run("new", "running", "2026-12-16T10:00:00.000Z");

    assert.doesNotThrow(() => migrate(db));
    const statuses = db.prepare("SELECT run_id, status FROM runs ORDER BY run_id").all() as {
      run_id: string;
      status: string;
    }[];
    assert.deepEqual(
      statuses.map((r) => `${r.run_id}:${r.status}`),
      ["new:running", "old:failed"],
    );
    db.close();
  });
});

describe("approved but unpublished drafts", { concurrency: false }, () => {
  const services = testServices();
  before(async () => {
    for (const week of await listHistoryWeeks(services.paths.historyDir)) {
      await startRun(services, { mode: "history", week });
    }
  });
  after(() => services.close());

  it("are published on the next run of the week instead of being dropped", async () => {
    const first = await startRun(services, { mode: "offline" });
    const [approved, rejected] = first.pending;
    assert.ok(approved && rejected);
    // A week whose run ended with a decision recorded but the ticket never published (e.g. a replay).
    services.repos.tickets.decide(approved.draftId, { approved: true, by: "test" });
    services.repos.tickets.decide(rejected.draftId, { approved: false, by: "test" });
    services.repos.runs.setStatus(first.run.runId, "completed");

    const second = await startRun(services, { mode: "offline" });
    assert.equal(second.run.status, "completed");
    assert.equal(services.repos.tickets.require(approved.draftId).status, "PUBLISHED");
    assert.equal(services.repos.tickets.require(rejected.draftId).status, "REJECTED");
  });
});

describe("an earlier approved draft that still can't be published", { concurrency: false }, () => {
  const base = testServices();
  before(async () => {
    for (const week of await listHistoryWeeks(base.paths.historyDir)) {
      await startRun(base, { mode: "history", week });
    }
  });
  after(() => base.close());

  it("doesn't block the week's other drafts", async () => {
    const first = await startRun(base, { mode: "offline" });
    const [approved, stillPending] = first.pending;
    assert.ok(approved && stillPending);
    base.repos.tickets.decide(approved.draftId, { approved: true, by: "test" });
    base.repos.runs.setStatus(first.run.runId, "completed");

    // Point the local publisher at a path that can't be written, so publishing fails.
    const blocked = join(mkdtempSync(join(tmpdir(), "fts-blocked-")), "not-a-dir");
    writeFileSync(blocked, "a file, not a folder");
    const services = { ...base, paths: { ...base.paths, outDir: blocked } };

    const second = await startRun(services, { mode: "offline" });
    assert.equal(second.run.status, "paused");
    assert.deepEqual(
      second.pending.map((d) => d.draftId),
      [stillPending.draftId],
    );
    assert.equal(base.repos.tickets.require(approved.draftId).status, "APPROVED", "kept for the next run");
  });
});
