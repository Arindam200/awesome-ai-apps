"use client";

import { fmtDateTime, fmtUsd } from "@/lib/format";
import { activityDays, isSchedule, RESULT_LABEL, runsOf, summarize } from "@/lib/stats";
import type { Routine, Run } from "@/lib/types";
import { ActivityBars, DayCount } from "./ActivityBars";
import { Icon } from "./Icon";
import { RESULT_ICON } from "./result";

interface Props {
  routines: Routine[];
  runs: Run[];
  endIso: string;
  pending: string | null;
  onRunNow: (routine: Routine) => void;
  onOpenRun: (run: Run) => void;
}

function nextRun(routine: Routine): string {
  if (!routine.enabled) return "Paused";
  if (routine.next_run_at) return fmtDateTime(routine.next_run_at);
  return isSchedule(routine.trigger.type) ? "Not scheduled" : "When the event happens";
}

export function Routines({ routines, runs, endIso, pending, onRunNow, onOpenRun }: Props) {
  return (
    <section className="panel" aria-label="Routines">
      <div className="panel-head">
        <h2><Icon name="tasks" />Routines</h2>
        <span className="muted">Activity, last <DayCount /> days</span>
      </div>
      {routines.length === 0 && <p className="empty muted">No routines found in routines.json.</p>}
      {routines.map((routine) => {
        const own = runsOf(runs, routine.name);
        const last = own[0];
        const stats = summarize(own);
        const busy = pending === routine.name;
        return (
          <div className="routine" key={routine.name}>
            <div className="routine-head">
              <Icon name={last ? RESULT_ICON[last.result] : "info"} className="sicon" />
              <h3 className="routine-name">{routine.title}</h3>
              <span className="chip" title={routine.trigger.value}>
                <Icon name={isSchedule(routine.trigger.type) ? "clock" : "zap"} />
                {routine.trigger.label ?? routine.trigger.value}
              </span>
              {!routine.enabled && <span className="chip chip-yellow">Paused</span>}
              <button
                type="button"
                className="btn btn-small run-btn"
                data-state={busy ? "pending" : "idle"}
                disabled={busy || !routine.enabled}
                onClick={() => onRunNow(routine)}
              >
                <Icon name="play" />
                <span className="spinner" aria-hidden="true" />
                {busy ? "Starting…" : "Run now"}
              </button>
            </div>
            {routine.description && <p className="routine-desc">{routine.description}</p>}
            <ActivityBars days={activityDays(own, endIso)} small />
            <div className="facts-row">
              <div>
                Last result
                {last ? (
                  <button type="button" className="linkish" onClick={() => onOpenRun(last)}>
                    {RESULT_LABEL[last.result]} · {fmtDateTime(last.started_at)}
                  </button>
                ) : (
                  <b>No runs yet</b>
                )}
              </div>
              <div>Next run<b>{nextRun(routine)}</b></div>
              <div>Runs<b>{stats.total}{stats.total > 0 && ` · ${stats.acted} acted`}</b></div>
              <div>Cost<b>{fmtUsd(stats.cost)}</b></div>
            </div>
          </div>
        );
      })}
    </section>
  );
}
