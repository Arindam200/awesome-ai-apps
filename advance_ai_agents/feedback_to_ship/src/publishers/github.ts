import { z } from "zod";
import { githubHeaders, nextPageUrl, repoApiUrl } from "../ingest/github";
import { requestJson } from "../lib/http";
import { log } from "../lib/logger";
import { TOOL_LABEL } from "../tickets/render";
import { draftMarker, type Publisher } from "./types";

const CreatedIssueSchema = z.object({
  html_url: z.url(),
  labels: z.array(z.union([z.string(), z.object({ name: z.string().optional() })])).default([]),
});
const ExistingIssueSchema = z.object({ html_url: z.url(), body: z.string().nullable() });
/** Pages scanned per lookup pass (100 issues each). */
const MAX_PAGES = 10;

/**
 * Publishes approved drafts as GitHub issues. Before creating one it looks through recent issues for the
 * draft's hidden marker, so a crash between "created" and "saved" can never produce a duplicate.
 */
export function createGitHubPublisher(options: {
  token: string;
  repo: string;
  fetchImpl?: typeof fetch;
}): Publisher {
  const headers = githubHeaders(options.token);
  const base = repoApiUrl(options.repo);

  /** Scans issue pages for the marker. `complete` is false when the page limit stopped the scan early. */
  async function scan(
    params: URLSearchParams,
    marker: string,
  ): Promise<{ url: string | null; complete: boolean }> {
    let url: string | null = `${base}/issues?${params}`;
    for (let page = 0; url && page < MAX_PAGES; page++) {
      const response: { data: unknown; headers: Headers } = await requestJson<unknown>(url, {
        headers,
        fetchImpl: options.fetchImpl,
      });
      const match = z
        .array(ExistingIssueSchema)
        .parse(response.data)
        .find((issue) => issue.body?.includes(marker));
      if (match) {
        return { url: match.html_url, complete: true };
      }
      url = nextPageUrl(response.headers.get("link"));
    }
    return { url: null, complete: url === null };
  }

  /**
   * Finds a ticket already published for this draft, in two passes:
   * 1. Every issue with this tool's label. There are few, so the scan must be complete; if it isn't,
   *    publishing is refused rather than risk a duplicate.
   * 2. The newest issues without a label filter, for the rare ticket GitHub created without its labels
   *    (a token without push access; publish() warns about that when it happens). This pass is capped,
   *    so a busy repo can still publish; only an unlabelled ticket older than the cap could be missed.
   */
  async function findExisting(marker: string): Promise<string | null> {
    const newestFirst = { state: "all", sort: "created", direction: "desc", per_page: "100" };
    const labelled = await scan(new URLSearchParams({ ...newestFirst, labels: TOOL_LABEL }), marker);
    if (labelled.url) {
      return labelled.url;
    }
    if (!labelled.complete) {
      throw new Error(
        `Couldn't check all ${TOOL_LABEL} issues for an earlier copy of this ticket; not publishing`,
      );
    }
    return (await scan(new URLSearchParams(newestFirst), marker)).url;
  }

  return {
    name: `GitHub ${options.repo}`,
    async publish(draft) {
      const marker = draftMarker(draft.draftId);
      const existing = await findExisting(marker);
      if (existing) {
        return { url: existing };
      }
      const { data } = await requestJson<unknown>(`${base}/issues`, {
        method: "POST",
        headers,
        body: { title: draft.title, body: `${draft.bodyMarkdown}\n\n${marker}`, labels: draft.labels },
        // Creating an issue is not idempotent; never retry it blindly (the marker check covers recovery).
        maxRetries: 0,
        fetchImpl: options.fetchImpl,
      });
      const created = CreatedIssueSchema.parse(data);
      const labels = created.labels.map((label) => (typeof label === "string" ? label : (label.name ?? "")));
      if (!labels.includes(TOOL_LABEL)) {
        log.warn("GitHub created the ticket without its labels; the token probably lacks push access", {
          url: created.html_url,
        });
      }
      return { url: created.html_url };
    },
  };
}
