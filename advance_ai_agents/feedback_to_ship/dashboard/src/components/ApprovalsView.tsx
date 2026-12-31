"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { count, DECIDED, dateTime, isProcessed, weekName } from "@/format";
import type { Draft } from "@/types";
import styles from "./ApprovalsView.module.css";
import { useStore } from "./DataProvider";
import { Icon } from "./Icon";
import { Banner } from "./Panel";
import { ApprovalsSkeleton } from "./Skeleton";
import { Loaded } from "./States";
import { Reason, Ticket } from "./Ticket";
import { useParam } from "./useParam";

export function ApprovalsView() {
  const { approvals } = useStore();
  return (
    <Loaded resource={approvals} skeleton={<ApprovalsSkeleton />}>
      {(data) => <Queue all={data.drafts} />}
    </Loaded>
  );
}

function Queue({ all }: { all: readonly Draft[] }) {
  const { radar, runs, week, setWeek } = useStore();
  const [draftId, select] = useParam("draft");
  // Every ticket, until a week is picked. A link to a ticket from another week still opens it.
  const elsewhere = all.some((draft) => draft.draftId === draftId && draft.week !== week);
  const drafts = week && !elsewhere ? all.filter((draft) => draft.week === week) : all;
  /** The ticket decided last. It stays open instead of making way for the next one in the queue. */
  const [decidedId, keepOpen] = useState<string | null>(null);
  /** Unsent edits per draft, so switching tickets doesn't lose them. */
  const [edits, setEdits] = useState<Record<string, string>>({});

  // On small screens the ticket sits below the queue, so go to the one that was picked.
  useEffect(() => {
    if (draftId && matchMedia("(max-width: 1236px)").matches) {
      document.querySelector("article")?.scrollIntoView({ block: "start" });
    }
  }, [draftId]);

  // Biggest impact first. Tickets from a week that isn't loaded keep their order, after the others.
  const impact = (draft: Draft) =>
    (radar.data?.week === draft.week
      ? radar.data.themes.find((theme) => theme.themeId === draft.themeId)?.weightedImpact
      : undefined) ?? 0;
  const pending = drafts.filter((draft) => draft.status === "PENDING").sort((a, b) => impact(b) - impact(a));
  const decided = drafts.filter((draft) => draft.status !== "PENDING");
  const find = (id: string | null) => drafts.find((draft) => draft.draftId === id);
  const current = find(draftId) ?? find(decidedId) ?? pending[0] ?? drafts[0];
  if (!current && week) {
    const waiting = all.filter((draft) => draft.status === "PENDING").length;
    const read = runs.data?.runs.some((run) => run.week === week && isProcessed(run));
    return (
      <Banner
        icon="approvals"
        title={`No tickets in ${weekName(week).toLowerCase()}`}
        actions={
          waiting > 0 && (
            <button type="button" className="button primary" onClick={() => setWeek(null)}>
              Review {count(waiting, "ticket")}
            </button>
          )
        }
      >
        {read ? "No urgent bug that week needed a new ticket." : "The run of that week didn't finish."}
      </Banner>
    );
  }
  if (!current) {
    return (
      <Banner icon="approvals" title="Nothing to approve">
        When a run finds an urgent bug nobody is tracking yet, it drafts a ticket and waits here for your
        decision.
      </Banner>
    );
  }
  const next = pending.find((draft) => draft !== current);

  const row = (draft: Draft) => (
    <li key={draft.draftId}>
      <button
        type="button"
        className={`row ${styles.row}`}
        aria-current={draft === current ? "true" : undefined}
        onClick={() => select(draft.draftId)}
      >
        <Icon name={draft.status === "PENDING" ? "waiting" : DECIDED[draft.status].icon} />
        <span>
          <span className={`row-title ${styles.title}`}>{draft.title}</span>
          <span className="row-note">
            {draft.status === "PENDING" ? (
              <Reason draft={draft} />
            ) : (
              <span>
                {DECIDED[draft.status].label}
                {draft.decidedAt && ` ${dateTime(draft.decidedAt)}`}
              </span>
            )}
          </span>
        </span>
      </button>
    </li>
  );

  return (
    <div className="page">
      <Banner
        tone={pending.length > 0 ? "waiting" : "good"}
        icon={pending.length > 0 ? "waiting" : "ok"}
        title={
          pending.length === 0
            ? "All decided"
            : `${count(pending.length, "ticket")} ${pending.length === 1 ? "needs" : "need"} your decision`
        }
        actions={
          pending.length === 0 && (
            <Link href="/runs" className="button">
              See the run
            </Link>
          )
        }
      />
      <section className={`panel ${styles.queue}`}>
        <header className="panel-head">
          <Icon name="ticket" />
          <h2>Tickets</h2>
        </header>
        <div className={styles.lists}>
          {pending.length > 0 && <ul className="rows">{pending.map(row)}</ul>}
          {decided.length > 0 && (
            <>
              {pending.length > 0 && <h3 className={`panel-sub ${styles.decided}`}>Decided</h3>}
              <ul className="rows">{decided.map(row)}</ul>
            </>
          )}
        </div>
      </section>
      <Ticket
        key={current.draftId}
        draft={current}
        edited={edits[current.draftId] ?? null}
        onEdit={(text) =>
          setEdits(({ [current.draftId]: _, ...rest }) =>
            text === null ? rest : { ...rest, [current.draftId]: text },
          )
        }
        onDecide={() => keepOpen(current.draftId)}
        onNext={next && (() => select(next.draftId))}
      />
    </div>
  );
}
