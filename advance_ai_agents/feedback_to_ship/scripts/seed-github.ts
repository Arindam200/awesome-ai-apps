/**
 * Fills the public demo repo (GITHUB_REPO) the way a real project looks in a busy week:
 *   1. labels, including `feedback` (added by the issue form) and `feedback-to-ship` (our tickets)
 *   2. the team's own tracked issues
 *   3. this week's user feedback, one issue per item, in the exact format the feedback form renders
 *
 * Safe to re-run: an issue with the same title and body is never created twice. Issues are created
 * one per second to stay well inside GitHub's limits for content creation.
 *
 * Run: npm run demo:seed-github             (add `-- --dry-run` to only print the plan)
 */
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { parseArgs } from "node:util";
import { z } from "zod";
import { ConfigError, loadGitHubEnv } from "../src/config/env";
import { GitHubIssueSchema, githubHeaders, nextPageUrl, repoApiUrl } from "../src/ingest/github";
import { requestJson } from "../src/lib/http";
import { TOOL_LABEL } from "../src/tickets/render";
import { TRACKED_ISSUES } from "./demo/themes";

const CREATE_DELAY_MS = 1_100;
const MAX_PAGES = 20;

const LABELS: { name: string; color: string; description: string }[] = [
  { name: "feedback", color: "0e8a16", description: "Submitted through the feedback form" },
  { name: "tracked", color: "1d76db", description: "Confirmed by the team and on the roadmap" },
  { name: "bug", color: "d73a4a", description: "Something isn't working" },
  { name: "enhancement", color: "a2eeef", description: "New feature or request" },
  { name: "chore", color: "cfd3d7", description: "Maintenance" },
  { name: TOOL_LABEL, color: "5319e7", description: "Drafted from user feedback and approved by a person" },
  { name: "p0", color: "b60205", description: "Data loss, security or outage" },
  { name: "p1", color: "fbca04", description: "Core feature broken" },
  { name: "p2", color: "c5def5", description: "Minor" },
];

interface PlannedIssue {
  readonly title: string;
  readonly body: string;
  readonly labels: string[];
}

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const key = (issue: { title: string; body: string | null }) => `${issue.title}\n${(issue.body ?? "").trim()}`;

async function main(): Promise<void> {
  const { values } = parseArgs({ options: { "dry-run": { type: "boolean", default: false } } });
  const dryRun = values["dry-run"];
  const env = loadGitHubEnv();
  const base = repoApiUrl(env.GITHUB_REPO);
  const headers = githubHeaders(env.GITHUB_TOKEN);
  const get = (url: string) => requestJson<unknown>(url, { headers });

  // 1. Labels (every page: a label missed here would be created again and GitHub would refuse it)
  const existingLabels = new Set<string>();
  let labelsUrl: string | null = `${base}/labels?per_page=100`;
  for (let page = 0; labelsUrl && page < MAX_PAGES; page++) {
    const response: { data: unknown; headers: Headers } = await get(labelsUrl);
    for (const label of z.array(z.object({ name: z.string() })).parse(response.data)) {
      existingLabels.add(label.name.toLowerCase());
    }
    labelsUrl = nextPageUrl(response.headers.get("link"));
  }
  if (labelsUrl) {
    throw new Error(
      `More than ${MAX_PAGES * 100} labels in ${env.GITHUB_REPO}; stopping before creating any.`,
    );
  }
  for (const label of LABELS.filter((l) => !existingLabels.has(l.name.toLowerCase()))) {
    console.log(`${dryRun ? "[dry run] would create" : "create"} label ${label.name}`);
    if (!dryRun) {
      await requestJson(`${base}/labels`, { method: "POST", headers, body: label });
    }
  }

  // 2 + 3. Issues: tracked first, so they get the lowest numbers like a real backlog.
  const feedbackFile = join(import.meta.dirname, "..", "data", "live-week", "github-issues.json");
  const feedback = z.array(GitHubIssueSchema).parse(JSON.parse(await readFile(feedbackFile, "utf8")));
  const planned: PlannedIssue[] = [
    ...TRACKED_ISSUES.map((issue) => ({ title: issue.title, body: issue.body, labels: [...issue.labels] })),
    ...[...feedback]
      .sort((a, b) => a.created_at.localeCompare(b.created_at))
      .map((issue) => ({ title: issue.title, body: issue.body ?? "", labels: ["feedback"] })),
  ];

  const existing = new Set<string>();
  let url: string | null = `${base}/issues?state=all&per_page=100`;
  for (let page = 0; url && page < MAX_PAGES; page++) {
    const response: { data: unknown; headers: Headers } = await get(url);
    for (const issue of z.array(GitHubIssueSchema).parse(response.data)) {
      existing.add(key(issue));
    }
    url = nextPageUrl(response.headers.get("link"));
  }
  if (url) {
    // An issue past the scanned pages would be created a second time; stop instead.
    throw new Error(
      `${env.GITHUB_REPO} has more than ${MAX_PAGES * 100} issues, so the duplicate check is incomplete; no issues were created.`,
    );
  }

  let created = 0;
  for (const issue of planned) {
    if (existing.has(key(issue))) {
      console.log(`skip (exists)  ${issue.title}`);
      continue;
    }
    console.log(
      `${dryRun ? "[dry run] would create" : "create"}  [${issue.labels.join(", ")}] ${issue.title}`,
    );
    if (!dryRun) {
      // Never retried automatically: a retry could duplicate the issue. Re-running the script is safe.
      await requestJson(`${base}/issues`, { method: "POST", headers, body: issue, maxRetries: 0 });
      created++;
      await sleep(CREATE_DELAY_MS);
    }
  }
  console.log(`\n${dryRun ? "Dry run done" : `Created ${created} issues`} in ${env.GITHUB_REPO}.`);
}

main().catch((error: unknown) => {
  console.error(error instanceof ConfigError ? error.message : error);
  process.exitCode = 1;
});
