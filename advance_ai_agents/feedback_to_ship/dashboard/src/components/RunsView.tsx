"use client";

import Link from "next/link";
import { type CSSProperties, useEffect, useRef, useState } from "react";
import { isLive } from "@/api";
import {
  count,
  dateTime,
  describeSource,
  isDefaultWeek,
  number,
  RUN_STATUS,
  runHeadline,
  runSummary,
  usd,
  weekName,
  weekShort,
} from "@/format";
import { niceStep } from "@/radar-layout";
import type { Run, SourceReport } from "@/types";
import { errorMessage, useStore } from "./DataProvider";
import { Arrow, Icon } from "./Icon";
import { Banner, Facts, Panel } from "./Panel";
import { RunStarter } from "./RunStarter";
import styles from "./RunsView.module.css";
import { RunsSkeleton } from "./Skeleton";
import { Loaded } from "./States";
import { useParam } from "./useParam";

export function RunsView() {
  const { runs } = useStore();
  return (
    <Loaded resource={runs} skeleton={<RunsSkeleton />}>
      {(data) => <Runs runs={data.runs} />}
    </Loaded>
  );
}

function Runs({ runs }: { runs: readonly Run[] }) {
  const { week, setWeek } = useStore();
  const [runId, select] = useParam("run");
  const opened = runs.find((item) => item.runId === runId);
  const run = opened ?? runs.find((item) => item.week === week) ?? runs[0];

  // Opening a run also moves the rest of the page to its week, by the same rule as the week picker:
  // null only for the default week, explicit for a backfill or a failed newest run (see isDefaultWeek).
  const openedWeek = opened?.week;
  const openedIsDefault = openedWeek !== undefined && isDefaultWeek(runs, openedWeek);
  useEffect(() => {
    if (openedWeek) {
      setWeek(openedIsDefault ? null : openedWeek);
    }
  }, [openedWeek, openedIsDefault, setWeek]);

  if (!run) {
    return (
      <Banner icon="runs" title="No runs yet" actions={<RunStarter primary />}>
        A run reads one week of feedback, groups it into themes and drafts tickets for you.
      </Banner>
    );
  }
  return (
    <div className="page">
      <Banner
        tone={TONE[run.status]}
        icon={RUN_STATUS[run.status].icon}
        title={runHeadline(run)}
        actions={
          <>
            <RunStarter />
            <NextAction key={run.runId} run={run} />
          </>
        }
      >
        <p>{runSummary(run)}</p>
        {run.status === "failed" && run.error && <p className="error">{run.error}</p>}
      </Banner>
      <Columns runs={runs} selected={run} onSelect={select} />
      <div className="left stack" key={run.runId}>
        <Panel icon="sources" title="Where the reports came from">
          <ul className="rows">
            {run.sources.map((source) => (
              <SourceRow key={source.name} source={source} />
            ))}
          </ul>
        </Panel>
        <Panel icon="info" title="About this run">
          <Facts
            facts={[
              ["Started", dateTime(run.startedAt)],
              [run.status === "failed" ? "Stopped" : "Finished", run.finishedAt && dateTime(run.finishedAt)],
              ["Tokens", `${number(run.tokens.input)} in, ${number(run.tokens.output)} out`],
              ["Estimated cost", run.costUsd === null ? null : usd(run.costUsd)],
              [
                "Trace",
                run.traceUrl && (
                  <a href={run.traceUrl} target="_blank" rel="noreferrer">
                    Open in Future AGI <Arrow to="external" />
                  </a>
                ),
              ],
            ]}
          />
        </Panel>
      </div>
    </div>
  );
}

const TONE = { paused: "waiting", failed: "hot", completed: "good", running: undefined } as const;

