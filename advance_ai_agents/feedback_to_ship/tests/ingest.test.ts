import assert from "node:assert/strict";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, it } from "node:test";
import { collectWeek } from "../src/ingest/collect";
import { CustomerDirectory } from "../src/ingest/customers";
import {
  createDiscordConnector,
  type DiscordMessage,
  isUserFeedback,
  snowflakeAt,
} from "../src/ingest/discord";
import { mapEmailRow, parseEmailCsv } from "../src/ingest/email-csv";
import {
  createGitHubConnector,
  githubSourceId,
  nextPageUrl,
  parseIssueForm,
  repoApiUrl,
} from "../src/ingest/github";
import { feedbackId, normalize } from "../src/ingest/normalize";
import type { FeedbackConnector, RawFeedback } from "../src/ingest/types";

const CUSTOMERS = `account_id,company,plan,email,github,discord
acct_1,Northwind,enterprise,maya@northwind.example,maya-dev,maya
acct_2,Juniper,pro,sofia@juniper.example,,`;

const directory = CustomerDirectory.fromCsv(CUSTOMERS);

describe("customer directory", () => {
  it("matches by email on any source, and by the source's own handle", () => {
    assert.deepEqual(directory.lookup("github", "MAYA@northwind.example"), {
      accountId: "acct_1",
      tier: "enterprise",
    });
    assert.deepEqual(directory.lookup("discord", "maya"), { accountId: "acct_1", tier: "enterprise" });
    assert.deepEqual(directory.lookup("email", "maya"), { accountId: null, tier: "unknown" });
    assert.deepEqual(directory.lookup("github", "stranger"), { accountId: null, tier: "unknown" });
  });

  it("treats a missing customer file as an empty directory", async () => {
    const empty = await CustomerDirectory.fromFileIfExists(join(tmpdir(), "does-not-exist-customers.csv"));
    assert.deepEqual(empty.lookup("email", "anyone@x.example"), { accountId: null, tier: "unknown" });
  });

  it("rejects bad rows with the spreadsheet row number", () => {
    assert.throws(
      () => CustomerDirectory.fromCsv("account_id,company,plan,email,github,discord\na,B,gold,,,"),
      /row 2/,
    );
  });
});

