import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { z } from "zod";
import { GitHubIssueSchema, githubHeaders, nextPageUrl, repoApiUrl } from "../ingest/github";
import { HttpError, requestJson } from "../lib/http";
import { TOOL_LABEL } from "../tickets/render";

/** Something that may already cover a theme: an open issue or a section of the docs. */
export interface KnowledgeEntry {
  readonly kind: "issue" | "doc";
  readonly title: string;
  readonly url: string;
  /** What is embedded and searched: one issue, or one section of a doc. */
  readonly text: string;
  /** What the judge reads: the whole issue, or the whole doc file the section belongs to. */
  readonly context: string;
  /** Set on an open ticket this tool filed: the draft it came from (read from its hidden marker). */
  readonly draftId?: string;
}

export interface KnowledgeSource {
  readonly name: string;
  load(): Promise<KnowledgeEntry[]>;
}

const MAX_ENTRY_CHARS = 2_000;
const MAX_CONTEXT_CHARS = 6_000;
/** Open issues read for grounding: up to 3,000. */
const MAX_PAGES = 30;

/** Splits a Markdown doc into one entry per `## ` section (the intro counts as its own section). */
export function chunkMarkdown(
  file: string,
  markdown: string,
  urlFor: (anchor: string) => string,
): KnowledgeEntry[] {
  const sections: { heading: string; lines: string[] }[] = [{ heading: "", lines: [] }];
  for (const line of markdown.replace(/\r\n?/g, "\n").split("\n")) {
    const heading = /^##\s+(.+)$/.exec(line);
    if (heading?.[1]) {
      sections.push({ heading: heading[1].trim(), lines: [] });
    } else {
      sections.at(-1)?.lines.push(line);
    }
  }
  return sections
    .map(({ heading, lines }) => ({ heading, text: lines.join("\n").trim() }))
    .filter(({ text }) => text.length > 0)
    .map(({ heading, text }) => {
      const anchor = heading
        .toLowerCase()
        .replace(/[^a-z0-9 -]/g, "")
        .replace(/\s+/g, "-");
      return {
        kind: "doc" as const,
        title: heading ? `${file} › ${heading}` : file,
        url: urlFor(anchor),
        text: `${heading}\n${text}`.trim().slice(0, MAX_ENTRY_CHARS),
        context: markdown.slice(0, MAX_CONTEXT_CHARS),
      };
    });
}

function issueEntry(issue: z.infer<typeof GitHubIssueSchema>): KnowledgeEntry {
  return {
    kind: "issue",
    title: `#${issue.number} ${issue.title}`,
    url: issue.html_url,
    text: `${issue.title}\n${issue.body ?? ""}`.slice(0, MAX_ENTRY_CHARS),
    context: `${issue.title}\n${issue.body ?? ""}`.slice(0, MAX_CONTEXT_CHARS),
  };
}

function labelNames(issue: z.infer<typeof GitHubIssueSchema>): string[] {
  return issue.labels.map((label) => (typeof label === "string" ? label : (label.name ?? "")));
}

/** Team-tracked issues: open, not user feedback, and not tickets this tool filed itself. */
function isTrackedIssue(issue: z.infer<typeof GitHubIssueSchema>, feedbackLabel: string): boolean {
  const labels = labelNames(issue);
  return issue.pull_request === undefined && !labels.includes(feedbackLabel) && !labels.includes(TOOL_LABEL);
}

const DRAFT_MARKER = /<!-- feedback-to-ship:draft:(drf_[\w-]+) -->/;

/**
 * Open issues for grounding: the team's own, plus tickets this tool filed (tagged with their draft, so
 * grounding can tell a ticket from an earlier week, which tracks the theme, from this week's own).
 */
