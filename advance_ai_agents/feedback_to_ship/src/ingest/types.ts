import type { Source } from "../domain/feedback";
import type { WeekId } from "../domain/week";

/** Feedback as a connector reads it, before cleaning, customer lookup and validation. */
export interface RawFeedback {
  readonly source: Source;
  /** The id the source uses (issue number, message id, email Message-ID). */
  readonly sourceId: string;
  readonly author: string;
  /** ISO-8601 timestamp. */
  readonly createdAt: string;
  readonly title: string | null;
  readonly body: string;
  readonly url: string | null;
}

/** One place feedback comes from. Each connector returns only items created in the given week. */
export interface FeedbackConnector {
  readonly source: Source;
  /** Shown in logs and run summaries, e.g. "GitHub owner/repo" or "email CSV". */
  readonly name: string;
  fetchWeek(week: WeekId): Promise<RawFeedback[]>;
}