describe("GitHub", () => {
  it("extracts the account email from an issue form", () => {
    const body = "It broke.\n\n### Account email\n\nsofia@juniper.example\n\n### Browser\n\nSafari";
    assert.deepEqual(parseIssueForm(body), {
      email: "sofia@juniper.example",
      description: "It broke.\n\n### Browser\n\nSafari",
    });
    assert.equal(parseIssueForm("### Account email\n\n_No response_").email, null);
    assert.deepEqual(parseIssueForm("Plain body"), { email: null, description: "Plain body" });
  });

  it("reads the feedback form exactly as GitHub renders it", () => {
    const body = "### What happened?\n\nExport drops rows.\n\n### Account email\n\nsofia@juniper.example";
    assert.deepEqual(parseIssueForm(body), {
      email: "sofia@juniper.example",
      description: "Export drops rows.",
    });
    const anonymous = "### What happened?\n\nExport drops rows.\n\n### Account email\n\n_No response_";
    assert.deepEqual(parseIssueForm(anonymous), { email: null, description: "Export drops rows." });
  });

  it("parses Link headers and validates repo names", () => {
    const link =
      '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=5>; rel="last"';
    assert.equal(nextPageUrl(link), "https://api.github.com/x?page=2");
    assert.equal(nextPageUrl('<https://api.github.com/x?page=5>; rel="last"'), null);
    assert.equal(nextPageUrl(null), null);
    assert.equal(repoApiUrl("acme/tasks"), "https://api.github.com/repos/acme/tasks");
    assert.throws(() => repoApiUrl("acme/tasks/extra"));
  });

  it("keeps issue ids from different repos apart", () => {
    assert.equal(githubSourceId("acme/tasks", 4), "acme.tasks.4");
    assert.notEqual(githubSourceId("acme/tasks", 4), githubSourceId("sample/tickbento", 4));
  });

  it("pages newest first, skips pull requests and later weeks, and stops before the week starts", async () => {
    const issue = (number: number, created: string, extra: Record<string, unknown> = {}) => ({
      number,
      title: `Issue ${number}`,
      body: "body",
      html_url: `https://github.com/acme/tasks/issues/${number}`,
      created_at: created,
      user: { login: "someone" },
      labels: [{ name: "feedback" }],
      ...extra,
    });
    const pages: Record<string, Response> = {
      first: Response.json(
        [
          issue(9, "2026-12-22T10:00:00Z"),
          issue(4, "2026-12-16T10:00:00Z"),
          issue(3, "2026-12-15T10:00:00Z", { pull_request: {} }),
        ],
        { headers: { link: '<https://api.github.com/page2>; rel="next"' } },
      ),
      second: Response.json([issue(1, "2026-12-14T10:00:00Z"), issue(2, "2026-12-01T10:00:00Z")], {
        headers: { link: '<https://api.github.com/page3>; rel="next"' },
      }),
    };
    const requested: string[] = [];
    const fetchImpl = (async (url: string | URL | Request) => {
      requested.push(String(url));
      return String(url).includes("page2") ? pages.second : pages.first;
    }) as typeof fetch;

    const connector = createGitHubConnector({ token: "t", repo: "acme/tasks", fetchImpl });
    const items = await connector.fetchWeek("2026-W51");
    assert.deepEqual(
      items.map((i) => i.sourceId),
      ["acme.tasks.1", "acme.tasks.4"],
    );
    assert.ok(requested[0]?.includes("labels=feedback") && requested[0].includes("direction=desc"));
    assert.equal(requested.length, 2, "stops once it passes the start of the week");
  });

  it("refuses to report a partial week when the page limit is hit", async () => {
    const fetchImpl = (async () =>
      Response.json(
        [
          {
            number: 5,
            title: "t",
            body: "b",
            html_url: "https://github.com/a/b/issues/5",
            created_at: "2026-12-20T10:00:00Z",
            user: null,
            labels: [],
          },
        ],
        { headers: { link: '<https://api.github.com/next>; rel="next"' } },
      )) as typeof fetch;
    const connector = createGitHubConnector({ token: "t", repo: "acme/tasks", fetchImpl });
    await assert.rejects(connector.fetchWeek("2026-W51"), /incomplete/);
  });
});

describe("Discord", () => {
  const message = (overrides: Partial<DiscordMessage>): DiscordMessage => ({
    id: "1",
    type: 0,
    content: "hello",
    timestamp: "2026-12-15T10:00:00Z",
    author: { id: "9", username: "maya" },
    ...overrides,
  });

  it("keeps people and webhooks, drops bots, system messages and empty text", () => {
    assert.ok(isUserFeedback(message({})));
    assert.ok(isUserFeedback(message({ author: { id: "9", username: "form", bot: true }, webhook_id: "5" })));
    assert.ok(!isUserFeedback(message({ author: { id: "9", username: "bot", bot: true } })));
    assert.ok(!isUserFeedback(message({ type: 7 })));
    assert.ok(!isUserFeedback(message({ content: "   " })));
  });

  it("turns a moment into a snowflake that sorts like Discord ids", () => {
    const earlier = BigInt(snowflakeAt(new Date("2026-12-14T00:00:00Z")));
    const later = BigInt(snowflakeAt(new Date("2026-12-21T00:00:00Z")));
    assert.ok(later > earlier);
    assert.equal(snowflakeAt(new Date("2000-01-01T00:00:00Z")), "0");
  });

  it("starts at the end of the week and pages back past its start", async () => {
    const weekEnd = snowflakeAt(new Date("2026-12-21T00:00:00Z"));
    const newer = Array.from({ length: 100 }, (_, i) =>
      message({ id: String(1000 - i), timestamp: `2026-12-1${i < 50 ? 6 : 5}T10:00:00Z` }),
    );
    const older = [
      message({ id: "800", timestamp: "2026-12-14T09:00:00Z" }),
      message({ id: "799", timestamp: "2026-12-10T09:00:00Z" }),
    ];
    const requested: string[] = [];
    const fetchImpl = (async (url: string | URL | Request) => {
      const value = String(url);
      requested.push(value);
      if (!value.includes("/messages")) {
        return Response.json({ id: "42", guild_id: "7" });
      }
      return Response.json(value.includes(`before=${weekEnd}`) ? newer : older);
    }) as typeof fetch;

    const connector = createDiscordConnector({ token: "t", channelId: "42", fetchImpl });
    const items = await connector.fetchWeek("2026-W51");
    assert.equal(items.length, 101);
    assert.equal(items[0]?.sourceId, "800");
    assert.equal(items[0]?.url, "https://discord.com/channels/7/42/800");
    assert.ok(requested[1]?.includes(`before=${weekEnd}`), "first page starts at the end of the week");
  });

  it("refuses to report a partial week when the page limit is hit", async () => {
    let next = 10_000;
    const fetchImpl = (async (url: string | URL | Request) => {
      if (!String(url).includes("/messages")) {
        return Response.json({ id: "42", guild_id: "7" });
      }
      return Response.json(
        Array.from({ length: 100 }, () => message({ id: String(next--), timestamp: "2026-12-18T10:00:00Z" })),
      );
    }) as typeof fetch;
    const connector = createDiscordConnector({ token: "t", channelId: "42", fetchImpl });
    await assert.rejects(connector.fetchWeek("2026-W51"), /incomplete/);
  });
});

