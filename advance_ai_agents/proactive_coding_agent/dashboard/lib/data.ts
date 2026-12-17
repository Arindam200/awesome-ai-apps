// Default data source: a local folder (the demo data in sample-runs/, or RUNS_DIR).
// To read a repo's live records instead, use "Connect your repo" in the page (lib/github.ts).
// Both return the same DashboardData, so the UI is the same.

import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import { buildDashboardData, type RawRun } from "./parse";
import type { DashboardData } from "./types";

/** Folder with routines.json and the run files. Override with RUNS_DIR. */
const RUNS_DIR = process.env.RUNS_DIR
  ? path.resolve(process.env.RUNS_DIR)
  : path.join(process.cwd(), "sample-runs");

const ROUTINES_FILE = "routines.json";

/** Run files sit next to routines.json (sample-runs/) or in a runs/ subfolder (the kit's proactive-log branch). */
async function runFiles(): Promise<{ dir: string; files: string[] }> {
  const sub = path.join(RUNS_DIR, "runs");
  const dir = await stat(sub).then((s) => (s.isDirectory() ? sub : RUNS_DIR), () => RUNS_DIR);
  const files = (await readdir(dir)).filter((f) => f.endsWith(".json") && f !== ROUTINES_FILE).sort();
  return { dir, files };
}

export async function loadDashboardData(): Promise<DashboardData> {
  const routines = JSON.parse(await readFile(path.join(RUNS_DIR, ROUTINES_FILE), "utf8"));
  const { dir, files } = await runFiles();
  const rawRuns: RawRun[] = await Promise.all(
    files.map(async (file) => {
      try {
        return { file, json: JSON.parse(await readFile(path.join(dir, file), "utf8")) };
      } catch {
        return { file, json: undefined };
      }
    }),
  );
  return buildDashboardData(routines, rawRuns);
}
