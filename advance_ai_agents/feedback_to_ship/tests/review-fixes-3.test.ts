import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, describe, it } from "node:test";
import { openDatabase } from "../src/db/connection";
import type { RunRecord } from "../src/db/run-repo";
import { SettingsRepository } from "../src/db/settings-repo";
import type { TicketDraftRecord } from "../src/db/ticket-repo";
import { WeekIdSchema } from "../src/domain/week";
import { createDiscordConnector, type DiscordMessage } from "../src/ingest/discord";
import { parseIssueForm } from "../src/ingest/github";
import { NoFeedbackError } from "../src/lib/errors";
import { assertDataset } from "../src/pipeline/setup";
import { createLocalPublisher } from "../src/publishers/local";
import { draftMarker } from "../src/publishers/types";
import { JobRunner } from "../src/server/jobs";
import { WeeklyScheduler } from "../src/server/scheduler";
import { blockquote } from "../src/tickets/markdown";
import { testServices } from "./helpers/fakes";

describe("input checks", () => {
  it("accepts only weeks that exist in their ISO year", () => {
    assert.ok(WeekIdSchema.safeParse("2026-W53").success);
    assert.ok(!WeekIdSchema.safeParse("2027-W53").success);
    assert.ok(!WeekIdSchema.safeParse("2026-W00").success);
  });

  it("keeps every line of a quote inside the blockquote, bare CR included", () => {
    assert.equal(blockquote("Files gone\r# Forged heading"), "> Files gone\n> # Forged heading");
  });

  it("reads the account email from an issue form written with CRLF", () => {
    const body =
      "### What happened?\r\n\r\nExport fails\r\n\r\n### Account email\r\n\r\nmaya@northwind.example\r\n";
    const { email, description } = parseIssueForm(body);
    assert.equal(email, "maya@northwind.example");
    assert.equal(description, "Export fails");
  });
});

describe("Discord without the Message Content intent", () => {
  it("fails the source instead of reporting a quiet week", async () => {
    const message = (id: string): DiscordMessage => ({
      id,
      type: 0,
      content: "",
      timestamp: "2026-12-15T10:00:00Z",
      author: { id: "9", username: "maya" },
    });
    const fetchImpl = (async (url: string | URL | Request) =>
      String(url).includes("/messages")
        ? Response.json([message("3"), message("2")])
        : Response.json({ id: "42", guild_id: "7" })) as typeof fetch;
    const connector = createDiscordConnector({ token: "t", channelId: "42", fetchImpl });
    await assert.rejects(connector.fetchWeek("2026-W51"), /Message Content intent/);
  });
});

describe("one dataset per database", () => {
  const run = (mode: RunRecord["mode"], source: string): RunRecord =>
    ({ runId: "r", mode, sources: [{ name: source }] }) as unknown as RunRecord;

  it("refuses live feedback in the demo database, and another repository's in a live one", () => {
    const db = openDatabase(":memory:");
    assertDataset(db, [], "demo");
    assert.throws(() => assertDataset(db, [], "github:acme/app"), /FEEDBACK_DB_PATH/);
    assertDataset(db, [], null); // history runs join whichever dataset is there

    const live = openDatabase(":memory:");
    assertDataset(live, [run("live", "GitHub Acme/App")], "github:acme/app"); // older database: inferred
    assert.throws(() => assertDataset(live, [], "github:acme/other"), /live feedback from acme\/app/);
    assert.throws(() => assertDataset(live, [], "demo"), /FEEDBACK_DB_PATH/);
    db.close();
    live.close();
  });
});

describe("weekly schedule when the run can't start", () => {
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
  const slot = { day: 1, hour: 9, minute: 0 };

  it("retries the week later when a source was down", async () => {
    const services = testServices();
    const jobs = new JobRunner();
    let calls = 0;
    const failing = async () => {
      calls++;
      throw new NoFeedbackError("2026-W51", true);
    };
    try {
      const scheduler = new WeeklyScheduler(services, jobs, slot, failing as never);
      await scheduler.tick(new Date("2026-12-14T08:00:00Z")); // anchors before the slot
      assert.equal(await scheduler.tick(new Date("2026-12-21T09:05:00Z")), "started");
      await jobs.idle();
      assert.ok(new SettingsRepository(services.db).get("schedule.weekly.retry"), "kept a retry");
      // Before the retry time nothing happens; afterwards it tries again (still due: not handled).
      assert.equal(await scheduler.tick(new Date("2026-12-21T09:10:00Z")), "not-due");
      assert.equal(await scheduler.tick(new Date(Date.now() + 16 * 60_000)), "started");
      await jobs.idle();
      assert.equal(calls, 2);
    } finally {
      services.close();
    }
  });

  it("treats a quiet week as done", async () => {
    const services = testServices();
    const jobs = new JobRunner();
    const quiet = async () => {
      throw new NoFeedbackError("2026-W51", false);
    };
    try {
      const scheduler = new WeeklyScheduler(services, jobs, slot, quiet as never);
      await scheduler.tick(new Date("2026-12-14T08:00:00Z"));
      assert.equal(await scheduler.tick(new Date("2026-12-21T09:05:00Z")), "started");
      await jobs.idle();
      assert.equal(new SettingsRepository(services.db).get("schedule.weekly.retry"), null);
      assert.equal(await scheduler.tick(new Date("2026-12-21T10:00:00Z")), "not-due");
    } finally {
      services.close();
    }
  });
});

describe("local publisher", () => {
  const draft = {
    draftId: "drf_local",
    title: "Export drops rows",
    labels: ["bug"],
    bodyMarkdown: "Body text",
  } as unknown as TicketDraftRecord;

  it("writes a ticket cut off by a crash again, and never twice", async () => {
    const path = join(mkdtempSync(join(tmpdir(), "fts-local-")), "tickets.md");
    writeFileSync(path, `\n${draftMarker("drf_local")}\n# Export dr`); // the start of an interrupted write
    const publisher = createLocalPublisher(path);
    await publisher.publish(draft);
    await publisher.publish(draft);
    const text = readFileSync(path, "utf8");
    assert.equal(text.split(draftMarker("drf_local")).length - 1, 1);
    assert.match(
      text,
      /# Export drops rows\n\nLabels: `bug`\n\nBody text\n<!-- feedback-to-ship:end:drf_local -->/,
    );
  });
});
