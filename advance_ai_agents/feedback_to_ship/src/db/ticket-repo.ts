import type { Quote } from "../contract/schemas";
import { canTransition, type TicketReason, type TicketStatus } from "../domain/ticket";
import { NotFoundError } from "../lib/errors";
import type { Database } from "./connection";

export interface TicketDraftRecord {
  readonly draftId: string;
  readonly runId: string;
  readonly themeId: string;
  readonly week: string;
  readonly reason: TicketReason;
  readonly title: string;
  readonly bodyMarkdown: string;
  readonly labels: string[];
  readonly quotes: Quote[];
  readonly status: TicketStatus;
  readonly approvalId: string | null;
  readonly createdAt: string;
  readonly decidedAt: string | null;
  readonly decidedBy: string | null;
  readonly decisionNote: string | null;
  readonly publishedUrl: string | null;
}

interface DraftRow {
  draft_id: string;
  run_id: string;
  theme_id: string;
  week: string;
  reason: TicketReason;
  title: string;
  body_md: string;
  labels_json: string;
  quotes_json: string;
  status: TicketStatus;
  approval_id: string | null;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
  decision_note: string | null;
  published_url: string | null;
}

const fromRow = (row: DraftRow): TicketDraftRecord => ({
  draftId: row.draft_id,
  runId: row.run_id,
  themeId: row.theme_id,
  week: row.week,
  reason: row.reason,
  title: row.title,
  bodyMarkdown: row.body_md,
  labels: JSON.parse(row.labels_json) as string[],
  quotes: JSON.parse(row.quotes_json) as Quote[],
  status: row.status,
  approvalId: row.approval_id,
  createdAt: row.created_at,
  decidedAt: row.decided_at,
  decidedBy: row.decided_by,
  decisionNote: row.decision_note,
  publishedUrl: row.published_url,
});

export class InvalidTransitionError extends Error {
  override readonly name = "InvalidTransitionError";
}

export class TicketRepository {
  constructor(private readonly db: Database) {}

  /**
   * Creates the draft for a theme and week unless one exists, and returns whichever is stored. A theme
   * gets at most one draft per week, so re-running a step never produces a second ticket.
   */
  createOnce(
    draft: Omit<
      TicketDraftRecord,
      "status" | "approvalId" | "decidedAt" | "decidedBy" | "decisionNote" | "publishedUrl" | "createdAt"
    >,
    now = new Date(),
  ): TicketDraftRecord {
    this.db
      .prepare(
        `INSERT OR IGNORE INTO ticket_drafts
           (draft_id, run_id, theme_id, week, reason, title, body_md, labels_json, quotes_json, status, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)`,
      )
      .run(
        draft.draftId,
        draft.runId,
        draft.themeId,
        draft.week,
        draft.reason,
        draft.title,
        draft.bodyMarkdown,
        JSON.stringify(draft.labels),
        JSON.stringify(draft.quotes),
        now.toISOString(),
      );
    const stored = this.db
      .prepare("SELECT * FROM ticket_drafts WHERE theme_id = ? AND week = ?")
      .get(draft.themeId, draft.week) as unknown as DraftRow | undefined;
    if (!stored) {
      throw new Error(`Draft for theme ${draft.themeId} in ${draft.week} was not stored`);
    }
    return fromRow(stored);
  }

  get(draftId: string): TicketDraftRecord | null {
    const row = this.db.prepare("SELECT * FROM ticket_drafts WHERE draft_id = ?").get(draftId) as unknown as
      | DraftRow
      | undefined;
    return row ? fromRow(row) : null;
  }

  require(draftId: string): TicketDraftRecord {
    const draft = this.get(draftId);
    if (!draft) {
      throw new NotFoundError(`Unknown draft '${draftId}'`);
    }
    return draft;
  }

  list(): TicketDraftRecord[] {
    const rows = this.db
      .prepare("SELECT * FROM ticket_drafts ORDER BY created_at DESC")
      .all() as unknown as DraftRow[];
    return rows.map(fromRow);
  }

  findByThemeWeek(themeId: string, week: string): TicketDraftRecord | null {
    const row = this.db
      .prepare("SELECT * FROM ticket_drafts WHERE theme_id = ? AND week = ?")
      .get(themeId, week) as unknown as DraftRow | undefined;
    return row ? fromRow(row) : null;
  }

  /** Every draft ever made for a theme, oldest week first. */
  listByTheme(themeId: string): TicketDraftRecord[] {
    const rows = this.db
      .prepare("SELECT * FROM ticket_drafts WHERE theme_id = ? ORDER BY week, created_at")
      .all(themeId) as unknown as DraftRow[];
    return rows.map(fromRow);
  }

  listByRun(runId: string): TicketDraftRecord[] {
    const rows = this.db
      .prepare("SELECT * FROM ticket_drafts WHERE run_id = ? ORDER BY created_at, draft_id")
      .all(runId) as unknown as DraftRow[];
    return rows.map(fromRow);
  }

  setApprovalId(draftId: string, approvalId: string): void {
    this.db.prepare("UPDATE ticket_drafts SET approval_id = ? WHERE draft_id = ?").run(approvalId, draftId);
  }

  /** Records a reviewer's decision; an approval may replace the body with an edited one. */
  decide(
    draftId: string,
    decision: { approved: boolean; by: string; note?: string; editedBody?: string },
    now = new Date(),
  ): TicketDraftRecord {
    const draft = this.require(draftId);
    const next: TicketStatus = decision.approved ? "APPROVED" : "REJECTED";
    this.assertTransition(draft, next);
    const result = this.db
      .prepare(
        `UPDATE ticket_drafts SET status = ?, decided_at = ?, decided_by = ?, decision_note = ?, body_md = ?
          WHERE draft_id = ? AND status = 'PENDING'`,
      )
      .run(
        next,
        now.toISOString(),
        decision.by,
        decision.note ?? null,
        decision.editedBody ?? draft.bodyMarkdown,
        draftId,
      );
    // Zero rows means someone else decided in the meantime: report it instead of claiming success.
    if (Number(result.changes) === 0) {
      throw new InvalidTransitionError(`Draft ${draftId} was decided by someone else in the meantime`);
    }
    return this.require(draftId);
  }

  /**
   * Hands a still-undecided draft over to a new run of the same week (its earlier run ended without a
   * decision, e.g. it failed), so the new run's approval step can record the decision.
   */
  adopt(draftId: string, runId: string): TicketDraftRecord {
    this.db
      .prepare(
        "UPDATE ticket_drafts SET run_id = ?, approval_id = NULL WHERE draft_id = ? AND status = 'PENDING'",
      )
      .run(runId, draftId);
    return this.require(draftId);
  }

  markPublished(draftId: string, url: string | null): TicketDraftRecord {
    const draft = this.require(draftId);
    this.assertTransition(draft, "PUBLISHED");
    const result = this.db
      .prepare(
        "UPDATE ticket_drafts SET status = 'PUBLISHED', published_url = ? WHERE draft_id = ? AND status = 'APPROVED'",
      )
      .run(url, draftId);
    if (Number(result.changes) === 0) {
      throw new InvalidTransitionError(`Draft ${draftId} changed state while it was being published`);
    }
    return this.require(draftId);
  }

  private assertTransition(draft: TicketDraftRecord, next: TicketStatus): void {
    if (!canTransition(draft.status, next)) {
      throw new InvalidTransitionError(`Draft ${draft.draftId} is ${draft.status}; it can't become ${next}`);
    }
  }
}