describe("email CSV", () => {
  it("keeps valid rows and reports invalid ones with line numbers", () => {
    const csv = [
      "message_id,received_at,from_email,from_name,subject,body",
      '<a@x>,2026-12-15T10:00:00Z,maya@northwind.example,Maya,Login,"Line one\nline two"',
      "<b@x>,not-a-date,maya@northwind.example,Maya,Login,Body",
      "<c@x>,2026-12-15T10:00:00Z,not-an-email,Maya,Login,Body",
    ].join("\n");
    const { rows, rejected } = parseEmailCsv(csv);
    assert.equal(rows.length, 1);
    assert.equal(rows[0]?.body, "Line one\nline two");
    assert.deepEqual(
      rejected.map((r) => r.line),
      [4, 5], // physical lines: the first row's quoted field spans lines 2 and 3
    );
    const firstRow = rows[0];
    assert.ok(firstRow);
    assert.equal(mapEmailRow(firstRow).author, "maya@northwind.example");
  });
});

describe("normalize", () => {
  const raw = (overrides: Partial<RawFeedback> = {}): RawFeedback => ({
    source: "email",
    sourceId: "<id@mail.example>",
    author: "maya@northwind.example",
    createdAt: "2026-12-15T10:00:00Z",
    title: "Login",
    body: "Safari login times out.",
    url: null,
    ...overrides,
  });

  it("hashes unsafe ids, keeps safe ones", () => {
    assert.match(feedbackId(raw()), /^em-[0-9a-f]{16}$/);
    assert.equal(feedbackId({ source: "github", sourceId: "128" }), "gh-128");
  });

  it("attributes, cleans and validates", () => {
    const result = normalize(raw(), "2026-W51", directory);
    assert.ok(result.ok);
    assert.equal(result.item.tier, "enterprise");
    assert.equal(result.item.text, "Login\n\nSafari login times out.");
  });

  it("reports invalid items instead of throwing", () => {
    assert.deepEqual(normalize(raw({ body: " ", title: null }), "2026-W51", directory), {
      ok: false,
      reason: "empty text",
    });
    const badDate = normalize(raw({ createdAt: "yesterday" }), "2026-W51", directory);
    assert.equal(badDate.ok, false);
  });
});

describe("collectWeek", () => {
  it("keeps working sources when one fails, and dedupes ids", async () => {
    const item = (sourceId: string): RawFeedback => ({
      source: "github",
      sourceId,
      author: "maya-dev",
      createdAt: "2026-12-15T10:00:00Z",
      title: null,
      body: `Feedback ${sourceId}`,
      url: null,
    });
    const working: FeedbackConnector = {
      source: "github",
      name: "ok",
      fetchWeek: async () => [item("1"), item("1"), item("2")],
    };
    const broken: FeedbackConnector = {
      source: "discord",
      name: "broken",
      fetchWeek: async () => {
        throw new Error("401 Unauthorized");
      },
    };
    const result = await collectWeek([working, broken], "2026-W51", directory);
    assert.deepEqual(
      result.items.map((i) => i.id),
      ["gh-1", "gh-2"],
    );
    assert.equal(result.sources.find((s) => s.name === "broken")?.error, "401 Unauthorized");
    assert.equal(result.items[0]?.tier, "enterprise");
  });
});
