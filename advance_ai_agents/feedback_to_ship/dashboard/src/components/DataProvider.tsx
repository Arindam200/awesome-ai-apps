"use client";

import { createContext, type ReactNode, use, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api, isLive } from "@/api";
import type { ApprovalsFile, Decision, EvalsFile, RadarFile, RunsFile } from "@/types";

const POLL_MS = 2_500;

export interface Resource<T> {
  /** Null until the first successful load; kept when a later refresh fails. */
  readonly data: T | null;
  readonly error: ApiError | null;
}

/** Still waiting for the first answer. */
export const isPending = ({ data, error }: Resource<unknown>) => data === null && error === null;

interface Store {
  readonly runs: Resource<RunsFile>;
  readonly radar: Resource<RadarFile>;
  readonly approvals: Resource<ApprovalsFile>;
  readonly evals: Resource<EvalsFile>;
  /** The week shown on the radar; null means the latest. */
  readonly week: string | null;
  setWeek(week: string | null): void;
  /** What the pipeline is busy with in the background ("run", "resume"…), or null. */
  readonly job: string | null;
  /** Why the last background job failed. */
  readonly jobError: string | null;
  reload(): Promise<void>;
  /** These throw an ApiError whose message can be shown as is. */
  decide(draftId: string, decision: Decision): Promise<void>;
  startRun(live: boolean): Promise<void>;
  resumeRun(runId: string): Promise<void>;
  runEvals(): Promise<void>;
}

const StoreContext = createContext<Store | null>(null);

export function useStore(): Store {
  const store = use(StoreContext);
  if (!store) {
    throw new Error("useStore needs a DataProvider above it");
  }
  return store;
}

export const errorMessage = (error: unknown): string =>
  error instanceof Error ? error.message : "Something went wrong.";

function useResource<T>(load: () => Promise<T>): [Resource<T>, () => Promise<void>] {
  const [resource, setResource] = useState<Resource<T>>({ data: null, error: null });
  const latest = useRef(0);
  const refresh = useCallback(async () => {
    const request = ++latest.current;
    let next: (old: Resource<T>) => Resource<T>;
    try {
      const data = await load();
      next = () => ({ data, error: null });
    } catch (error) {
      const failure = error instanceof ApiError ? error : new ApiError(errorMessage(error), "unknown");
      next = (old) => ({ data: old.data, error: failure });
    }
    // A slow, older answer must not replace a newer one.
    if (request === latest.current) {
      setResource(next);
    }
  }, [load]);
  return [resource, refresh];
}

export function DataProvider({ children }: { children: ReactNode }) {
  const [week, setWeek] = useState<string | null>(null);
  const [runs, refreshRuns] = useResource(api.runs);
  const [radar, refreshRadar] = useResource(useCallback(() => api.radar(week ?? undefined), [week]));
  const [approvals, refreshApprovals] = useResource(api.approvals);
  const [evals, refreshEvals] = useResource(api.evals);
  const [job, setJob] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    await Promise.all([refreshRuns(), refreshRadar(), refreshApprovals(), refreshEvals()]);
  }, [refreshRuns, refreshRadar, refreshApprovals, refreshEvals]);

  // First load, and again whenever another week is picked.
  useEffect(() => {
    void refreshRadar();
  }, [refreshRadar]);
  useEffect(() => {
    void refreshRuns();
    void refreshApprovals();
    void refreshEvals();
  }, [refreshRuns, refreshApprovals, refreshEvals]);

  // The schedule or the CLI may have done something while this tab was in the background.
  useEffect(() => {
    if (!isLive) {
      return;
    }
    const check = async () => {
      const status = await api.job().catch(() => null);
      setJob(status?.current?.kind ?? null);
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") {
        void reload();
        void check();
      }
    };
    void check();
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [reload]);

  // Follow a background job until it ends.
  useEffect(() => {
    if (!job) {
      return;
    }
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const poll = async () => {
      try {
        const status = await api.job();
        if (stopped) {
          return;
        }
        if (status.busy) {
          await refreshRuns();
          if (!stopped) {
            timer = setTimeout(poll, POLL_MS);
          }
          return;
        }
        setJobError(status.last && !status.last.ok ? status.last.error : null);
      } catch (error) {
        if (stopped) {
          return;
        }
        setJobError(errorMessage(error));
      }
      await reload();
      setJob(null);
    };
    timer = setTimeout(poll, 600);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [job, refreshRuns, reload]);

  const decide = useCallback(
    async (draftId: string, decision: Decision) => {
      try {
        await api.decide(draftId, decision);
      } finally {
        // Also after a failure: someone else may have decided, or publishing may have failed half-way.
        await Promise.all([refreshApprovals(), refreshRuns(), refreshRadar()]);
      }
    },
    [refreshApprovals, refreshRuns, refreshRadar],
  );
  const startRun = useCallback(async (live: boolean) => {
    setJobError(null);
    await api.startRun(live);
    setJob("run");
  }, []);
  const resumeRun = useCallback(async (runId: string) => {
    setJobError(null);
    await api.resumeRun(runId);
    setJob("resume");
  }, []);
  const runEvals = useCallback(async () => {
    await api.runEvals();
    await refreshEvals();
  }, [refreshEvals]);

  const store = useMemo<Store>(
    () => ({
      runs,
      radar,
      approvals,
      evals,
      week,
      setWeek,
      job,
      jobError,
      reload,
      decide,
      startRun,
      resumeRun,
      runEvals,
    }),
    [runs, radar, approvals, evals, week, job, jobError, reload, decide, startRun, resumeRun, runEvals],
  );
  return <StoreContext value={store}>{children}</StoreContext>;
}
