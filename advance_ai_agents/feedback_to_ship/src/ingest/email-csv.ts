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
  const records: { record: Record<string, string>; raw: string; info: { bytes: number } }[] = parse(csv, {
    columns: true,
    skip_empty_lines: true,
    bom: true,
    info: true,
    raw: true,
  });
  const lineAt = physicalLines(Buffer.from(csv));
  const rows: EmailRow[] = [];
  const rejected: ParsedEmails["rejected"] = [];
  for (const { record, raw, info } of records) {
    const parsed = EmailRowSchema.safeParse(record);
    if (parsed.success) {
      rows.push(parsed.data);
    } else {
      // info.bytes is where the record ends; its raw text says where it began.
      const line = lineAt(info.bytes - Buffer.byteLength(raw));
      rejected.push({ line, reason: parsed.error.issues[0]?.message ?? "invalid row" });
    }
  }
  return { rows, rejected };
}

/**
 * The 1-based line a byte offset falls on, counting only LF (so CRLF counts once) and skipping the
 * blank lines in front of a record. Offsets must be asked for in increasing order.
 */
function physicalLines(buf: Buffer): (offset: number) => number {
  let scanned = 0;
  let line = 1;
  return (offset) => {
    let start = offset;
    while (buf[start] === 0x0a || buf[start] === 0x0d) {
      start++;
    }
    for (; scanned < start; scanned++) {
      if (buf[scanned] === 0x0a) {
        line++;
      }
    }
    return line;
  };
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
