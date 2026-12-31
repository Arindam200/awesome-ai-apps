import { TriageOutputSchema, type TriageResult } from "../domain/triage";
import type { Database } from "./connection";

interface TriageRow {
  item_id: string;
  run_id: string;
  category: string;
  urgency: string;
  summary: string;
  exact_quote: string;
  quote_verified: number;
  input_tokens: number;
  output_tokens: number;
}

function fromRow(row: TriageRow): TriageResult {
  const output = TriageOutputSchema.parse({
    category: row.category,
    urgency: row.urgency,
    summary: row.summary,
    exactQuote: row.exact_quote,
  });
  return {
    ...output,
    itemId: row.item_id,
    runId: row.run_id,
    quoteVerified: row.quote_verified === 1,
    inputTokens: row.input_tokens,
    outputTokens: row.output_tokens,
  };
}

export class TriageRepository {
  constructor(private readonly db: Database) {}

  get(itemId: string): TriageResult | null {
    const row = this.db.prepare("SELECT * FROM triage_results WHERE item_id = ?").get(itemId) as unknown as
      | TriageRow
      | undefined;
    return row ? fromRow(row) : null;
  }

  /** Saves a result once; a second save for the same item is ignored (the first answer stands). */
  save(result: TriageResult): void {
    this.db
      .prepare(
        `INSERT OR IGNORE INTO triage_results
           (item_id, run_id, category, urgency, summary, exact_quote, quote_verified, input_tokens, output_tokens)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        result.itemId,
        result.runId,
        result.category,
        result.urgency,
        result.summary,
        result.exactQuote,
        result.quoteVerified ? 1 : 0,
        result.inputTokens,
        result.outputTokens,
      );
  }

  listByWeek(week: string): TriageResult[] {
    const rows = this.db
      .prepare(
        `SELECT t.* FROM triage_results t JOIN feedback_items f ON f.id = t.item_id
          WHERE f.week = ? ORDER BY f.created_at, f.id`,
      )
      .all(week) as unknown as TriageRow[];
    return rows.map(fromRow);
  }
}
