"use client";

import { fmtDate, fmtDuration, fmtTime, fmtUsd, fmtWeekdayDate, plural, safeUrl } from "@/lib/format";
import { costParts, describeTrigger, summarize } from "@/lib/stats";
import type { Prices, Result, Routine, Run, RunOutput } from "@/lib/types";
import { ArrowUpRight, ChevronRight, CircleDot, GitPullRequest, Link2, MessageSquare, Workflow, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { Icon } from "./Icon";
import { ResultChip } from "./result";

export type ResultFilter = Result | "all";

interface Props {
  runs: Run[];
  routines: Routine[];
  prices: Prices | null;
  model: string;
  result: ResultFilter;
  routine: string | null;
  openIds: string[];
  onResult: (r: ResultFilter) => void;
  onRoutine: (name: string | null) => void;
  onToggle: (id: string) => void;
}

const TABS: { value: ResultFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "acted", label: "Acted" },
  { value: "quiet", label: "Quiet" },
  { value: "failed", label: "Failed" },
];

const OUTPUT_KIND: Record<string, { label: string; icon: LucideIcon }> = {
  issue: { label: "Issue", icon: CircleDot },
  issue_comment: { label: "Issue comment", icon: MessageSquare },
  pr_comment: { label: "PR comment", icon: MessageSquare },
  pull_request: { label: "Pull request", icon: GitPullRequest },
};

export const runDomId = (id: string) => `run-${id}`;

