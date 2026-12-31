import { type FeedbackItem, FeedbackItemSchema } from "../domain/feedback";
import { compareWeeks, type WeekId } from "../domain/week";
import { log } from "../lib/logger";
import { type Database, inTransaction } from "./connection";

interface FeedbackRow {
  id: string;
  source: string;
  week: string;
  author: string;
  account_id: string | null;
  tier: string;
  created_at: string;
  title: string | null;
  text: string;
  url: string | null;
}

function fromRow(row: FeedbackRow): FeedbackItem {
  return FeedbackItemSchema.parse({
    id: row.id,
    source: row.source,
    week: row.week,
    author: row.author,
    accountId: row.account_id,
    tier: row.tier,
    createdAt: row.created_at,
    title: row.title,
    text: row.text,
    url: row.url,
  });
}

export class FeedbackRepository {
  constructor(private readonly db: Database) {}

  /**
   * Inserts items it hasn't seen; items already stored are left untouched, so re-running ingest for a
   * week never duplicates or rewrites feedback. Returns how many were new.
   */
  insertNew(items: readonly FeedbackItem[], now = new Date()): number {
    const insert = this.db.prepare(
      `INSERT OR IGNORE INTO feedback_items
         (id, source, week, author, account_id, tier, created_at, title, text, url, ingested_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    );
    const existingText = this.db.prepare("SELECT text FROM feedback_items WHERE id = ?");
    const ingestedAt = now.toISOString();
    return inTransaction(this.db, () => {
      let inserted = 0;
      for (const item of items) {
        const stored = existingText.get(item.id) as { text: string } | undefined;
        if (stored && stored.text !== item.text) {
          // Same id, different feedback: never overwrite silently, and never drop it silently either.
          log.warn("Feedback id already used by different text; keeping the stored item", { id: item.id });
        }
        const result = insert.run(
          item.id,
          item.source,
          item.week,
          item.author,
          item.accountId,
          item.tier,
          item.createdAt,
          item.title,
          item.text,
          item.url,
          ingestedAt,
        );
        inserted += Number(result.changes);
      }
      return inserted;
    });
  }

  listByWeek(week: WeekId): FeedbackItem[] {
    const rows = this.db
      .prepare(
        `SELECT id, source, week, author, account_id, tier, created_at, title, text, url
           FROM feedback_items WHERE week = ? ORDER BY created_at, id`,
      )
      .all(week) as unknown as FeedbackRow[];
    return rows.map(fromRow);
  }

  getById(id: string): FeedbackItem | null {
    const row = this.db
      .prepare(
        `SELECT id, source, week, author, account_id, tier, created_at, title, text, url
           FROM feedback_items WHERE id = ?`,
      )
      .get(id) as unknown as FeedbackRow | undefined;
    return row ? fromRow(row) : null;
  }

  /** Weeks that have stored feedback, oldest first. */
  listWeeks(): WeekId[] {
    const rows = this.db.prepare("SELECT DISTINCT week FROM feedback_items").all() as { week: string }[];
    return rows.map((row) => row.week).sort(compareWeeks);
  }
}
