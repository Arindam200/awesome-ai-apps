import type { Routine } from "./types";

export interface RunNowResult {
  ok: boolean;
  title: string;
  description: string;
}

/**
 * Called by every "Run now" button. Not connected yet.
 *
 * To wire it up, start the kit's workflow for this routine, for example:
 *   POST https://api.github.com/repos/{repo}/actions/workflows/proactive-agent.yml/dispatches
 *   { "ref": "main", "inputs": { "routine": routine.name } }
 * and return { ok: true, ... } once GitHub accepts it (HTTP 204).
 */
export async function runNow(routine: Routine, repo: string): Promise<RunNowResult> {
  void repo;
  return {
    ok: false,
    title: "Run now is not connected yet",
    description: `It will start "${routine.title}" through GitHub Actions.`,
  };
}
