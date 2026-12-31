import { weekName } from "./format";
import type { ApprovalsFile, Decision, EvalsFile, JobStatus, RadarFile, RunsFile } from "./types";

/**
 * All data loading lives in this file.
 *
 * By default the dashboard reads the JSON files in ../../samples. To use the real pipeline, start its
 * API (`npm run serve` in the project root) and set one line in dashboard/.env.local:
 *
 *   NEXT_PUBLIC_API_URL=http://127.0.0.1:8787/api
 */
const API_URL = process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") || null;

/** False while the dashboard shows the sample files. */
export const isLive = API_URL !== null;

export interface Api {
  runs(): Promise<RunsFile>;
  /** One week's themes; the latest processed week when none is given. */
  radar(week?: string): Promise<RadarFile>;
  approvals(): Promise<ApprovalsFile>;
  evals(): Promise<EvalsFile>;
  /** What the pipeline is doing right now. */
  job(): Promise<JobStatus>;
  decide(draftId: string, decision: Decision): Promise<void>;
  /** Starts a run in the background; `live` reads the real sources instead of the bundled demo week. */
  startRun(live: boolean): Promise<void>;
  /** Continues a failed run in the background. */
  resumeRun(runId: string): Promise<void>;
  runEvals(): Promise<void>;
}

/** A failure with a message that is written for people and can be shown as is. */
export class ApiError extends Error {
  override readonly name = "ApiError";
  constructor(
    message: string,
    readonly code: string,
  ) {
    super(message);
  }
}

export const api: Api = API_URL ? httpApi(API_URL) : sampleApi();

/**
 * An API started with API_TOKEN answers 401 until requests carry that token. It is asked for once, at
 * runtime, and kept for this browser tab only: it is never built into the page.
 */
const TOKEN_KEY = "feedback-to-ship:api-token";

function storedToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function storeToken(token: string | null): void {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_KEY);
    }
  } catch {
    // Storage can be blocked; the token then lasts until the page is reloaded.
  }
}

function httpApi(base: string): Api {
  let token: string | null = null;
  let tokenLoaded = false;
  // Several requests can be refused at once; they share one question.
  let asking: Promise<string | null> | null = null;

  const currentToken = (): string | null => {
    if (!tokenLoaded) {
      tokenLoaded = true;
      token = storedToken();
    }
    return token;
  };
  const askForToken = (): Promise<string | null> => {
    asking ??= Promise.resolve()
      .then(() =>
        typeof window === "undefined"
          ? null
          : window.prompt("This API needs its access token (API_TOKEN in the backend's .env).")?.trim() || null,
      )
      .finally(() => {
        asking = null;
      });
    return asking;
  };

  async function send(path: string, body: object | undefined, auth: string | null): Promise<Response> {
    const headers: Record<string, string> = {};
    if (body) {
      headers["content-type"] = "application/json";
    }
    if (auth) {
      headers.authorization = `Bearer ${auth}`;
    }
    try {
      return await fetch(base + path, {
        method: body ? "POST" : "GET",
        headers,
        body: body && JSON.stringify(body),
      });
    } catch {
      throw new ApiError(
        `Can't reach the API at ${base}. Start it with "npm run serve" in the project root, then try again.`,
        "unreachable",
      );
    }
  }

  async function request<T>(path: string, body?: object): Promise<T> {
    const sentWith = currentToken();
    let response = await send(path, body, sentWith);
    if (response.status === 401) {
      // Another request may already have got a new token; otherwise ask once, then retry once.
      const next = token && token !== sentWith ? token : await askForToken();
      if (next) {
        token = next;
        storeToken(next);
        response = await send(path, body, next);
      }
      if (response.status === 401) {
        // Forget the token only if it is still the one that failed: another request may have stored
        // a corrected one meanwhile.
        if (token === (next ?? sentWith)) {
          token = null;
          storeToken(null);
        }
        throw new ApiError(
          "This API needs a valid access token (API_TOKEN in the backend's .env). Try again to enter it.",
          "unauthorized",
        );
      }
    }
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new ApiError(
        data?.error ?? `The API answered with HTTP ${response.status}.`,
        data?.code ?? "http_error",
      );
    }
    return data as T;
  }

  return {
    runs: () => request("/runs"),
    radar: (week) => request(week ? `/radar?week=${encodeURIComponent(week)}` : "/radar"),
    approvals: () => request("/approvals"),
    evals: () => request("/evals"),
    job: () => request("/jobs/current"),
    decide: (draftId, decision) => request(`/approvals/${encodeURIComponent(draftId)}`, decision),
    startRun: (live) => request("/run", { live }),
    resumeRun: (runId) => request("/resume", { runId }),
    runEvals: () => request("/evals", {}),
  };
}

/** Serves ../../samples. Decisions are kept in memory only, so a page refresh brings the samples back. */
function sampleApi(): Api {
  interface Samples {
    runs: RunsFile;
    radar: RadarFile;
    approvals: ApprovalsFile;
    evals: EvalsFile;
  }
  let loaded: Promise<Samples> | null = null;

  const load = (): Promise<Samples> => {
    // A failed load is not kept, so the next call tries again.
    loaded ??= Promise.all([
      import("../../samples/runs.json"),
      import("../../samples/radar.json"),
      import("../../samples/approvals.json"),
      import("../../samples/evals.json"),
    ]).then(
      ([runs, radar, approvals, evals]) =>
        structuredClone({
          runs: runs.default,
          radar: radar.default,
          approvals: approvals.default,
          evals: evals.default,
        }) as Samples,
      (error: unknown) => {
        loaded = null;
        throw error;
      },
    );
    return loaded;
  };
  const needsApi = async (): Promise<never> => {
    throw new ApiError("This needs the pipeline's API. The README shows how to connect it.", "samples");
  };

  return {
    // Copies, so a later decision never changes data that is already on screen.
    runs: async () => structuredClone((await load()).runs),
    radar: async (week) => {
      const { radar } = await load();
      if (week && week !== radar.week) {
        throw new ApiError(
          `The samples only have the themes of ${weekName(radar.week).toLowerCase()}.`,
          "samples",
        );
      }
      return structuredClone(radar);
    },
    approvals: async () => structuredClone((await load()).approvals),
    evals: async () => structuredClone((await load()).evals),
    job: async () => ({ busy: false, current: null, last: null }),

    async decide(draftId, decision) {
      const { approvals, runs } = await load();
      const draft = approvals.drafts.find((item) => item.draftId === draftId);
      if (draft?.status !== "PENDING") {
        throw new ApiError("This ticket was already decided.", "conflict");
      }
      const now = new Date().toISOString();
      draft.status = decision.decision === "approve" ? "APPROVED" : "REJECTED";
      draft.decidedAt = now;
      draft.decidedBy = "dashboard";
      if (decision.decision === "approve" && decision.editedBody) {
        draft.bodyMarkdown = decision.editedBody;
      }
      // The pipeline finishes a paused run once its last draft is decided.
      const run = runs.runs.find((item) => item.runId === draft.runId);
      if (run?.status === "paused") {
        run.waitingOn = run.waitingOn.filter((id) => id !== draftId);
        if (run.waitingOn.length === 0) {
          run.status = "completed";
          run.finishedAt = now;
        }
      }
    },
    startRun: needsApi,
    resumeRun: needsApi,
    runEvals: needsApi,
  };
}
