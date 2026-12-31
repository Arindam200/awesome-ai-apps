import type { TicketDraftRecord } from "../db/ticket-repo";

export interface PublishResult {
  /** Link to the created ticket; null when the publisher has no web address (local file). */
  readonly url: string | null;
}

/** Where approved tickets go. Implementations must be safe to call twice for the same draft. */
export interface Publisher {
  readonly name: string;
  publish(draft: TicketDraftRecord): Promise<PublishResult>;
}

/** Hidden marker in every published body, used to find a ticket again after a crash. */
export function draftMarker(draftId: string): string {
  return `<!-- feedback-to-ship:draft:${draftId} -->`;
}
