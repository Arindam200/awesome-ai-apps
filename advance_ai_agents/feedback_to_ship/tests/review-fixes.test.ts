import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { after, before, describe, it } from "node:test";
import { CONTRACT_FILES } from "../src/contract/schemas";
import { openDatabase } from "../src/db/connection";
import { SettingsRepository } from "../src/db/settings-repo";
import { pickRun } from "../src/evals/view";
import { listHistoryWeeks } from "../src/ingest/history";
import { RunConflictError } from "../src/lib/errors";
import { createRepositories } from "../src/pipeline/context";
import { checkCanResume, decideDraft, lastFullWeek, STALE_RUN_MS, startRun } from "../src/pipeline/runner";
import { assertEmbeddingModel, defaultPaths, modeSetup } from "../src/pipeline/setup";
import { earlierWeeks } from "../src/pipeline/theme-stats";
import { JobRunner } from "../src/server/jobs";
import { parseWeeklySlot, previousSlot, WeeklyScheduler } from "../src/server/scheduler";
import { linkUrl } from "../src/tickets/markdown";
import { testServices } from "./helpers/fakes";

/** Runs `work` with some environment variables set, restoring them afterwards. */
async function withEnv<T>(vars: Record<string, string | undefined>, work: () => Promise<T> | T): Promise<T> {
  const saved = Object.fromEntries(Object.keys(vars).map((key) => [key, process.env[key]]));
  for (const [key, value] of Object.entries(vars)) {
    if (value === undefined) {
      delete process.env[key];
    } else {
      process.env[key] = value;
    }
  }
  try {
    return await work();
  } finally {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) {
        delete process.env[key];
      } else {
        process.env[key] = value;
      }
    }
  }
}

const runRecord = {
  week: "2026-W51",
  mode: "offline" as const,
  createDrafts: true,
  itemsTotal: 0,
  sources: [],
};

describe("run safety", () => {
  it("allows only one unfinished run per week, enforced by the database", () => {
    const db = openDatabase(":memory:");
    const repos = createRepositories(db);
    repos.runs.create({ ...runRecord, runId: "r1" });
    assert.throws(() => repos.runs.create({ ...runRecord, runId: "r2" }), RunConflictError);
    repos.runs.setStatus("r1", "completed");
    assert.doesNotThrow(() => repos.runs.create({ ...runRecord, runId: "r3" }));
    db.close();
  });

  it("won't resume a run that still shows signs of life, but will once it goes quiet", () => {
    const services = testServices();
    try {
      services.repos.runs.create({ ...runRecord, runId: "r1" });
      services.repos.runs.saveProgress("r1", { items: [] }, null);
      assert.throws(() => checkCanResume(services, "r1"), RunConflictError);
      const later = new Date(Date.now() + STALE_RUN_MS + 1_000);
      assert.doesNotThrow(() => checkCanResume(services, "r1", later));
    } finally {
      services.close();
    }
  });

  it("refuses a database built with a different embedding model", () => {
    const db = openDatabase(":memory:");
    const settings = new SettingsRepository(db);
    assertEmbeddingModel(settings, "model-a");
    assert.doesNotThrow(() => assertEmbeddingModel(settings, "model-a"));
    assert.throws(() => assertEmbeddingModel(settings, "model-b"), /built with embedding model "model-a"/);
    db.close();
  });
});

describe("weeks", () => {
  it("live runs default to the last full Monday-to-Sunday week", () => {
    assert.equal(lastFullWeek(new Date("2026-12-21T08:00:00Z")), "2026-W51");
    assert.equal(lastFullWeek(new Date("2027-01-04T08:00:00Z")), "2026-W53");
  });

  it("only uses fully processed weeks as the spike baseline", () => {
    const db = openDatabase(":memory:");
    const repos = createRepositories(db);
    repos.runs.create({ ...runRecord, runId: "w49", week: "2026-W49" });
    repos.runs.setStatus("w49", "completed");
    repos.runs.create({ ...runRecord, runId: "w50", week: "2026-W50" });
    repos.runs.setStatus("w50", "failed");
    assert.deepEqual(earlierWeeks(repos, "2026-W51", 3), ["2026-W49"]);
    db.close();
  });

  it("evals ignore runs that are still in progress", () => {
    const db = openDatabase(":memory:");
    const repos = createRepositories(db);
    repos.runs.create({ ...runRecord, runId: "running" });
    assert.throws(() => pickRun(repos), /No finished or paused run/);
    db.close();
  });
});

