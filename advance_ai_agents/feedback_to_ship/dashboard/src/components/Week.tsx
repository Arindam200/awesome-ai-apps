"use client";

import { useRef } from "react";
import { isProcessed, weekDates, weekName } from "@/format";
import { isPending, useStore } from "./DataProvider";
import { Arrow, Icon } from "./Icon";
import { Bone } from "./Skeleton";
import styles from "./Week.module.css";

/** The week everything on the page is about, as a button that opens a list of the others. */
export function Week() {
  const { runs, approvals, week: picked, setWeek } = useStore();
  const menu = useRef<HTMLDivElement>(null);
  const all = runs.data?.runs ?? [];
  // With no week picked, the API serves the latest processed calendar week. That is the newest run's
  // week, unless the newest run is still being read (shown as is) or is a backfill of an older week.
  const newest = all[0];
  const latestProcessed = all
    .filter(isProcessed)
    .map((run) => run.week)
    .sort()
    .at(-1);
  const fallback = newest && !isProcessed(newest) ? newest.week : (latestProcessed ?? newest?.week);
  const week = (picked && all.find((run) => run.week === picked)?.week) || fallback;
  if (!week) {
    return isPending(runs) ? <Bone width={216} height={34} className={styles.loading} /> : null;
  }
  // The newest week, even while it is being read, and every week that is done. A run that failed while
  // posting approved tickets stays too: its themes exist, and its tickets still need attention.
  const unposted = new Set(
    approvals.data?.drafts.filter((draft) => draft.status === "APPROVED").map((draft) => draft.runId),
  );
  const done = all.filter(
    (run, index) => index === 0 || isProcessed(run) || (run.status === "failed" && unposted.has(run.runId)),
  );
  const weeks = [...new Set(done.map((run) => run.week))];

  const name = (
    <>
      <Icon name="calendar" size={18} />
      <span className={styles.name}>{weekName(week)}</span>
      <span className={styles.dates}>{weekDates(week)}</span>
    </>
  );
  if (weeks.length < 2) {
    return <p className={styles.week}>{name}</p>;
  }
  const pick = (value: string) => {
    menu.current?.hidePopover();
    // A run or a ticket that is open belongs to the week before.
    const query = new URLSearchParams(window.location.search);
    query.delete("run");
    query.delete("draft");
    window.history.replaceState(null, "", query.size > 0 ? `?${query}` : window.location.pathname);
    // Whoever looks at the newest week moves along when the next one comes in. "No week picked" is
    // only used when every page reads it the same way (the radar's default and the newest run agree);
    // after a backfill of an older week they differ, so the pick stays explicit. So does a failed newest
    // week: the radar's default skips failed runs and would show the week before.
    setWeek(value === fallback && value === newest?.week && newest.status !== "failed" ? null : value);
  };
  return (
    <>
      <button
        type="button"
        className={`${styles.week} ${styles.pick}`}
        popoverTarget="weeks"
        title="Show another week"
      >
        {name}
        <Arrow to="down" />
      </button>
      <div id="weeks" popover="auto" ref={menu} className={styles.weeks}>
        {weeks.map((value) => (
          <button
            key={value}
            type="button"
            aria-current={value === week ? "true" : undefined}
            onClick={() => pick(value)}
          >
            {weekName(value)}
            <span>{weekDates(value)}</span>
          </button>
        ))}
      </div>
    </>
  );
}
