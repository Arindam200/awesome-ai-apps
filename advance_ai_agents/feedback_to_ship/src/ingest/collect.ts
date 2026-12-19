import type { FeedbackItem } from "../domain/feedback";
import type { WeekId } from "../domain/week";
import { log } from "../lib/logger";
import type { CustomerDirectory } from "./customers";
import { normalize } from "./normalize";
import type { FeedbackConnector } from "./types";

export interface SourceReport {
  readonly name: string;
  readonly fetched: number;
  readonly accepted: number;
  readonly rejected: number;
  /** Set when the whole source failed (network, auth, bad file). */
  readonly error: string | null;
}

export interface CollectResult {
  readonly items: FeedbackItem[];
  readonly sources: SourceReport[];
}

/**
 * Reads one week from every connector in parallel. A failing source is reported and the others still
 * run, so one expired token doesn't block the whole digest; callers decide whether that is fatal.
 */
export async function collectWeek(
  connectors: readonly FeedbackConnector[],
  week: WeekId,
  directory: CustomerDirectory,
): Promise<CollectResult> {
  const settled = await Promise.allSettled(connectors.map((connector) => connector.fetchWeek(week)));
  const byId = new Map<string, FeedbackItem>();
  const sources: SourceReport[] = [];

  settled.forEach((outcome, index) => {
    const name = connectors[index]?.name ?? `source ${index}`;
    if (outcome.status === "rejected") {
      const message = outcome.reason instanceof Error ? outcome.reason.message : String(outcome.reason);
      log.error("Source failed", { source: name, error: message });
      sources.push({ name, fetched: 0, accepted: 0, rejected: 0, error: message });
      return;
    }
    let accepted = 0;
    let rejected = 0;
    for (const raw of outcome.value) {
      const result = normalize(raw, week, directory);
      if (result.ok) {
        byId.set(result.item.id, result.item);
        accepted++;
      } else {
        rejected++;
        log.warn("Skipped feedback item", { source: name, sourceId: raw.sourceId, reason: result.reason });
      }
    }
    sources.push({ name, fetched: outcome.value.length, accepted, rejected, error: null });
  });

  const items = [...byId.values()].sort((a, b) => a.createdAt.localeCompare(b.createdAt));
  return { items, sources };
}
