import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { reporterKey } from "../src/domain/feedback";
import { detectSpike, weightedImpact } from "../src/domain/theme";
import { canTransition } from "../src/domain/ticket";
import { highestUrgency } from "../src/domain/triage";
import { compareWeeks, isInWeek, parseWeekId, shiftWeek, weekOf, weekRange } from "../src/domain/week";

describe("ISO weeks", () => {
  it("maps dates to ISO weeks, including year boundaries", () => {
    assert.equal(weekOf(new Date("2026-12-19T12:00:00Z")), "2026-W51");
    assert.equal(weekOf(new Date("2026-12-14T00:00:00Z")), "2026-W51");
    assert.equal(weekOf(new Date("2026-12-13T23:59:59Z")), "2026-W50");
    // 2026 has 53 ISO weeks; Jan 1 2027 (a Friday) still belongs to 2026-W53.
    assert.equal(weekOf(new Date("2027-01-01T10:00:00Z")), "2026-W53");
    assert.equal(weekOf(new Date("2027-01-04T00:00:00Z")), "2027-W01");
    // Dec 29 2025 (a Monday) is in 2026-W01.
    assert.equal(weekOf(new Date("2025-12-29T00:00:00Z")), "2026-W01");
  });

  it("returns a Monday-to-Monday range", () => {
    const { start, end } = weekRange("2026-W51");
    assert.equal(start.toISOString(), "2026-12-14T00:00:00.000Z");
    assert.equal(end.toISOString(), "2026-12-21T00:00:00.000Z");
    assert.ok(isInWeek(new Date("2026-12-20T23:59:59Z"), "2026-W51"));
    assert.ok(!isInWeek(new Date("2026-12-21T00:00:00Z"), "2026-W51"));
  });

  it("shifts and sorts across years", () => {
    assert.equal(shiftWeek("2026-W53", 1), "2027-W01");
    assert.equal(shiftWeek("2027-W01", -1), "2026-W53");
    assert.deepEqual(["2027-W01", "2026-W51", "2026-W53"].sort(compareWeeks), [
      "2026-W51",
      "2026-W53",
      "2027-W01",
    ]);
  });

  it("rejects malformed and impossible weeks", () => {
    assert.throws(() => parseWeekId("2026-51"), RangeError);
    assert.throws(() => parseWeekId("2026-W00"), RangeError);
    assert.throws(() => parseWeekId("2027-W53"), RangeError);
  });
});

describe("spike detection", () => {
  it("flags the planted Safari spike", () => {
    const result = detectSpike({ reporters: 18, previous: [1, 2, 1] });
    assert.equal(result.isSpike, true);
    assert.equal(result.baselineAvg, 1.33);
    assert.equal(result.ratio, 13.5);
  });

  it("ignores a high ratio below the minimum reporter count", () => {
    assert.equal(detectSpike({ reporters: 4, previous: [0, 1, 0] }).isSpike, false);
  });

  it("ignores slow growth", () => {
    assert.equal(detectSpike({ reporters: 4, previous: [3, 2, 1] }).isSpike, false);
  });

  it("treats a brand-new theme with enough reporters as a spike", () => {
    const result = detectSpike({ reporters: 6, previous: [] });
    assert.deepEqual(result, { baselineAvg: 0, ratio: 6, isSpike: true });
  });

  it("only uses the most recent baseline weeks", () => {
    assert.equal(detectSpike({ reporters: 10, previous: [1, 1, 1, 50] }).isSpike, true);
  });
});

describe("small domain rules", () => {
  it("weights reporters by plan", () => {
    assert.equal(weightedImpact(["enterprise", "pro", "free", "unknown"]), 15);
  });

  it("counts a known customer once across channels", () => {
    const onDiscord = reporterKey({ accountId: "acct_1", source: "discord", author: "maya" });
    const byEmail = reporterKey({ accountId: "acct_1", source: "email", author: "maya@x.example" });
    assert.equal(onDiscord, byEmail);
    assert.notEqual(
      reporterKey({ accountId: null, source: "discord", author: "Sam" }),
      reporterKey({ accountId: null, source: "email", author: "sam" }),
    );
  });

  it("picks the most urgent level", () => {
    assert.equal(highestUrgency(["p2", "p0", "p1"]), "p0");
    assert.equal(highestUrgency([]), "p2");
  });

  it("only allows valid ticket transitions", () => {
    assert.ok(canTransition("PENDING", "APPROVED"));
    assert.ok(canTransition("APPROVED", "PUBLISHED"));
    assert.ok(!canTransition("REJECTED", "PUBLISHED"));
    assert.ok(!canTransition("PUBLISHED", "PENDING"));
  });
});