function NextAction({ run }: { run: Run }) {
  const { resumeRun, job } = useStore();
  const [error, setError] = useState<string | null>(null);
  if (run.status === "paused") {
    const first = run.waitingOn[0];
    return (
      <Link
        href={first ? `/approvals?draft=${encodeURIComponent(first)}` : "/approvals"}
        className="button primary"
      >
        Review {count(run.waitingOn.length, "ticket")}
      </Link>
    );
  }
  if (run.status !== "failed") {
    return null;
  }
  const resume = async () => {
    setError(null);
    try {
      await resumeRun(run.runId);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  };
  return (
    <>
      <button
        type="button"
        className="button primary"
        onClick={() => void resume()}
        disabled={job !== null}
        title="Continues from where it stopped"
      >
        Resume run
      </button>
      {error && (
        <p className={isLive ? "error" : "notice"} role="alert">
          {error}
        </p>
      )}
    </>
  );
}

function SourceRow({ source }: { source: SourceReport }) {
  const { source: channel, label, detail } = describeSource(source.name);
  return (
    <li className="row">
      <Icon name={source.error ? "alert" : (channel ?? "history")} />
      <div>
        <p className="row-title">{label}</p>
        {detail && <p className="row-note">{detail}</p>}
        {source.error && <p className="error">{source.error}</p>}
      </div>
      <p className={`numbers ${styles.reports}`}>
        {source.error ? "Not read" : count(source.accepted, "report")}
        {source.rejected > 0 && <span className="row-note">{number(source.rejected)} skipped</span>}
      </p>
    </li>
  );
}

// ---------- The picture: one column of dots per run ----------

const PER_ROW = 4;
const MAX_ROWS = 14;
const PITCH = 22;
const DOT = 7.6;

/** Each run as a stack of its reports, oldest on the left. Dots fill in as the run reads them. */
function Columns({
  runs,
  selected,
  onSelect,
}: {
  runs: readonly Run[];
  selected: Run;
  onSelect(runId: string): void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // The newest run is on the right; with many weeks, start there.
    scroller.current?.scrollTo({ left: scroller.current.scrollWidth });
  }, []);
  const busiest = Math.max(1, ...runs.map((run) => run.items.total));
  const unit = niceStep(busiest / (PER_ROW * MAX_ROWS));
  const rows = Math.ceil(busiest / unit / PER_ROW);

  return (
    <Panel
      icon="weeks"
      title="Reports by week"
      foot={`Each dot is ${unit === 1 ? "one report" : count(unit, "report")}. Pick a week to see its run.`}
      className="right"
    >
      <div className={styles.columns} ref={scroller} style={{ "--rows": rows } as CSSProperties}>
        {[...runs].reverse().map((run) => {
          const status = RUN_STATUS[run.status];
          return (
            <button
              key={run.runId}
              type="button"
              className={styles.column}
              aria-pressed={run === selected}
              onClick={() => onSelect(run.runId)}
              aria-label={`${weekName(run.week)}: ${status.label}, ${run.items.done} of ${count(run.items.total, "report")} read`}
            >
              <Stack run={run} unit={unit} rows={rows} active={run === selected} />
              <span className={styles.week}>
                <Icon name={status.icon} size={16} />
                {weekShort(run.week)}
              </span>
              <span className={`${styles.total} numbers`}>
                {run.status === "running"
                  ? `${run.items.done} of ${run.items.total}`
                  : number(run.items.total)}
              </span>
            </button>
          );
        })}
      </div>
    </Panel>
  );
}

function Stack({ run, unit, rows, active }: { run: Run; unit: number; rows: number; active: boolean }) {
  const { total, done, failed } = run.items;
  const dots = Math.max(1, Math.ceil(total / unit));
  const read = Math.round(done / unit);
  const lost = Math.round(failed / unit);
  return (
    <svg viewBox={`0 0 ${PER_ROW * PITCH} ${rows * PITCH}`} className={styles.stack} aria-hidden="true">
      {Array.from({ length: dots }, (_, index) => {
        const isRead = index < read;
        const isLost = !isRead && index < read + lost;
        return (
          <circle
            key={index}
            cx={(index % PER_ROW) * PITCH + PITCH / 2}
            cy={(rows - 1 - Math.floor(index / PER_ROW)) * PITCH + PITCH / 2}
            r={isRead || isLost ? DOT : DOT - 0.75}
            fill={isRead ? `url(#${active ? "ball" : "ball-quiet"})` : isLost ? "url(#ball-hot)" : undefined}
            className={isRead || isLost ? styles.dot : styles.waiting}
            data-next={run.status === "running" && index === read ? "" : undefined}
            style={{ animationDelay: `${Math.floor(index / PER_ROW) * 35}ms` }}
          />
        );
      })}
    </svg>
  );
}
