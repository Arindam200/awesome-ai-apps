import { z } from "zod";
import { type WeekId, weekRange } from "../domain/week";
import { requestJson } from "../lib/http";
import type { FeedbackConnector, RawFeedback } from "./types";

/**
 * Reads user feedback from GitHub issues. Only issues carrying the feedback label are read (an issue
 * form applies it automatically), so the team's own tracked issues are never mistaken for feedback.
 */

const API_ROOT = "https://api.github.com";
const PAGE_SIZE = 100;
const MAX_PAGES = 20;
export const DEFAULT_FEEDBACK_LABEL = "feedback";

export const GitHubIssueSchema = z.object({
  number: z.number().int().positive(),
  title: z.string(),
  body: z.string().nullable(),
  html_url: z.url(),
  created_at: z.iso.datetime({ offset: true }),
  user: z.object({ login: z.string() }).nullable(),
  labels: z.array(z.union([z.string(), z.object({ name: z.string().optional() })])).default([]),
  /** Present only on pull requests, which the issues API also returns. */
  pull_request: z.unknown().optional(),
});
export type GitHubIssue = z.infer<typeof GitHubIssueSchema>;

const ACCOUNT_EMAIL_SECTION = /^###[ \t]*Account email[ \t]*\n+([^\n]*)\n?/im;
const NO_RESPONSE = "_no response_";

/** The form's first heading; only the answer under it is feedback. */
const DESCRIPTION_HEADING = /^###[ \t]*What happened\?[ \t]*\n+/i;

/**
 * Splits an issue-form body into the reporter's account email (when the form asked for it) and the
 * description, without the form's headings. Bodies written without the form are returned unchanged.
 */
export function parseIssueForm(body: string): { email: string | null; description: string } {
  // Issues created through the API or on Windows can use CRLF; the headings must still be found.
  const text = body.replace(/\r\n?/g, "\n");
  const match = ACCOUNT_EMAIL_SECTION.exec(text);
  if (!match) {
    return { email: null, description: body };
  }
  const value = (match[1] ?? "").trim();
  const email = value && value.toLowerCase() !== NO_RESPONSE && value.includes("@") ? value : null;
  const description = text
    .replace(match[0], "")
    .trim()
    .replace(DESCRIPTION_HEADING, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return { email, description };
}

/**
 * Issue numbers are only unique within a repo, so the repo is part of the id: feedback from two repos
 * (or from the sample data and a live repo) can never collide.
 */
export function githubSourceId(repo: string, issueNumber: number): string {
  return `${repo.replace("/", ".")}.${issueNumber}`;
}

export function mapGitHubIssue(issue: GitHubIssue, repo: string): RawFeedback {
  const { email, description } = parseIssueForm(issue.body ?? "");
  return {
    source: "github",
    sourceId: githubSourceId(repo, issue.number),
    author: email ?? issue.user?.login ?? "ghost",
    createdAt: issue.created_at,
    title: issue.title,
    body: description,
    url: issue.html_url,
  };
}

/** The next page URL from a GitHub `Link` header, if any. */
export function nextPageUrl(linkHeader: string | null): string | null {
  if (!linkHeader) {
    return null;
  }
  for (const part of linkHeader.split(",")) {
    const match = /<([^>]+)>;\s*rel="next"/.exec(part);
    if (match?.[1]) {
      return match[1];
    }
  }
  return null;
}

export interface GitHubConnectorOptions {
  readonly token: string;
  readonly repo: string;
  readonly label?: string;
  readonly fetchImpl?: typeof fetch;
}

/** `https://api.github.com/repos/<owner>/<repo>`, rejecting anything that isn't exactly owner/repo. */
export function repoApiUrl(repo: string): string {
  const [owner, name, ...rest] = repo.split("/");
  if (!owner || !name || rest.length > 0) {
    throw new Error(`Invalid GitHub repo '${repo}', expected owner/repo`);
  }
  return `${API_ROOT}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`;
}

export function githubHeaders(token: string): Record<string, string> {
  return {
    authorization: `Bearer ${token}`,
    accept: "application/vnd.github+json",
    "x-github-api-version": "2022-11-28",
    "user-agent": "feedback-to-ship",
  };
}

export function createGitHubConnector(options: GitHubConnectorOptions): FeedbackConnector {
  const label = options.label ?? DEFAULT_FEEDBACK_LABEL;
  return {
    source: "github",
    name: `GitHub ${options.repo}`,
    async fetchWeek(week: WeekId): Promise<RawFeedback[]> {
      const { start, end } = weekRange(week);
      // Newest first, so paging can stop as soon as it passes the start of the week. `since` (last
      // update) only trims issues that can't be in range; the creation date decides membership.
      const params = new URLSearchParams({
        labels: label,
        state: "all",
        since: start.toISOString(),
        sort: "created",
        direction: "desc",
        per_page: String(PAGE_SIZE),
      });
      let url: string | null = `${repoApiUrl(options.repo)}/issues?${params}`;
      const items: RawFeedback[] = [];
      let passedStart = false;
      for (let page = 0; url && !passedStart && page < MAX_PAGES; page++) {
        const response: { data: unknown; headers: Headers } = await requestJson<unknown>(url, {
          headers: githubHeaders(options.token),
          fetchImpl: options.fetchImpl,
        });
        for (const issue of z.array(GitHubIssueSchema).parse(response.data)) {
          const created = new Date(issue.created_at);
          if (created < start) {
            passedStart = true;
            break;
          }
          if (created < end && issue.pull_request === undefined) {
            items.push(mapGitHubIssue(issue, options.repo));
          }
        }
        url = nextPageUrl(response.headers.get("link"));
      }
      if (url && !passedStart) {
        // Never report a partial week as a complete one.
        throw new Error(
          `GitHub feedback for ${week} is incomplete: stopped after ${MAX_PAGES} pages of issues`,
        );
      }
      return items.reverse();
    },
  };
}
