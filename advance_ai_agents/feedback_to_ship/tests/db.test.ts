import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { inTransaction, openDatabase } from "../src/db/connection";
import { FeedbackRepository } from "../src/db/feedback-repo";
import { MIGRATIONS } from "../src/db/migrations";
import type { FeedbackItem } from "../src/domain/feedback";

const item = (id: string, week = "2026-W51", createdAt = "2026-12-15T10:00:00.000Z"): FeedbackItem => ({
  id,
  source: "github",
  week,
  author: "maya-dev",
  accountId: "acct_1",
  tier: "enterprise",
  createdAt,
  title: "Login",
  text: "Login times out",
  url: "https://example.com/acme-tasks/issues/1",
});

describe("database", () => {
  it("migrates a fresh database to the latest version", () => {
    const db = openDatabase(":memory:");
    const row = db.prepare("PRAGMA user_version").get() as { user_version: number };
    assert.equal(row.user_version, MIGRATIONS.length);
    db.close();
  });

  it("inserts feedback idempotently and reads it back by week", () => {
    const db = openDatabase(":memory:");
    const repo = new FeedbackRepository(db);
    assert.equal(repo.insertNew([item("gh-1"), item("gh-2", "2026-W51", "2026-12-14T10:00:00.000Z")]), 2);
    assert.equal(repo.insertNew([item("gh-1"), item("gh-3", "2026-W50")]), 1);

    assert.deepEqual(
      repo.listByWeek("2026-W51").map((i) => i.id),
      ["gh-2", "gh-1"],
    );
    assert.deepEqual(repo.listWeeks(), ["2026-W50", "2026-W51"]);
    assert.deepEqual(repo.getById("gh-1"), item("gh-1"));
    assert.equal(repo.getById("missing"), null);
    db.close();
  });

  it("rolls back a failed transaction", () => {
    const db = openDatabase(":memory:");
    db.exec("CREATE TABLE scratch (x INTEGER)");
    const count = () => (db.prepare("SELECT COUNT(*) AS n FROM scratch").get() as { n: number }).n;
    assert.throws(
      () =>
        inTransaction(db, () => {
          db.prepare("INSERT INTO scratch (x) VALUES (1)").run();
          assert.equal(count(), 1, "the write happened inside the transaction");
          throw new Error("boom");
        }),
      /boom/,
    );
    assert.equal(count(), 0);
    db.close();
  });
});
