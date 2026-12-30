// Loads a repo's live run records from its `proactive-log` branch, straight from the browser.
// The token (optional for public repos) is sent only to api.github.com, never to this app's server.
//
// Requests:
// - Without a token: one API request lists the files; routines.json and the run files come from
//   raw.githubusercontent.com, which doesn't count against the API's 60-requests-an-hour limit.
// - With a token (needed for private repos): everything through the API (5,000 requests an hour).
// If a limit is hit part-way, the runs already loaded are kept and the rest are reported as omitted.

import { buildDashboardData, type RawRun } from "./parse";
import type { DashboardData } from "./types";

const BRANCH = "proactive-log";
const API = "https://api.github.com";
const RAW = "https://raw.githubusercontent.com";
/** Newest run files to load. */
export const MAX_RUNS = 300;
const PARALLEL = 8;

export class GitHubError extends Error {}
class RateLimited extends Error {}
class NotFound extends Error {}

export const REPO_RE = /^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+$/;

export interface LoadResult {
  data: DashboardData;
  /** Older runs beyond MAX_RUNS, not loaded. */
  truncated: number;
  /** Runs that couldn't be loaded because a rate limit was hit part-way. */
  omitted: number;
}

function apiHeaders(token: string, raw: boolean): Record<string, string> {
  const headers: Record<string, string> = {
    Accept: raw ? "application/vnd.github.raw+json" : "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

async function request(url: string, headers: Record<string, string> = {}): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(url, { headers, cache: "no-store" });
  } catch {
    throw new GitHubError("Couldn't reach GitHub. Check your connection and try again.");
  }
  if (res.ok) return res;
  if (res.status === 401) throw new GitHubError("GitHub rejected the token. Check that it's correct and not expired.");
  if (res.status === 429 || (res.status === 403 && res.headers.get("x-ratelimit-remaining") === "0")) {
    throw new RateLimited();
  }
  if (res.status === 404 || res.status === 403) throw new NotFound();
  throw new GitHubError(`GitHub returned an error (${res.status}). Try again in a moment.`);
}

export async function loadFromGitHub(repo: string, token: string): Promise<LoadResult> {
  if (!REPO_RE.test(repo)) throw new GitHubError("Enter the repo as owner/name, for example octocat/hello-world.");
  const base = `${API}/repos/${repo}`;
  const getFile = (path: string): Promise<Response> =>
    token
      ? request(`${base}/contents/${path}?ref=${BRANCH}`, apiHeaders(token, true))
      : request(`${RAW}/${repo}/${BRANCH}/${path}`);

  const notFound = new GitHubError(
    `No run records found in ${repo}. Either the repo doesn't exist or is private (add a token with read access), ` +
      `or the agent hasn't run there yet: records appear on the "${BRANCH}" branch after the first run.`,
  );
  const rateLimited = new GitHubError(
    token
      ? "GitHub's rate limit for this token is used up. Try again in a while."
      : "GitHub's rate limit without a token is used up (60 requests an hour). Add a token and try again.",
  );

  // One request lists every file on the branch (names only), newest run first.
  let tree: { tree?: { path: string; type: string }[] };
  let routines: unknown;
  try {
    tree = await (await request(`${base}/git/trees/${BRANCH}?recursive=1`, apiHeaders(token, false))).json();
    routines = await (await getFile("routines.json")).json();
  } catch (error) {
    if (error instanceof NotFound) throw notFound;
    if (error instanceof RateLimited) throw rateLimited;
    if (error instanceof SyntaxError) throw new GitHubError("routines.json on the proactive-log branch isn't valid JSON.");
    throw error;
  }

  const files = (tree.tree ?? [])
    .filter((t) => t.type === "blob" && /^runs\/[^/]+\.json$/.test(t.path))
    .map((t) => t.path)
    .sort()
    .reverse(); // file names start with the run time, so this is newest first
  const wanted = files.slice(0, MAX_RUNS);

  const rawRuns: RawRun[] = [];
  let omitted = 0;
  for (let i = 0; i < wanted.length; i += PARALLEL) {
    const batch = wanted.slice(i, i + PARALLEL);
    const results = await Promise.all(
      batch.map(async (path): Promise<RawRun | "rate-limited"> => {
        const file = path.slice("runs/".length);
        try {
          return { file, json: await (await getFile(path)).json() };
        } catch (error) {
          if (error instanceof RateLimited) return "rate-limited";
          if (error instanceof GitHubError && !(error instanceof NotFound)) throw error; // bad token, network
          return { file, json: undefined }; // missing or not JSON: listed as skipped
        }
      }),
    );
    const limitedHere = results.filter((r) => r === "rate-limited").length;
    rawRuns.push(...results.filter((r): r is RawRun => r !== "rate-limited"));
    if (limitedHere) {
      // Keep what we have: these and all remaining files are reported as not loaded.
      omitted = limitedHere + (wanted.length - (i + batch.length));
      break;
    }
  }

  if (rawRuns.length === 0 && omitted > 0) throw rateLimited;
  const data = buildDashboardData(routines, rawRuns);
  // Always the repo the user connected: a fork's routines.json can still name the upstream repo,
  // and Run now must never dispatch there.
  data.repo = repo;
  return { data, truncated: files.length - wanted.length, omitted };
}
