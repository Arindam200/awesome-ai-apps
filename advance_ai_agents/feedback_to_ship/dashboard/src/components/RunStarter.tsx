"use client";

import { useRef, useState } from "react";
import { isLive } from "@/api";
import { errorMessage, useStore } from "./DataProvider";
import styles from "./RunStarter.module.css";

/** Starts a run on real or bundled feedback. Needs the API; the sample files can't run anything. */
export function RunStarter({ primary = false }: { primary?: boolean }) {
  const { startRun, job, jobError } = useStore();
  const [error, setError] = useState<string | null>(null);
  const menu = useRef<HTMLDivElement>(null);

  const start = async (live: boolean) => {
    menu.current?.hidePopover();
    setError(null);
    try {
      await startRun(live);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  };

  const problem = error ?? jobError;
  return (
    <>
      <button
        type="button"
        className={`button ${primary ? "primary" : ""} ${styles.trigger}`}
        popoverTarget="start-run"
        disabled={job !== null}
      >
        {job ? "Running…" : "Start a run"}
      </button>
      <div id="start-run" popover="auto" ref={menu} className={styles.menu}>
        <button type="button" onClick={() => void start(true)}>
          <strong>Real feedback</strong>
          <span>Last week's GitHub issues, Discord messages and emails</span>
        </button>
        <button type="button" onClick={() => void start(false)}>
          <strong>Demo feedback</strong>
          <span>The bundled example week, no accounts needed</span>
        </button>
      </div>
      {problem && (
        <p className={isLive ? "error" : "notice"} role="alert">
          {problem}
        </p>
      )}
    </>
  );
}
