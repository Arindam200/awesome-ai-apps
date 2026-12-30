import { readFile } from "node:fs/promises";
import { parse } from "csv-parse/sync";
import { z } from "zod";
import { isInWeek, type WeekId } from "../domain/week";
import { log } from "../lib/logger";
import type { FeedbackConnector, RawFeedback } from "./types";

/**
 * Reads support email from a CSV export, the format help desks (Zendesk, Intercom, Help Scout) and
 * Gmail exports can all be mapped to. Required columns:
 * message_id, received_at, from_email, from_name, subject, body
 */

export const EmailRowSchema = z.object({
  message_id: z.string().trim().min(1),
  received_at: z.iso.datetime({ offset: true }),
  from_email: z.email(),
  from_name: z.string().trim(),
  subject: z.string().trim(),
  body: z.string(),
});
export type EmailRow = z.infer<typeof EmailRowSchema>;

export interface ParsedEmails {
  readonly rows: EmailRow[];
  /** 1-based CSV line numbers of rows that failed validation, with the reason. */
  readonly rejected: { line: number; reason: string }[];
}

export function parseEmailCsv(csv: string): ParsedEmails {
  const records: { record: Record<string, string>; info: { lines: number } }[] = parse(csv, {
    columns: true,
    skip_empty_lines: true,
    bom: true,
    info: true,
  });
  const rows: EmailRow[] = [];
  const rejected: ParsedEmails["rejected"] = [];
  for (const { record, info } of records) {
    const parsed = EmailRowSchema.safeParse(record);
    if (parsed.success) {
      rows.push(parsed.data);
    } else {
      rejected.push({
        line: startLine(record, info.lines),
        reason: parsed.error.issues[0]?.message ?? "invalid row",
      });
    }
  }
  return { rows, rejected };
}

/** The parser reports the line a record ends on; a quoted multi-line field moves its start back. */
function startLine(record: Record<string, string>, endLine: number): number {
  const breaks = Object.values(record).reduce((sum, value) => sum + (value.match(/\n/g)?.length ?? 0), 0);
  return endLine - breaks;
}

export function mapEmailRow(row: EmailRow): RawFeedback {
  return {
    source: "email",
    sourceId: row.message_id,
    author: row.from_email.toLowerCase(),
    createdAt: row.received_at,
    title: row.subject || null,
    body: row.body,
    url: null,
  };
}

export function createEmailCsvConnector(path: string): FeedbackConnector {
  return {
    source: "email",
    name: `email CSV ${path}`,
    async fetchWeek(week: WeekId): Promise<RawFeedback[]> {
      const { rows, rejected } = parseEmailCsv(await readFile(path, "utf8"));
      if (rejected.length > 0) {
        log.warn("Skipped invalid email rows", { file: path, rejected: rejected.slice(0, 10) });
      }
      return rows.filter((row) => isInWeek(new Date(row.received_at), week)).map(mapEmailRow);
    },
  };
}
