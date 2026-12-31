import { count, isProcessed, number } from "./format";
import type { Draft, RadarFile, Run } from "./types";

export interface Stop {
  readonly name: string;
  /** What happened there, in a word or two. Empty while the week hasn't come that far. */
  readonly note: string;
  /** The end of the note, for screens with room for it. */
  readonly more?: string;
  readonly tone?: "hot" | "waiting" | "good";
}

export interface Journey {
  /** Always four: reports, themes, tickets, GitHub. */
  readonly stops: readonly Stop[];
  /** Where the week is: 0 is the first stop, 2.5 is halfway between the third and the last. */
  readonly at: number;
}

const LAST = 3;
/** How close a week gets to the last stop while its tickets are decided but not posted. */
const ALMOST = 0.7;

/**
 * Every week makes the same trip: its reports are read, grouped into themes, the urgent ones become
 * tickets, and approved tickets go to GitHub. This works out how far a run has come on that trip.
 * `drafts` is null when the tickets couldn't be loaded: those stops then say so instead of "none".
 */
export function journeyOf(run: Run | undefined, radar: RadarFile | null, drafts: readonly Draft[] | null): Journey {
  if (drafts === null) {
    return {
      stops: [
        reports(run, radar),
        themes(run, radar, false),
        { name: "Tickets", note: "couldn't load", tone: "hot" },
        { name: "GitHub", note: "" },
      ],
      at: position(run, 0, 0),
    };
  }
  const tickets = run ? drafts.filter((draft) => draft.runId === run.runId) : [];
  const having = (status: Draft["status"]) => tickets.filter((draft) => draft.status === status).length;
  const waiting = having("PENDING");
  return {
    stops: [
      reports(run, radar),
      themes(run, radar, tickets.length > 0),
      ticketsStop(run, tickets.length, waiting),
      github(run, tickets.length, having("PUBLISHED"), having("APPROVED")),
    ],
    at: position(run, tickets.length, waiting),
  };
}

function position(run: Run | undefined, tickets: number, waiting: number): number {
  if (!run) {
    return 0;
  }
  if (run.status === "completed") {
    return LAST;
  }
  if (tickets > 0) {
    return 2 + Math.min(1 - waiting / tickets, ALMOST);
  }
  return run.items.total > 0 ? run.items.done / run.items.total : 0;
}

/** The week's totals, once the run got that far and that week is the one on the radar. */
const totalsOf = (run: Run | undefined, radar: RadarFile | null) =>
  run && isProcessed(run) && radar?.week === run.week ? radar.totals : null;

function reports(run: Run | undefined, radar: RadarFile | null): Stop {
  if (!run) {
    return { name: "Reports", note: "" };
  }
  const { total, done } = run.items;
  const name = count(total, "report");
  if (done < total && run.status === "running") {
    return { name, note: `${number(done)} read`, more: "so far" };
  }
  if (done < total && run.status === "failed") {
    return { name, note: `stopped at ${number(done)}`, tone: "hot" };
  }
  const totals = totalsOf(run, radar);
  return { name, note: totals ? count(totals.reporters, "person", "people") : "all read" };
}

function themes(run: Run | undefined, radar: RadarFile | null, hasTickets: boolean): Stop {
  const totals = totalsOf(run, radar);
  if (totals) {
    return {
      name: count(totals.themes, "theme"),
      ...(totals.spikes > 0
        ? { note: `${number(totals.spikes)} spiking`, tone: "hot" }
        : { note: "none spiking" }),
    };
  }
  const reading = !run || run.items.done < run.items.total;
  if (reading || hasTickets) {
    return { name: "Themes", note: "" };
  }
  return run.status === "failed"
    ? { name: "Themes", note: "stopped here", tone: "hot" }
    : { name: "Themes", note: run.status === "running" ? "being grouped" : "" };
}

function ticketsStop(run: Run | undefined, tickets: number, waiting: number): Stop {
  if (tickets === 0) {
    return run?.status === "completed"
      ? { name: "No tickets", note: "none needed" }
      : { name: "Tickets", note: "" };
  }
  const name = count(tickets, "ticket");
  if (waiting === 0) {
    return { name, note: "all decided" };
  }
  return {
    name,
    note: waiting === tickets ? "waiting" : `${number(waiting)} waiting`,
    more: "for you",
    tone: "waiting",
  };
}

function github(run: Run | undefined, tickets: number, posted: number, approved: number): Stop {
  const name = "GitHub";
  if (run?.status === "failed" && approved > 0) {
    return { name, note: `${number(approved)} not posted`, tone: "hot" };
  }
  if (posted > 0) {
    return { name, note: `${number(posted)} posted`, tone: "good" };
  }
  if (approved > 0) {
    return { name, note: `${number(approved)} approved`, tone: "good" };
  }
  if (run?.status === "completed") {
    return { name, note: "none posted" };
  }
  return tickets > 0 ? { name, note: "not posted", more: "yet" } : { name, note: "" };
}
