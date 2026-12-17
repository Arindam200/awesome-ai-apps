"use client";

// Chooses what the dashboard shows: the demo data (default) or a repo's live records from GitHub.
// The repo name is remembered in localStorage; the token only in sessionStorage (gone when the tab closes)
// and it is sent only to api.github.com.

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { GitHubError, loadFromGitHub, MAX_RUNS, REPO_RE } from "@/lib/github";
import type { DashboardData } from "@/lib/types";
import { Dashboard } from "./Dashboard";
import { Icon } from "./Icon";

const REPO_KEY = "proactive-dashboard:repo";
const TOKEN_KEY = "proactive-dashboard:token";

function read(storage: () => Storage, key: string): string {
  try {
    return storage().getItem(key) ?? "";
  } catch {
    return "";
  }
}

function write(storage: () => Storage, key: string, value: string) {
  try {
    if (value) storage().setItem(key, value);
    else storage().removeItem(key);
  } catch {
    /* storage can be blocked; the page still works without it */
  }
}

const local = () => window.localStorage;
const session = () => window.sessionStorage;

type Live = { repo: string; data: DashboardData; truncated: number; omitted: number; tokenless: boolean; loadedAt: Date };

export function DataSource({ demo }: { demo: DashboardData }) {
  const [live, setLive] = useState<Live | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [repo, setRepo] = useState("");
  const [token, setToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const connect = useCallback(async (repoName: string, tokenValue: string) => {
    setLoading(true);
    setError(null);
    try {
      const { data, truncated, omitted } = await loadFromGitHub(repoName.trim(), tokenValue.trim());
      setLive({ repo: repoName.trim(), data, truncated, omitted, tokenless: !tokenValue.trim(), loadedAt: new Date() });
      setFormOpen(false);
      write(local, REPO_KEY, repoName.trim());
      write(session, TOKEN_KEY, tokenValue.trim());
    } catch (e) {
      setError(e instanceof GitHubError ? e.message : "Something went wrong while loading from GitHub.");
      setFormOpen(true);
    } finally {
      setLoading(false);
    }
  }, []);

  // Coming back in the same tab: reconnect to the repo used last time.
  useEffect(() => {
    const savedRepo = read(local, REPO_KEY);
    const savedToken = read(session, TOKEN_KEY);
    setRepo(savedRepo);
    setToken(savedToken);
    if (savedRepo && read(session, "proactive-dashboard:live") === "1") void connect(savedRepo, savedToken);
  }, [connect]);

  useEffect(() => write(session, "proactive-dashboard:live", live ? "1" : ""), [live]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!REPO_RE.test(repo.trim())) {
      setError("Enter the repo as owner/name, for example octocat/hello-world.");
      return;
    }
    void connect(repo, token);
  }

  function backToDemo() {
    setLive(null);
    setError(null);
    setFormOpen(false);
  }

  function forgetToken() {
    setToken("");
    write(session, TOKEN_KEY, "");
  }

  const bar = (
    <section className="source" aria-label="Data source">
      <div className="source-row">
        <span className="source-what">
          {live ? (
            <>
              <span className="chip chip-green">Live</span>
              Run records from <span className="mono">{live.repo}</span>, loaded{" "}
              {live.loadedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </>
          ) : (
            <>
              <span className="chip chip-yellow">Demo data</span>
              Connect your repo to see your own runs.
            </>
          )}
        </span>
        <span className="source-actions">
          {live && (
            <button type="button" className="btn btn-small" disabled={loading} onClick={() => void connect(live.repo, token)}>
              {loading ? "Loading…" : "Refresh"}
            </button>
          )}
          {live ? (
            <button type="button" className="btn btn-small" onClick={backToDemo}>Back to demo data</button>
          ) : (
            <button type="button" className="btn btn-small" onClick={() => setFormOpen((open) => !open)} aria-expanded={formOpen}>
              <Icon name="code" />Connect your repo
            </button>
          )}
        </span>
      </div>

      {live && live.truncated > 0 && (
        <p className="source-note">Showing the newest {MAX_RUNS} runs; {live.truncated} older ones aren&apos;t loaded.</p>
      )}
      {live && live.omitted > 0 && (
        <p className="source-error" role="status">
          {live.omitted} older {live.omitted === 1 ? "run wasn't" : "runs weren't"} loaded: GitHub&apos;s rate limit was
          reached. {live.tokenless ? "Add a token to load them all." : "Click Refresh in a while to load them."}
        </p>
      )}

      {formOpen && !live && (
        <form className="source-form" onSubmit={submit}>
          <label>
            <span>Repository</span>
            <input
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
              placeholder="owner/name"
              autoComplete="off"
              spellCheck={false}
              required
            />
          </label>
          <label>
            <span>GitHub token <em>(needed for private repos)</em></span>
            <input
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="github_pat_… or ghp_…"
              autoComplete="off"
              spellCheck={false}
            />
          </label>
          <div className="source-form-actions">
            <button type="submit" className="btn" disabled={loading}>{loading ? "Loading…" : "Load runs"}</button>
            {token && <button type="button" className="linkish" onClick={forgetToken}>Forget token</button>}
          </div>
          <p className="source-note">
            Reads the <span className="mono">proactive-log</span> branch the kit writes. Use a fine-grained token for this
            repo with <em>Contents: Read</em>, plus <em>Actions: Read and write</em> if you want the Run now buttons to
            work. It&apos;s sent only to GitHub and kept for this tab only.
          </p>
        </form>
      )}

      {error && <p className="source-error" role="alert">{error}</p>}
    </section>
  );

  // A new key per source resets filters and open runs when switching.
  return (
    <Dashboard
      key={live ? live.repo : "demo"}
      data={live ? live.data : demo}
      toolbar={bar}
      live={Boolean(live)}
      token={live ? token.trim() || undefined : undefined}
    />
  );
}
