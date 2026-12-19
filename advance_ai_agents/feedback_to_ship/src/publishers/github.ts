import { z } from "zod";
import { githubHeaders, nextPageUrl, repoApiUrl } from "../ingest/github";
import { requestJson } from "../lib/http";
import { TOOL_LABEL } from "../tickets/render";
import { draftMarker, type Publisher } from "./types";

const CreatedIssueSchema = z.object({ html_url: z.url() });
const ExistingIssueSchema = z.object({ html_url: z.url(), body: z.string().nullable() });
const MAX_PAGES = 10;

/**
 * Publishes approved drafts as GitHub issues. Before creating one it looks for an issue carrying the
 * draft's hidden marker, so a crash between "created" and "saved" can never produce a duplicate.
 */
export function createGitHubPublisher(options: {
  token: string;
  repo: string;
  fetchImpl?: typeof fetch;
}): Publisher {
  const headers = githubHeaders(options.token);
  const base = repoApiUrl(options.repo);

  async function findExisting(marker: string): Promise<string | null> {
    const params = new URLSearchParams({ labels: TOOL_LABEL, state: "all", per_page: "100" });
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
        return match.html_url;
      }
      url = nextPageUrl(response.headers.get("link"));
    }
    return null;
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
      return { url: CreatedIssueSchema.parse(data).html_url };
    },
  };
}
