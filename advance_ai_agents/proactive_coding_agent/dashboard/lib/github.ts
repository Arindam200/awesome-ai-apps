// Loads a repo's live run records from its `proactive-log` branch, straight from the browser.
// The token (optional for public repos) is sent only to api.github.com, never to this app's server.

import { buildDashboardData, type RawRun } from "./parse";
import type { DashboardData } from "./types";

const BRANCH = "proactive-log";
const API = "https://api.github.com";
/** Newest run files to load. Each file is one API request (60/hour without a token, 5,000 with one). */
export const MAX_RUNS = 300;
const PARALLEL = 8;

export class GitHubError extends Error {}

export const REPO_RE = /^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+$/;

async function get(url: string, token: string, raw: boolean): Promise<Response> {
  const headers: Record<string, string> = {
    Accept: raw ? "application/vnd.github.raw+json" : "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(url, { headers, cache: "no-store" });
  } catch {
    throw new GitHubError("Couldn't reach GitHub. Check your connection and try again.");
  }
  if (res.ok) return res;
  if (res.status === 401) throw new GitHubError("GitHub rejected the token. Check that it's correct and not expired.");
  if ((res.status === 403 || res.status === 429) && res.headers.get("x-ratelimit-remaining") === "0") {
    throw new GitHubError(
      token
        ? "GitHub's rate limit for this token is used up. Try again in a while."
        : "GitHub's rate limit without a token is used up (60 requests an hour). Add a token and try again.",
    );
  }
  if (res.status === 404 || res.status === 403) {
    throw new GitHubError("NOT_FOUND");
  }
  throw new GitHubError(`GitHub returned an error (${res.status}). Try again in a moment.`);
}

async function getJson(url: string, token: string, raw = false): Promise<unknown> {
  return (await get(url, token, raw)).json();
}

export async function loadFromGitHub(repo: string, token: string): Promise<{ data: DashboardData; truncated: number }> {
  if (!REPO_RE.test(repo)) throw new GitHubError("Enter the repo as owner/name, for example octocat/hello-world.");
  const base = `${API}/repos/${repo}`;

  let routines: unknown;
  try {
    routines = await getJson(`${base}/contents/routines.json?ref=${BRANCH}`, token, true);
  } catch (error) {
    if (error instanceof GitHubError && error.message === "NOT_FOUND") {
      throw new GitHubError(
        `No run records found in ${repo}. Either the repo doesn't exist or is private (add a token with read access), ` +
          `or the agent hasn't run there yet: records appear on the "${BRANCH}" branch after the first run.`,
      );
    }
    throw error;
  }

  // One request lists every file on the branch (names only).
  const tree = (await getJson(`${base}/git/trees/${BRANCH}?recursive=1`, token)) as {
    tree?: { path: string; type: string }[];
  };
  const files = (tree.tree ?? [])
    .filter((t) => t.type === "blob" && /^runs\/[^/]+\.json$/.test(t.path))
    .map((t) => t.path)
    .sort()
    .reverse(); // file names start with the run time, so this is newest first
  const wanted = files.slice(0, MAX_RUNS);

  const rawRuns: RawRun[] = [];
  for (let i = 0; i < wanted.length; i += PARALLEL) {
    const batch = await Promise.all(
      wanted.slice(i, i + PARALLEL).map(async (path): Promise<RawRun> => {
        const file = path.slice("runs/".length);
        try {
          return { file, json: await getJson(`${base}/contents/${path}?ref=${BRANCH}`, token, true) };
        } catch (error) {
          if (error instanceof GitHubError && error.message !== "NOT_FOUND") throw error; // rate limit, bad token
          return { file, json: undefined };
        }
      }),
    );
    rawRuns.push(...batch);
  }

  const data = buildDashboardData(routines, rawRuns);
  if (!data.repo) data.repo = repo;
  return { data, truncated: files.length - wanted.length };
}
