import type { GroundingStatus } from "../domain/theme";
import type { Category, Urgency } from "../domain/triage";
import type { Database } from "./connection";
import { decodeVector, encodeVector } from "./vectors";

export interface ThemeRecord {
  readonly themeId: string;
  readonly title: string;
  readonly category: Category;
  readonly firstSeenWeek: string;
  readonly centroid: number[];
  readonly memberCount: number;
}

export interface GroundingRef {
  readonly kind: "issue" | "doc";
  readonly title: string;
  readonly url: string;
}

export interface ThemeWeekRecord {
  readonly themeId: string;
  readonly week: string;
  readonly reporters: number;
  readonly items: number;
  readonly weightedImpact: number;
  readonly baselineAvg: number;
  readonly spikeRatio: number;
  readonly isSpike: boolean;
  readonly urgency: Urgency;
  readonly grounding: GroundingStatus;
  readonly groundingRef: GroundingRef | null;
}

interface ThemeRow {
  theme_id: string;
  title: string;
  category: Category;
  first_seen_week: string;
  centroid: Uint8Array;
  member_count: number;
}

interface ThemeWeekRow {
  theme_id: string;
  week: string;
  reporters: number;
  items: number;
  weighted_impact: number;
  baseline_avg: number;
  spike_ratio: number;
  is_spike: number;
  urgency: Urgency;
  grounding: GroundingStatus;
  grounding_ref_json: string | null;
}

const themeFromRow = (row: ThemeRow): ThemeRecord => ({
  themeId: row.theme_id,
  title: row.title,
  category: row.category,
  firstSeenWeek: row.first_seen_week,
  centroid: decodeVector(row.centroid),
  memberCount: row.member_count,
});

const weekFromRow = (row: ThemeWeekRow): ThemeWeekRecord => ({
  themeId: row.theme_id,
  week: row.week,
  reporters: row.reporters,
  items: row.items,
  weightedImpact: row.weighted_impact,
  baselineAvg: row.baseline_avg,
  spikeRatio: row.spike_ratio,
  isSpike: row.is_spike === 1,
  urgency: row.urgency,
  grounding: row.grounding,
  groundingRef: row.grounding_ref_json ? (JSON.parse(row.grounding_ref_json) as GroundingRef) : null,
});

export class ThemeRepository {
  constructor(private readonly db: Database) {}

  listThemes(): ThemeRecord[] {
    const rows = this.db
      .prepare("SELECT * FROM themes ORDER BY created_at, theme_id")
      .all() as unknown as ThemeRow[];
    return rows.map(themeFromRow);
  }

  getTheme(themeId: string): ThemeRecord | null {
    const row = this.db.prepare("SELECT * FROM themes WHERE theme_id = ?").get(themeId) as unknown as
      | ThemeRow
      | undefined;
    return row ? themeFromRow(row) : null;
  }

  createTheme(theme: ThemeRecord, now = new Date()): void {
    this.db
      .prepare(
        `INSERT INTO themes (theme_id, title, category, first_seen_week, centroid, member_count, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        theme.themeId,
        theme.title,
        theme.category,
        theme.firstSeenWeek,
        encodeVector(theme.centroid),
        theme.memberCount,
        now.toISOString(),
      );
  }

  /** New members joined from `week`; an older week (e.g. history loaded later) moves "first seen" back. */
  updateCentroid(themeId: string, centroid: readonly number[], memberCount: number, week: string): void {
    this.db
      .prepare(
        "UPDATE themes SET centroid = ?, member_count = ?, first_seen_week = MIN(first_seen_week, ?) WHERE theme_id = ?",
      )
      .run(encodeVector(centroid), memberCount, week, themeId);
  }

  rename(themeId: string, title: string): void {
    this.db.prepare("UPDATE themes SET title = ? WHERE theme_id = ?").run(title, themeId);
  }

  addMember(itemId: string, themeId: string, week: string, similarity: number): void {
    this.db
      .prepare(
        "INSERT OR IGNORE INTO theme_members (item_id, theme_id, week, similarity) VALUES (?, ?, ?, ?)",
      )
      .run(itemId, themeId, week, similarity);
  }

  /** Item id → theme id for the given items that already belong to a theme. */
  membershipOf(itemIds: readonly string[]): Map<string, string> {
    const select = this.db.prepare("SELECT theme_id FROM theme_members WHERE item_id = ?");
    const found = new Map<string, string>();
    for (const itemId of itemIds) {
      const row = select.get(itemId) as { theme_id: string } | undefined;
      if (row) {
        found.set(itemId, row.theme_id);
      }
    }
    return found;
  }

  memberIds(themeId: string, week: string): string[] {
    const rows = this.db
      .prepare("SELECT item_id FROM theme_members WHERE theme_id = ? AND week = ? ORDER BY item_id")
      .all(themeId, week) as { item_id: string }[];
    return rows.map((row) => row.item_id);
  }

  themeIdsInWeek(week: string): string[] {
    const rows = this.db
      .prepare("SELECT DISTINCT theme_id FROM theme_members WHERE week = ? ORDER BY theme_id")
      .all(week) as { theme_id: string }[];
    return rows.map((row) => row.theme_id);
  }

  saveWeek(record: ThemeWeekRecord): void {
    this.db
      .prepare(
        `INSERT INTO theme_weeks (theme_id, week, reporters, items, weighted_impact, baseline_avg, spike_ratio,
                                  is_spike, urgency, grounding, grounding_ref_json)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
         ON CONFLICT (theme_id, week) DO UPDATE SET
           reporters = excluded.reporters, items = excluded.items, weighted_impact = excluded.weighted_impact,
           baseline_avg = excluded.baseline_avg, spike_ratio = excluded.spike_ratio, is_spike = excluded.is_spike,
           urgency = excluded.urgency, grounding = excluded.grounding,
           grounding_ref_json = excluded.grounding_ref_json`,
      )
      .run(
        record.themeId,
        record.week,
        record.reporters,
        record.items,
        record.weightedImpact,
        record.baselineAvg,
        record.spikeRatio,
        record.isSpike ? 1 : 0,
        record.urgency,
        record.grounding,
        record.groundingRef ? JSON.stringify(record.groundingRef) : null,
      );
  }

  setGrounding(themeId: string, week: string, status: GroundingStatus, ref: GroundingRef | null): void {
    this.db
      .prepare("UPDATE theme_weeks SET grounding = ?, grounding_ref_json = ? WHERE theme_id = ? AND week = ?")
      .run(status, ref ? JSON.stringify(ref) : null, themeId, week);
  }

  listWeek(week: string): ThemeWeekRecord[] {
    const rows = this.db
      .prepare("SELECT * FROM theme_weeks WHERE week = ? ORDER BY weighted_impact DESC, theme_id")
      .all(week) as unknown as ThemeWeekRow[];
    return rows.map(weekFromRow);
  }

  /** Reporters per week for one theme, as stored by earlier trend computations. */
  reporterHistory(themeId: string): Map<string, number> {
    const rows = this.db
      .prepare("SELECT week, reporters FROM theme_weeks WHERE theme_id = ?")
      .all(themeId) as { week: string; reporters: number }[];
    return new Map(rows.map((row) => [row.week, row.reporters]));
  }
}
