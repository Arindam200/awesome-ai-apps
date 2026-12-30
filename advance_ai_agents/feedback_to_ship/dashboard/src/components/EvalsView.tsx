"use client";

import { useState } from "react";
import { isLive } from "@/api";
import { count, isProcessed, percent, usd, weekName } from "@/format";
import type { EvalCheck, EvalsFile } from "@/types";
import { errorMessage, useStore } from "./DataProvider";
import styles from "./EvalsView.module.css";
import { FutureAgiMark, FutureAgiWordmark } from "./FutureAgi";
import { Icon } from "./Icon";
import { Banner, Panel } from "./Panel";
import { RunStarter } from "./RunStarter";
import { EvalsSkeleton } from "./Skeleton";
import { Loaded } from "./States";

export function EvalsView() {
  const { evals } = useStore();
  return (
    <Loaded resource={evals} skeleton={<EvalsSkeleton />}>
      {(data) => <Scorecard evals={data} />}
    </Loaded>
  );
}

function Scorecard({ evals }: { evals: EvalsFile }) {
  const { runs, week, setWeek } = useStore();
  const [hovered, setHovered] = useState<string | null>(null);
  if (evals.checks.length > 0 && evals.week && week && week !== evals.week) {
    const checked = evals.week;
    return (
      <Banner
        icon="evals"
        title={`No scores for ${weekName(week).toLowerCase()}`}
        actions={
          <button
            type="button"
            className="button"
            onClick={() => setWeek(checked === runs.data?.runs[0]?.week ? null : checked)}
          >
            See {weekName(checked).toLowerCase()}
          </button>
        }
      >
        The checks only look at the newest week that was read.
      </Banner>
    );
  }
  if (evals.checks.length === 0) {
    const hasRun = runs.data?.runs.some(isProcessed);
    return (
      <Banner
        icon="evals"
        title="Not checked yet"
        actions={hasRun ? <CheckAgain label="Run the checks" primary /> : <RunStarter primary />}
      >
        The checks compare what the AI made of a week with the right answers, so you know how far to trust it.
        {!hasRun && " They need a run first."}
      </Banner>
    );
  }
  // What needs attention first: failed checks, then the lowest scores.
  const checks = [...evals.checks].sort((a, b) => Number(a.passed) - Number(b.passed) || a.score - b.score);
  const passed = checks.filter((check) => check.passed).length;
  return (
    <div className="page">
      <Banner
        tone={passed === checks.length ? "good" : "hot"}
        icon={passed === checks.length ? "ok" : "failed"}
        title={
          passed === checks.length ? "Every check passed" : `${count(checks.length - passed, "check")} failed`
        }
        actions={<CheckAgain label="Check again" />}
      >
        What the AI made of {evals.week ? weekName(evals.week).toLowerCase() : "the last run"}, compared with
        the right answers.
        {evals.costPer100Items !== null && ` It costs about ${usd(evals.costPer100Items)} per 100 reports.`}
      </Banner>
      <Ring checks={checks} passed={passed} hovered={hovered} onHover={setHovered} />
      <Panel icon="checks" title="Checks" aside="Lowest score first" className="left">
        <ul className={`rows ${styles.checks}`}>
          {checks.map((check) => (
            <li
              key={check.id}
              className="row"
              data-hovered={hovered === check.id ? "" : undefined}
              onPointerEnter={() => setHovered(check.id)}
              onPointerLeave={() => setHovered(null)}
            >
              <Icon name={check.passed ? "ok" : "failed"} />
              <div>
                <h3 className="row-title">
                  {check.label}
                  <span className="visually-hidden">{check.passed ? ", passed" : ", failed"}</span>
                </h3>
                <p className="row-note">{check.details}</p>
                {check.method === "future-agi" && (
                  <p className={`row-note ${styles.grader}`}>
                    Graded by <FutureAgiMark size={13} />
                    <FutureAgiWordmark height={10} />
                    <span className="visually-hidden">Future AGI</span>
                  </p>
                )}
              </div>
              <p className={`${styles.score} numbers`}>{percent(check.score)}</p>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}

function CheckAgain({ label, primary = false }: { label: string; primary?: boolean }) {
  const { runEvals, job } = useStore();
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const check = async () => {
    setChecking(true);
    setError(null);
    try {
      await runEvals();
    } catch (failure) {
      setError(errorMessage(failure));
    }
    setChecking(false);
  };
  return (
    <>
      <button
        type="button"
        className={`button ${primary ? "primary" : ""}`}
        onClick={() => void check()}
        disabled={checking || job !== null}
      >
        {checking ? "Checking…" : label}
      </button>
      {error && (
        <p className={isLive ? "error" : "notice"} role="alert">
          {error}
        </p>
      )}
    </>
  );
}

// ---------- The picture: a ring with one dot per percent of every score ----------

const BOX = 400;
const ROWS = 5;
const COLUMNS = 20;
const INNER = 142;
const ROW_GAP = 11;

function Ring({
  checks,
  passed,
  hovered,
  onHover,
}: {
  checks: readonly EvalCheck[];
  passed: number;
  hovered: string | null;
  onHover(id: string | null): void;
}) {
  const share = 360 / checks.length;
  const step = (share - Math.min(6, share * 0.2)) / COLUMNS;
  const dot = Math.min(3.1, (INNER * step * Math.PI) / 180 / 2.4);
  const focused = checks.find((check) => check.id === hovered);
  return (
    <Panel icon="scores" title="Scores" foot="Each dot is one percent of a check's score." className="right">
      <div className={styles.stage}>
        <figure
          className={styles.ring}
          role="img"
          aria-label={`${passed} of ${count(checks.length, "check")} passed. The list on this page has every score.`}
        >
          <svg viewBox={`0 0 ${BOX} ${BOX}`} data-focus={focused ? "" : undefined} aria-hidden="true">
            {checks.map((check, index) => (
              <g
                key={check.id}
                className={styles.arc}
                data-focused={focused === check ? "" : undefined}
                style={{ animationDelay: `${index * 45}ms` }}
                onPointerEnter={() => onHover(check.id)}
                onPointerLeave={() => onHover(null)}
              >
                {Array.from({ length: ROWS * COLUMNS }, (_, point) => {
                  const angle = ((index * share + (Math.floor(point / ROWS) + 0.5) * step) * Math.PI) / 180;
                  const radius = INNER + (point % ROWS) * ROW_GAP;
                  // Rounded down, so anything short of a perfect score shows a gap.
                  const scored = point < Math.floor(check.score * 100 + 1e-6);
                  return (
                    <circle
                      key={point}
                      cx={(BOX / 2 + Math.sin(angle) * radius).toFixed(2)}
                      cy={(BOX / 2 - Math.cos(angle) * radius).toFixed(2)}
                      r={dot}
                      className={scored ? undefined : styles.missed}
                      fill={scored ? `url(#${check.passed ? "ball" : "ball-hot"})` : undefined}
                    />
                  );
                })}
              </g>
            ))}
          </svg>
          <div className={styles.middle}>
            <strong className="numbers">
              {focused ? percent(focused.score) : `${passed}/${checks.length}`}
            </strong>
            <span>{focused ? focused.label : "checks passed"}</span>
          </div>
        </figure>
      </div>
    </Panel>
  );
}
