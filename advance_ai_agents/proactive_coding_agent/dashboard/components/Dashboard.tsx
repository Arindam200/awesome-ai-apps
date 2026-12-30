"use client";

import { useEffect, useState } from "react";
import { fmtDate, fmtDateTime, fmtTokens, fmtUsd, plural, safeUrl } from "@/lib/format";
import { runNow } from "@/lib/run-now";
import { activityDays, allRoutines, runsOf, summarize } from "@/lib/stats";
import type { DashboardData, Routine, Run } from "@/lib/types";
import { ActivityBars, DayCount } from "./ActivityBars";
import { Icon, type IconName } from "./Icon";
import { Logo } from "./Logo";
import { Routines } from "./Routines";
import { runDomId, RunsPanel, type ResultFilter } from "./RunsPanel";
import { ThemeSwitch } from "./ThemeSwitch";

interface Toast {
  id: number;
  ok: boolean;
  title: string;
  description: string;
  url?: string;
}

export function Dashboard(props: { data: DashboardData; toolbar?: React.ReactNode; live?: boolean; token?: string }) {
  const { data, toolbar, live = false, token } = props;
  const { runs, prices } = data;
  const routines = allRoutines(data.routines, runs);
  const totals = summarize(runs);
  const newest = runs[0];
  const oldest = runs[runs.length - 1];

  const [result, setResult] = useState<ResultFilter>("all");
  const [routine, setRoutine] = useState<string | null>(null);
  // Several runs can be open at once, so opening one never moves the others.
  const [openIds, setOpenIds] = useState<string[]>([]);
  const [scrollTo, setScrollTo] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);

  // Scroll after the list has re-rendered with the new filters.
  useEffect(() => {
    if (!scrollTo) return;
    document.getElementById(scrollTo)?.scrollIntoView({ behavior: "smooth", block: "start" });
    setScrollTo(null);
  }, [scrollTo]);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(timer);
  }, [toast]);

  function showResult(next: ResultFilter) {
    setResult(next);
    setRoutine(null);
    setScrollTo("runs");
  }

  function openRun(run: Run) {
    setResult("all");
    setRoutine(null);
    setOpenIds((ids) => (ids.includes(run.id) ? ids : [...ids, run.id]));
    setScrollTo(runDomId(run.id));
  }

  async function handleRunNow(target: Routine) {
    setPending(target.name);
    try {
      const outcome = await runNow(target, data.repo, token, live);
      setToast({ id: Date.now(), ...outcome });
    } catch (error) {
      setToast({ id: Date.now(), ok: false, title: "Could not start the run", description: error instanceof Error ? error.message : String(error) });
    } finally {
      setPending(null);
    }
  }

  const repoUrl = data.repo ? safeUrl(`https://github.com/${data.repo}`) : null;
  const costRows = routines
    .map((r) => ({ routine: r, stats: summarize(runsOf(runs, r.name)) }))
    .sort((a, b) => b.stats.cost - a.stats.cost);
  const maxCost = Math.max(...costRows.map((row) => row.stats.cost), 0);
  const created = runs.reduce((n, run) => n + run.outputs.length, 0);

  return (
    <div className="page">
      <header className="top">
        <span className="brand"><Logo />Proactive Agent</span>
        <div className="top-actions">
          {data.model && <span className="chip chip-model" title={data.provider}>{data.model}</span>}
          {repoUrl && (
            <a className="chip chip-repo" href={repoUrl} target="_blank" rel="noopener noreferrer">
              <Icon name="code" />{data.repo}
            </a>
          )}
          <ThemeSwitch />
        </div>
      </header>

      {toolbar}

      <Banner routines={routines} runs={runs} />

      {data.skipped.length > 0 && (
        <div className="notice" role="status">
          <Icon name="warn" className="sicon" />
          <span>
            {plural(data.skipped.length, "run file")} could not be read and {data.skipped.length === 1 ? "is" : "are"} not shown:{" "}
            <span className="mono">{data.skipped.join(", ")}</span>
          </span>
        </div>
      )}

      <section className="panel" aria-label="Overview">
        <div className="panel-head">
          <h2><Icon name="chart" />Overview</h2>
          {newest && <span className="muted">{fmtDate(oldest.started_at)} to {fmtDate(newest.started_at)}</span>}
        </div>
        <div className="overview-body">
          <div className="stats">
            <StatButton label="Runs" value={totals.total} sub={plural(routines.length, "routine")} onClick={() => showResult("all")} />
            <StatButton icon="ok" label="Acted" value={totals.acted} sub={`${created} created on GitHub`} onClick={() => showResult("acted")} />
            <StatButton icon="quiet" label="Stayed quiet" value={totals.quiet} sub="Nothing to report" onClick={() => showResult("quiet")} />
            <StatButton icon="down" label="Failed" value={totals.failed} sub={totals.failed ? "See the error" : "No errors"} onClick={() => showResult("failed")} />
            <div className="stat">
              <span className="stat-label"><Icon name="coin" />Total cost</span>
              <strong>{fmtUsd(totals.cost)}</strong>
              <span className="stat-sub">{totals.total ? `${fmtUsd(totals.cost / totals.total)} per run` : "No runs yet"}</span>
            </div>
          </div>
          {newest && (
            <>
              <div className="strip-head">
                <span>Activity, <DayCount /> days to {fmtDate(newest.started_at)}</span>
                <span className="legend">
                  <span><i className="lvl-acted" />Acted</span>
                  <span><i className="lvl-quiet" />Stayed quiet</span>
                  <span><i className="lvl-failed" />Failed</span>
                  <span><i className="lvl-none" />No runs</span>
                </span>
              </div>
              <ActivityBars days={activityDays(runs, newest.started_at)} />
            </>
          )}
        </div>
      </section>

      <Routines
        routines={routines}
        runs={runs}
        endIso={newest?.started_at ?? new Date(0).toISOString()}
        pending={pending}
        onRunNow={handleRunNow}
        onOpenRun={openRun}
      />

      <section className="panel" aria-label="Cost per routine">
        <div className="panel-head">
          <h2><Icon name="coin" />Cost per routine</h2>
          <span className="muted num">{fmtUsd(totals.cost)} total</span>
        </div>
        {costRows.map(({ routine: r, stats }) => (
          <div className="cost-row" key={r.name}>
            <span className="cost-name">{r.title}</span>
            <div className="cost-track" aria-hidden="true">
              {stats.cost > 0 && <span className="cost-fill" style={{ width: `${(stats.cost / maxCost) * 100}%` }} />}
            </div>
            <div className="cost-val">
              <b>{fmtUsd(stats.cost)}</b>
              <span>{stats.total ? `${plural(stats.total, "run")} · ${fmtUsd(stats.cost / stats.total)} each` : "No runs"}</span>
            </div>
          </div>
        ))}
        <div className="panel-foot muted">
          <span>
            {fmtTokens(totals.tokens.input)} input tokens ({fmtTokens(totals.tokens.cached)} cached) · {fmtTokens(totals.tokens.output)} output
          </span>
          {prices && (
            <span className="num">
              Per 1M tokens: input ${prices.input.toFixed(2)} · cached ${prices.cached_input.toFixed(2)} · output ${prices.output.toFixed(2)}
            </span>
          )}
        </div>
      </section>

      <RunsPanel
        runs={runs}
        routines={routines}
        prices={prices}
        model={data.model}
        result={result}
        routine={routine}
        openIds={openIds}
        onResult={setResult}
        onRoutine={setRoutine}
        onToggle={(id) => setOpenIds((ids) => (ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]))}
      />

      <footer className="footer muted">
        <span>{[data.model, data.provider].filter(Boolean).join(" on ")}</span>
        <span>Made by <a href="https://studio1hq.com" target="_blank" rel="noopener noreferrer">Studio1</a></span>
      </footer>

      {toast && (
        <div className="toasts" role="status" aria-live="polite">
          <div className="toast" key={toast.id}>
            <Icon name={toast.ok ? "ok" : "info"} />
            <div className="toast-text">
              <span className="toast-title">{toast.title}</span>
              <span className="toast-desc">{toast.description}</span>
              {toast.url && safeUrl(toast.url) && (
                <a className="toast-link" href={safeUrl(toast.url)!} target="_blank" rel="noopener noreferrer">
                  Watch it in GitHub Actions
                </a>
              )}
            </div>
            <button type="button" className="toast-x" aria-label="Dismiss" onClick={() => setToast(null)}>
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function StatButton(props: { icon?: IconName; label: string; value: number; sub: string; onClick: () => void }) {
  return (
    <button type="button" className="stat stat-btn" onClick={props.onClick} title={`Show ${props.label.toLowerCase()} in the list`}>
      <span className="stat-label">{props.icon && <Icon name={props.icon} />}{props.label}</span>
      <strong>{props.value}</strong>
      <span className="stat-sub">{props.sub}</span>
    </button>
  );
}

/** Headline: is the agent healthy? Judged by each routine's most recent run. */
function Banner({ routines, runs }: { routines: Routine[]; runs: Run[] }) {
  const newest = runs[0];
  if (!newest) {
    return (
      <section className="banner">
        <div className="banner-head"><Icon name="info" className="ic-lg" /><h1>No runs yet</h1></div>
        <p className="banner-sub">Runs show up here after the agent&apos;s first run.</p>
      </section>
    );
  }

  const failing = routines.filter((r) => runsOf(runs, r.name)[0]?.result === "failed");
  const span = `${plural(runs.length, "run")} from ${fmtDate(runs[runs.length - 1].started_at)} to ${fmtDate(newest.started_at)}. Last run ${fmtDateTime(newest.started_at)}.`;

  if (failing.length > 0) {
    const title = failing.length === 1
      ? `${failing[0].title} failed on its last run`
      : `${failing.length} routines failed on their last run`;
    return (
      <section className="banner lvl-yellow" aria-live="polite">
        <div className="banner-head"><Icon name="warn" className="ic-lg" /><h1>{title}</h1></div>
        <p className="banner-sub">{span}</p>
      </section>
    );
  }
  return (
    <section className="banner lvl-green" aria-live="polite">
      <div className="banner-head"><Icon name="ok" className="ic-lg" /><h1>All routines are running normally</h1></div>
      <p className="banner-sub">{span}</p>
    </section>
  );
}