export function RunsPanel(props: Props) {
  const { runs, routines, result, routine, openIds } = props;
  // Runs whose details have been opened at least once.
  const [seen, setSeen] = useState<string[]>([]);
  const unseen = openIds.filter((id) => !seen.includes(id));
  if (unseen.length > 0) setSeen([...seen, ...unseen]);
  const titles = new Map(routines.map((r) => [r.name, r]));
  const inRoutine = routine ? runs.filter((r) => r.routine === routine) : runs;
  const counts = summarize(inRoutine);
  const shown = result === "all" ? inRoutine : inRoutine.filter((r) => r.result === result);

  return (
    <section className="panel" id="runs" aria-label="All runs">
      <div className="panel-head">
        <h2><Icon name="history" />All runs</h2>
        <span className="muted">Newest first · times in UTC</span>
      </div>

      <div className="toolbar">
        <div className="seg" role="group" aria-label="Filter by result">
          {TABS.map((tab) => {
            const n = tab.value === "all" ? counts.total : counts[tab.value];
            return (
              <button key={tab.value} type="button" className="seg-item" aria-pressed={result === tab.value} onClick={() => props.onResult(tab.value)}>
                {tab.label}
                <span className={`tab-badge${tab.value === "failed" && n > 0 ? " bad" : ""}`}>{n}</span>
              </button>
            );
          })}
        </div>
        <div className="mchips" role="group" aria-label="Filter by routine">
          {routines.map((r) => (
            <button key={r.name} type="button" className="mchip" aria-pressed={routine === r.name} onClick={() => props.onRoutine(routine === r.name ? null : r.name)}>
              {r.title}
            </button>
          ))}
        </div>
      </div>

      {shown.length === 0 ? (
        <p className="empty muted">{runs.length === 0 ? "No runs recorded yet." : "No runs match these filters."}</p>
      ) : (
        <>
          <div className="runs-cols" aria-hidden="true">
            <span>Time</span><span>Routine</span><span>Summary</span><span>Cost</span><span>Result</span><span />
          </div>
          <ul className="runs">
            {shown.map((run) => {
              const open = openIds.includes(run.id);
              return (
                <li key={run.id} id={runDomId(run.id)} className={`run${open ? " open" : ""}`}>
                  <button type="button" className="run-row" aria-expanded={open} onClick={() => props.onToggle(run.id)}>
                    <span className="run-time mono">{fmtDate(run.started_at)} {fmtTime(run.started_at)}</span>
                    <span className="run-routine">{titles.get(run.routine)?.title ?? run.routine}</span>
                    <span className="run-summary">{run.summary || "No summary"}</span>
                    <span className="run-cost mono">{fmtUsd(run.cost_usd)}</span>
                    <ResultChip result={run.result} className="run-result" />
                    <ChevronRight className="row-chev" size={16} strokeWidth={1.75} aria-hidden="true" />
                  </button>
                  {/* Stays mounted once opened so closing can animate too; `inert` keeps it out of reach while shut. */}
                  {seen.includes(run.id) && (
                    <div className="detail-wrap" inert={!open}>
                      <div className="detail-clip">
                        <RunDetail run={run} routine={titles.get(run.routine)} prices={props.prices} model={props.model} />
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}

function RunDetail({ run, routine, prices, model }: { run: Run; routine?: Routine; prices: Prices | null; model: string }) {
  const parts = costParts(run.tokens, prices ?? { input: 0, cached_input: 0, output: 0 });
  const partsTotal = parts.reduce((n, p) => n + p.cost, 0);
  const workflowUrl = safeUrl(run.actions_run_url);

  return (
    <div className="detail">
      {run.error && (
        <div className="error-box" role="alert">
          <Icon name="down" />
          <div><b>Error</b>{run.error}</div>
        </div>
      )}

      {(run.summary || run.details) && (
        <section>
          <h4 className="d-title">What it did</h4>
          {run.summary && <p className="detail-text detail-lead">{run.summary}</p>}
          {run.details && <p className="detail-text">{run.details}</p>}
        </section>
      )}

      <section>
        <h4 className="d-title">Created on GitHub</h4>
        {run.outputs.length > 0 ? (
          <ul className="outputs">
            {run.outputs.map((output, i) => <OutputRow key={i} output={output} />)}
          </ul>
        ) : (
          <p className="muted">
            {run.result === "failed" ? "Nothing. The run stopped before making any change." : "Nothing. There was nothing worth posting."}
          </p>
        )}
      </section>

      <div className="d-grid">
        <section className="d-card">
          <h4 className="d-title">Tokens and cost</h4>
          {partsTotal > 0 && (
            <div className="wf-bar" aria-hidden="true">
              {parts.filter((p) => p.cost > 0).map((p) => (
                <i key={p.key} className={`lvl-${p.key}`} style={{ width: `${(p.cost / partsTotal) * 100}%` }} />
              ))}
            </div>
          )}
          <table className="d-table">
            <tbody>
              {parts.map((p) => (
                <tr key={p.key}>
                  <th scope="row"><i className={`swatch lvl-${p.key}`} aria-hidden="true" />{p.label}</th>
                  <td>{plural(p.tokens, "token")}</td>
                  <td>{prices ? fmtUsd(p.cost) : ""}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">Total</th>
                <td>{plural(run.tokens.input + run.tokens.output, "token")}</td>
                <td>{fmtUsd(run.cost_usd)}</td>
              </tr>
            </tfoot>
          </table>
        </section>

        <section className="d-card">
          <h4 className="d-title">Run info</h4>
          <dl className="facts">
            <dt>Triggered by</dt>
            <dd>
              {describeTrigger(run, routine)}
              {run.trigger.value && <span className="mono muted fact-sub">{run.trigger.value}</span>}
            </dd>
            <dt>Started</dt>
            <dd>{fmtWeekdayDate(run.started_at)}, {fmtTime(run.started_at)} UTC</dd>
            <dt>Duration</dt>
            <dd>{fmtDuration(run.duration_s)}</dd>
            {(run.model || model) && (<><dt>Model</dt><dd>{run.model || model}</dd></>)}
            <dt>Run ID</dt>
            <dd className="mono">{run.id}</dd>
          </dl>
        </section>
      </div>

      {workflowUrl && (
        <div className="detail-actions">
          <a className="btn" href={workflowUrl} target="_blank" rel="noopener noreferrer">
            <Workflow className="line-ic" size={15} strokeWidth={1.75} aria-hidden="true" />
            Open workflow run on GitHub
            <ArrowUpRight className="line-ic ext" size={15} strokeWidth={1.75} aria-hidden="true" />
          </a>
        </div>
      )}
    </div>
  );
}

function OutputRow({ output }: { output: RunOutput }) {
  const kind = OUTPUT_KIND[output.kind] ?? { label: output.kind || "Link", icon: Link2 };
  const url = safeUrl(output.url);
  const body = (
    <>
      <span className="output-ic" aria-hidden="true"><kind.icon size={15} strokeWidth={1.75} /></span>
      <span className="output-main">
        <span className="output-title">{output.title}</span>
        <span className="output-kind">{kind.label}</span>
      </span>
      {url && <ArrowUpRight className="line-ic ext" size={16} strokeWidth={1.75} aria-hidden="true" />}
    </>
  );
  return (
    <li>
      {url ? (
        <a className="output" href={url} target="_blank" rel="noopener noreferrer">{body}</a>
      ) : (
        <span className="output">{body}</span>
      )}
    </li>
  );
}
