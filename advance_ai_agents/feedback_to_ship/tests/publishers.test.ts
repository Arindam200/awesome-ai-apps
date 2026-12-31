import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, it } from "node:test";
import type { TicketDraftRecord } from "../src/db/ticket-repo";
import { createGitHubPublisher } from "../src/publishers/github";
import { createLocalPublisher } from "../src/publishers/local";
import { draftMarker } from "../src/publishers/types";

const draft: TicketDraftRecord = {
  draftId: "drf_1",
  runId: "r",
  themeId: "t",
  week: "2026-W51",
  reason: "spike",
  title: "Login times out on Safari",
  bodyMarkdown: "Body",
  labels: ["feedback-to-ship", "bug"],
  quotes: [],
  status: "APPROVED",
  approvalId: "approvals[0]/ticket",
  createdAt: "2026-12-19T00:00:00.000Z",
  decidedAt: null,
  decidedBy: null,
  decisionNote: null,
  publishedUrl: null,
};

describe("local publisher", () => {
  it("writes each draft once, however often it is called", async () => {
    const path = join(mkdtempSync(join(tmpdir(), "fts-pub-")), "tickets.md");
    const publisher = createLocalPublisher(path);
    await publisher.publish(draft);
    await publisher.publish(draft);
    assert.equal(readFileSync(path, "utf8").split(draftMarker("drf_1")).length - 1, 1);
  });
});

describe("GitHub publisher", () => {
  it("creates an issue with the hidden marker and never retries the create", async () => {
    const requests: { method: string; url: string; body?: string }[] = [];
    const fetchImpl = (async (url: string | URL | Request, init?: RequestInit) => {
      requests.push({
        method: init?.method ?? "GET",
        url: String(url),
        body: init?.body as string | undefined,
      });
      if (init?.method === "POST") {
        return Response.json({ html_url: "https://github.com/acme/tasks/issues/9" }, { status: 201 });
      }
      return Response.json([]);
    }) as typeof fetch;

    const result = await createGitHubPublisher({ token: "t", repo: "acme/tasks", fetchImpl }).publish(draft);
    assert.equal(result.url, "https://github.com/acme/tasks/issues/9");
    const create = requests.find((r) => r.method === "POST");
    assert.ok(create?.body?.includes(draftMarker("drf_1")));
    assert.deepEqual(JSON.parse(create?.body ?? "{}").labels, ["feedback-to-ship", "bug"]);
  });

  it("returns the existing issue instead of creating a duplicate after a crash", async () => {
    let posted = false;
    const fetchImpl = (async (_url: string | URL | Request, init?: RequestInit) => {
      if (init?.method === "POST") {
        posted = true;
      }
      return Response.json([
        { html_url: "https://github.com/acme/tasks/issues/7", body: `Body\n\n${draftMarker("drf_1")}` },
      ]);
    }) as typeof fetch;

    const result = await createGitHubPublisher({ token: "t", repo: "acme/tasks", fetchImpl }).publish(draft);
    assert.equal(result.url, "https://github.com/acme/tasks/issues/7");
    assert.equal(posted, false);
  });

  it("surfaces a failed create without retrying it", async () => {
    let posts = 0;
    const fetchImpl = (async (_url: string | URL | Request, init?: RequestInit) => {
      if (init?.method === "POST") {
        posts++;
        return new Response("server error", { status: 502 });
      }
      return Response.json([]);
    }) as typeof fetch;
    await assert.rejects(createGitHubPublisher({ token: "t", repo: "acme/tasks", fetchImpl }).publish(draft));
    assert.equal(posts, 1);
  });
});
