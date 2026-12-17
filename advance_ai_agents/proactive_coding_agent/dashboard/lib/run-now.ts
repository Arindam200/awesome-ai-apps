import type { Routine } from "./types";

export interface RunNowResult {
  ok: boolean;
  title: string;
  description: string;
  /** Where to watch the run (the workflow's page in the Actions tab). */
  url?: string;
}

const WORKFLOW = "proactive-agent.yml";
const API = "https://api.github.com";

/**
 * Called by every "Run now" button. Starts the kit's workflow for this routine, the same as
 * Actions → Proactive agent → Run workflow. Needs a connected repo and a token with
 * "Actions: Read and write" permission (fine-grained) or the `repo` + `workflow` scopes (classic).
 * The token goes only to api.github.com, straight from the browser.
 */
export async function runNow(routine: Routine, repo: string, token?: string, live = false): Promise<RunNowResult> {
  if (!live || !repo) {
    return {
      ok: false,
      title: "This is demo data",
      description:
        "Run now starts a routine in your own repo's GitHub Actions. Use Connect your repo with a token that has Actions: Read and write permission.",
    };
  }
  if (!token) {
    return {
      ok: false,
      title: "Add a token to run routines",
      description:
        "Go Back to demo data, then Connect your repo again with a token that has Actions: Read and write permission.",
    };
  }

  const headers = {
    Accept: "application/vnd.github+json",
    Authorization: `Bearer ${token}`,
    "X-GitHub-Api-Version": "2022-11-28",
  };
  const watch = `https://github.com/${repo}/actions/workflows/${WORKFLOW}`;

  try {
    // The workflow has to run on a branch: use the repo's default branch.
    const repoRes = await fetch(`${API}/repos/${repo}`, { headers, cache: "no-store" });
    if (!repoRes.ok) return failure(repoRes.status, routine, repo);
    const { default_branch: ref } = (await repoRes.json()) as { default_branch: string };

    const res = await fetch(`${API}/repos/${repo}/actions/workflows/${WORKFLOW}/dispatches`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ ref, inputs: { routine: routine.name } }),
    });
    if (res.status === 204 || res.ok) {
      return {
        ok: true,
        title: `Started ${routine.title}`,
        description: "It's running in GitHub Actions. It shows up here when it finishes: click Refresh in a few minutes.",
        url: watch,
      };
    }
    let detail = "";
    try {
      detail = ((await res.json()) as { message?: string }).message ?? "";
    } catch {
      /* no body */
    }
    return failure(res.status, routine, repo, detail);
  } catch {
    return { ok: false, title: "Couldn't reach GitHub", description: "Check your connection and try again." };
  }
}

function failure(status: number, routine: Routine, repo: string, detail = ""): RunNowResult {
  const title = `Couldn't start ${routine.title}`;
  if (status === 401) {
    return { ok: false, title, description: "GitHub rejected the token. Check that it's correct and not expired." };
  }
  if (status === 403) {
    return {
      ok: false,
      title,
      description: `The token isn't allowed to run workflows in ${repo}. Give it Actions: Read and write permission (fine-grained token) or the workflow scope (classic token).`,
    };
  }
  if (status === 404) {
    return {
      ok: false,
      title,
      description: `GitHub couldn't find .github/workflows/${WORKFLOW} in ${repo}, or the token can't see the repo. Check that the kit is installed and the token has access to this repo.`,
    };
  }
  if (status === 422) {
    return {
      ok: false,
      title,
      description: `GitHub refused the request${detail ? `: ${detail}` : ""}. Check that the workflow has the workflow_dispatch trigger with a "routine" input, as in the kit.`,
    };
  }
  return { ok: false, title, description: `GitHub returned an error (${status})${detail ? `: ${detail}` : ""}.` };
}