function knowledgeIssues(issues: readonly z.infer<typeof GitHubIssueSchema>[], feedbackLabel: string) {
  const entries: KnowledgeEntry[] = [];
  for (const issue of issues) {
    if (isTrackedIssue(issue, feedbackLabel)) {
      entries.push(issueEntry(issue));
      continue;
    }
    const draftId = labelNames(issue).includes(TOOL_LABEL)
      ? DRAFT_MARKER.exec(issue.body ?? "")?.[1]
      : undefined;
    if (issue.pull_request === undefined && draftId) {
      entries.push({ ...issueEntry(issue), draftId });
    }
  }
  return entries;
}

/** Reads saved open issues and a local docs folder (offline demo). */
export function createOfflineKnowledge(options: {
  issuesFile: string;
  docsDir: string;
  docsBaseUrl: string;
  feedbackLabel: string;
}): KnowledgeSource {
  return {
    name: "offline sample",
    async load() {
      const issues = z.array(GitHubIssueSchema).parse(JSON.parse(await readFile(options.issuesFile, "utf8")));
      const entries = knowledgeIssues(issues, options.feedbackLabel);
      const files = (await readdir(options.docsDir)).filter((name) => name.endsWith(".md")).sort();
      for (const file of files) {
        const markdown = await readFile(join(options.docsDir, file), "utf8");
        entries.push(
          ...chunkMarkdown(
            file,
            markdown,
            (anchor) => `${options.docsBaseUrl}/${file}${anchor ? `#${anchor}` : ""}`,
          ),
        );
      }
      return entries;
    },
  };
}

const ContentEntrySchema = z.object({
  name: z.string(),
  type: z.string(),
  html_url: z.url(),
  download_url: z.url().nullable(),
});

/** Reads open issues and the docs folder of a GitHub repo (live demo). */
export function createGitHubKnowledge(options: {
  token: string;
  repo: string;
  docsPath: string;
  feedbackLabel: string;
  fetchImpl?: typeof fetch;
}): KnowledgeSource {
  const headers = githubHeaders(options.token);
  const get = (url: string) => requestJson<unknown>(url, { headers, fetchImpl: options.fetchImpl });

  return {
    name: `GitHub ${options.repo}`,
    async load() {
      const entries: KnowledgeEntry[] = [];
      let url: string | null = `${repoApiUrl(options.repo)}/issues?state=open&per_page=100`;
      for (let page = 0; url && page < MAX_PAGES; page++) {
        const response = await get(url);
        const issues = z.array(GitHubIssueSchema).parse(response.data);
        entries.push(...knowledgeIssues(issues, options.feedbackLabel));
        url = nextPageUrl(response.headers.get("link"));
      }
      if (url) {
        // A theme checked against only some issues could be drafted again; stop instead (resumable).
        throw new Error(
          `${options.repo} has more than ${MAX_PAGES * 100} open issues; grounding can't check them all, so no tickets are drafted`,
        );
      }

      const docsUrl = `${repoApiUrl(options.repo)}/contents/${options.docsPath.split("/").map(encodeURIComponent).join("/")}`;
      const listing = await get(docsUrl).catch((error: unknown) => {
        // A repo without a docs folder is fine: grounding then uses issues only.
        if (error instanceof HttpError && error.status === 404) {
          return null;
        }
        throw error;
      });
      if (listing) {
        const files = z.array(ContentEntrySchema).parse(listing.data);
        for (const file of files.filter(
          (f) => f.type === "file" && f.name.endsWith(".md") && f.download_url,
        )) {
          // Retried like every GitHub call; a file that still fails stops the step, because a missing
          // doc could turn "answered in the docs" into a new ticket.
          const { data: markdown } = await requestJson<string>(file.download_url as string, {
            headers: { authorization: headers.authorization ?? "" },
            parse: "text",
            fetchImpl: options.fetchImpl,
          });
          entries.push(
            ...chunkMarkdown(
              file.name,
              markdown,
              (anchor) => `${file.html_url}${anchor ? `#${anchor}` : ""}`,
            ),
          );
        }
      }
      return entries;
    },
  };
}
