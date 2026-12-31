import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { after, before, describe, it } from "node:test";
import { CONTRACT_FILES } from "../src/contract/schemas";
import { runCodeChecks } from "../src/evals/checks";
import { loadEvalLabels } from "../src/evals/labels";
import { buildRunView, pickRun } from "../src/evals/view";
import { exportAll } from "../src/export/write";
import { listHistoryWeeks } from "../src/ingest/history";
import { decideDraft, RunConflictError, resumeRun, startRun } from "../src/pipeline/runner";
import { draftMarker } from "../src/publishers/types";
import { testServices } from "./helpers/fakes";

/**
 * The real Omega workflow over the real demo data, end to end, with a fake model and embedder:
 * history baseline, crash, resume, approval pause, approve, reject and export.
 */
describe("weekly pipeline (end to end)", { concurrency: false }, () => {
  const services = testServices();
  const { repos } = services;
  let runId = "";

  const themeWeek = (titleWord: RegExp) => {
    const week = repos.runs.require(runId).week;
    return repos.themes
      .listWeek(week)
      .find((w) => titleWord.test(repos.themes.getTheme(w.themeId)?.title ?? ""));
  };

  before(async () => {
    for (const week of await listHistoryWeeks(services.paths.historyDir)) {
      const summary = await startRun(services, { mode: "history", week });
      assert.equal(summary.run.status, "completed");
    }
  });

  after(() => services.close());

  it("fails cleanly at the simulated crash", async () => {
    const summary = await startRun(services, { mode: "offline", crashAfter: 5 });
    runId = summary.run.runId;
    assert.equal(summary.run.status, "failed");
    assert.match(summary.run.error ?? "", /Simulated crash/);
    const triaged = repos.triage.listByWeek(summary.run.week).length;
    assert.ok(triaged >= 5 && triaged < summary.run.itemsTotal, `triaged ${triaged}`);
  });

  it("refuses to start a second run for the same week while one is unfinished", async () => {
    await assert.rejects(startRun(services, { mode: "offline" }), RunConflictError);
  });

  it("resumes without re-triaging finished items and pauses for approval", async () => {
    const summary = await resumeRun(services, runId);
    assert.equal(summary.run.status, "paused");
    // 53 history items plus 47 live items, each sent to the model exactly once.
    assert.equal(services.model.calls.triage, 100);
    assert.deepEqual(summary.pending.map((d) => d.reason).sort(), ["p0", "spike"]);
    assert.ok(summary.pending.every((d) => d.approvalId?.endsWith("/ticket")));
  });

  it("reaches the planted conclusions", () => {
    const safari = themeWeek(/Safari/);
    assert.equal(safari?.reporters, 18);
    assert.equal(safari?.isSpike, true);
    assert.equal(themeWeek(/CSV/)?.grounding, "ALREADY_TRACKED");
    assert.equal(themeWeek(/Webhook/)?.grounding, "ANSWERED_IN_DOCS");
    assert.equal(themeWeek(/shortcut/)?.isSpike, false);
    const invoice = themeWeek(/Invoice/);
    assert.equal(invoice?.items, 3);
    assert.equal(invoice?.reporters, 2);
  });

  it("publishes an approved draft and keeps waiting for the other", async () => {
    const [spikeDraft] = repos.tickets.listByRun(runId).filter((d) => d.reason === "spike");
    assert.ok(spikeDraft);
    const summary = await decideDraft(services, spikeDraft.draftId, { approved: true, by: "test" });
    assert.equal(summary.run.status, "paused");
    assert.equal(summary.pending.length, 1);
    assert.equal(repos.tickets.require(spikeDraft.draftId).status, "PUBLISHED");
    const published = await readFile(join(services.paths.outDir, "published-tickets.md"), "utf8");
    assert.equal(published.split(draftMarker(spikeDraft.draftId)).length - 1, 1);
  });

  it("records a rejection and completes the run", async () => {
    const [p0Draft] = repos.tickets.listByRun(runId).filter((d) => d.status === "PENDING");
    assert.ok(p0Draft);
    const summary = await decideDraft(services, p0Draft.draftId, {
      approved: false,
      by: "test",
      note: "dup",
    });
    assert.equal(summary.run.status, "completed");
    assert.equal(repos.tickets.require(p0Draft.draftId).status, "REJECTED");
    await assert.rejects(
      decideDraft(services, p0Draft.draftId, { approved: true, by: "test" }),
      RunConflictError,
    );
    await assert.rejects(resumeRun(services, runId), RunConflictError);
  });

  it("passes every code-graded eval against the planted ground truth", async () => {
    const labels = await loadEvalLabels(join(services.paths.dataDir, "eval-labels.json"));
    const view = buildRunView(repos, labels, pickRun(repos));
    const { checks, notApplicable } = runCodeChecks(view);
    assert.deepEqual(notApplicable, []);
    const failed = checks.filter((c) => !c.passed);
    assert.deepEqual(
      failed.map((c) => `${c.id}: ${c.details}`),
      [],
    );
  });

  it("exports dashboard files that match the contract", async () => {
    const written = await exportAll(repos, services.paths.outDir);
    assert.deepEqual(written.sort(), ["approvals.json", "evals.json", "radar.json", "runs.json"]);
    for (const name of written as (keyof typeof CONTRACT_FILES)[]) {
      const parsed = CONTRACT_FILES[name].parse(
        JSON.parse(await readFile(join(services.paths.outDir, name), "utf8")),
      );
      assert.ok(parsed);
    }
    const radar = CONTRACT_FILES["radar.json"].parse(
      JSON.parse(await readFile(join(services.paths.outDir, "radar.json"), "utf8")),
    );
    assert.equal(radar.week, repos.runs.require(runId).week);
    assert.equal(radar.totals.spikes, 1);
    assert.ok(radar.themes.every((theme) => theme.quotes.every((q) => q.text.length > 0)));
  });
});
