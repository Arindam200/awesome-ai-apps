import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { describe, it } from "node:test";
import { EvalLabelsSchema } from "../scripts/demo/labels";
import { CONTRACT_FILES } from "../src/contract/schemas";
import { listHistoryWeeks, loadHistoryWeek } from "../src/ingest/history";
import { renderTicket } from "../src/tickets/render";

const ROOT = join(import.meta.dirname, "..");
const readJson = async (...parts: string[]): Promise<unknown> =>
  JSON.parse(await readFile(join(ROOT, ...parts), "utf8"));

describe("UI samples", () => {
  for (const [name, schema] of Object.entries(CONTRACT_FILES)) {
    it(`samples/${name} matches the contract`, async () => {
      schema.parse(await readJson("samples", name));
    });
  }

  it("cross-references are consistent", async () => {
    const radar = CONTRACT_FILES["radar.json"].parse(await readJson("samples", "radar.json"));
    const approvals = CONTRACT_FILES["approvals.json"].parse(await readJson("samples", "approvals.json"));
    const runs = CONTRACT_FILES["runs.json"].parse(await readJson("samples", "runs.json"));

    const draftIds = new Set(approvals.drafts.map((d) => d.draftId));
    for (const theme of radar.themes) {
      if (theme.draftId) {
        assert.ok(draftIds.has(theme.draftId), `theme ${theme.title} points at a missing draft`);
      }
      assert.equal(theme.history.at(-1)?.week, radar.week);
    }
    const paused = runs.runs.find((run) => run.status === "paused");
    assert.deepEqual(new Set(paused?.waitingOn), draftIds);
  });
});

describe("demo data", () => {
  it("has three weeks of history before the live week", async () => {
    const labels = EvalLabelsSchema.parse(await readJson("data", "eval-labels.json"));
    const weeks = await listHistoryWeeks(join(ROOT, "data", "history"));
    assert.equal(weeks.length, 3);
    for (const week of weeks) {
      assert.ok(week < labels.liveWeek);
      assert.ok((await loadHistoryWeek(join(ROOT, "data", "history"), week)).length > 0);
    }
  });

  it("plants the scenarios the evals depend on", async () => {
    const labels = EvalLabelsSchema.parse(await readJson("data", "eval-labels.json"));
    const theme = (key: string) => labels.themes.find((t) => t.key === key);
    assert.equal(theme("safari-login-timeout")?.isSpike, true);
    assert.equal(theme("csv-export-missing-rows")?.grounding, "ALREADY_TRACKED");
    assert.equal(theme("webhook-setup-question")?.grounding, "ANSWERED_IN_DOCS");
    assert.deepEqual(theme("bulk-move-data-loss")?.ticket, ["p0"]);
    const invoice = theme("invoice-wrong-currency");
    assert.ok(
      invoice && invoice.liveItems > invoice.liveReporters,
      "cross-post must add an item, not a reporter",
    );
    assert.equal(Object.values(labels.items).filter((item) => item.injection).length, 1);
  });
});

describe("ticket rendering", () => {
  it("escapes user text and labels P0 tickets", () => {
    const ticket = renderTicket({
      week: "2026-W51",
      reason: "p0",
      theme: {
        title: "Files deleted <script>",
        category: "bug",
        urgency: "p0",
        reporters: 2,
        items: 2,
        weightedImpact: 20,
        baselineAvg: 0,
        spikeRatio: 2,
        tiers: { free: 0, pro: 0, enterprise: 2, unknown: 0 },
        sources: { github: 0, discord: 0, email: 2 },
      },
      quotes: [
        {
          itemId: "em-1",
          source: "email",
          author: "a@b.example",
          tier: "enterprise",
          text: "ping @team, files are gone",
          url: null,
          createdAt: "2026-12-15T10:00:00.000Z",
        },
      ],
    });
    assert.equal(ticket.title, "[P0] Files deleted &lt;script&gt;");
    assert.ok(ticket.bodyMarkdown.includes("> ping &#64;team, files are gone"));
    assert.ok(!ticket.bodyMarkdown.includes("@team"));
    assert.deepEqual(ticket.labels, ["feedback-to-ship", "bug", "p0"]);
  });
});