describe("live sources", () => {
  it("reads email only from a configured file, never the bundled demo export", async () => {
    const github = {
      GITHUB_TOKEN: "t",
      GITHUB_REPO: "acme/app",
      DISCORD_BOT_TOKEN: undefined,
      DISCORD_CHANNEL_ID: undefined,
    };
    await withEnv({ ...github, EMAIL_CSV_PATH: undefined }, () => {
      const names = modeSetup("live", defaultPaths()).connectors.map((c) => c.source);
      assert.deepEqual(names, ["github"]);
    });
    await withEnv({ ...github, EMAIL_CSV_PATH: "support.csv" }, () => {
      const names = modeSetup("live", defaultPaths()).connectors.map((c) => c.source);
      assert.deepEqual(names, ["github", "email"]);
    });
  });
});

describe("ticket links", () => {
  it("keeps links intact when the URL has parentheses or spaces", () => {
    assert.equal(linkUrl("https://example.test/report)tail"), "https://example.test/report%29tail");
    assert.equal(linkUrl("https://example.test/a b(c)"), "https://example.test/a%20b%28c%29");
  });
});

describe("weekly schedule", () => {
  it("parses the slot and finds its last occurrence", () => {
    assert.deepEqual(parseWeeklySlot("mon 09:00"), { day: 1, hour: 9, minute: 0 });
    assert.equal(parseWeeklySlot("off"), null);
    assert.throws(() => parseWeeklySlot("monday 9am"), /WEEKLY_RUN/);
    const slot = { day: 1, hour: 9, minute: 0 };
    assert.equal(
      previousSlot(slot, new Date("2026-12-21T10:00:00Z")).toISOString(),
      "2026-12-21T09:00:00.000Z",
    );
    assert.equal(
      previousSlot(slot, new Date("2026-12-21T08:00:00Z")).toISOString(),
      "2026-12-14T09:00:00.000Z",
    );
  });

  it("starts the live run once per week through Omega's schedule", async () => {
    const services = testServices();
    const jobs = new JobRunner();
    let started = 0;
    const fakeRun = async () => {
      started++;
      return { run: { runId: `run_${started}` }, pending: [] } as never;
    };
    const scheduler = new WeeklyScheduler(services, jobs, { day: 1, hour: 9, minute: 0 }, fakeRun);
    try {
      await withEnv(
        {
          GITHUB_TOKEN: "t",
          GITHUB_REPO: "acme/app",
          DISCORD_BOT_TOKEN: undefined,
          DISCORD_CHANNEL_ID: undefined,
        },
        async () => {
          assert.equal(
            await scheduler.tick(new Date("2026-12-21T10:00:00Z")),
            "not-due",
            "anchored, not run at once",
          );
          assert.equal(await scheduler.tick(new Date("2026-12-28T09:05:00Z")), "started");
          await jobs.idle();
          assert.equal(started, 1);
          assert.equal(
            await scheduler.tick(new Date("2026-12-28T09:10:00Z")),
            "not-due",
            "never twice a week",
          );
        },
      );
      const noLiveSources = {
        GITHUB_TOKEN: undefined,
        GITHUB_REPO: undefined,
        DISCORD_BOT_TOKEN: undefined,
        DISCORD_CHANNEL_ID: undefined,
        EMAIL_CSV_PATH: undefined,
      };
      await withEnv(noLiveSources, async () => {
        assert.equal(
          await scheduler.tick(new Date("2027-01-04T09:05:00Z")),
          "skipped",
          "live mode not configured",
        );
      });
    } finally {
      services.close();
    }
  });
});

describe("re-running a finished week", { concurrency: false }, () => {
  const services = testServices();
  before(async () => {
    for (const week of await listHistoryWeeks(services.paths.historyDir)) {
      await startRun(services, { mode: "history", week });
    }
  });
  after(() => services.close());

  it("never waits again on drafts that were already decided", async () => {
    const first = await startRun(services, { mode: "offline" });
    assert.equal(first.run.status, "paused");
    for (const draft of first.pending) {
      await decideDraft(services, draft.draftId, { approved: false, by: "test" });
    }
    assert.equal(services.repos.runs.require(first.run.runId).status, "completed");

    const second = await startRun(services, { mode: "offline" });
    assert.equal(second.run.status, "completed");
    assert.deepEqual(second.pending, []);
  });
});

describe("samples", () => {
  it("radar totals add up across themes", async () => {
    const root = join(import.meta.dirname, "..");
    const radar = CONTRACT_FILES["radar.json"].parse(
      JSON.parse(await readFile(join(root, "samples", "radar.json"), "utf8")),
    );
    assert.equal(
      radar.themes.reduce((sum, theme) => sum + theme.items, 0),
      radar.totals.items,
    );
    assert.equal(radar.themes.length, radar.totals.themes);
  });
});
