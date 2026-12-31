import { z } from "zod";

export const TICKET_STATUSES = ["PENDING", "APPROVED", "REJECTED", "PUBLISHED"] as const;
export const TicketStatusSchema = z.enum(TICKET_STATUSES);
export type TicketStatus = z.infer<typeof TicketStatusSchema>;

/** Why a draft was created and the run paused. */
export const TICKET_REASONS = ["p0", "spike"] as const;
export const TicketReasonSchema = z.enum(TICKET_REASONS);
export type TicketReason = z.infer<typeof TicketReasonSchema>;

/** Allowed status changes; anything else is a bug and is refused. */
const TRANSITIONS: Readonly<Record<TicketStatus, readonly TicketStatus[]>> = {
  PENDING: ["APPROVED", "REJECTED"],
  APPROVED: ["PUBLISHED"],
  REJECTED: [],
  PUBLISHED: [],
};

export function canTransition(from: TicketStatus, to: TicketStatus): boolean {
  return TRANSITIONS[from].includes(to);
}
