import type { DiscordMessage } from "../../src/ingest/discord";
import type { EmailRow } from "../../src/ingest/email-csv";
import type { GitHubIssue } from "../../src/ingest/github";
import type { PlannedItem } from "./plan";

/**
 * Renders planned items into each source's own format: GitHub issues as the REST API returns them,
 * Discord messages as a webhook posts them, and support email as CSV rows.
 */

/** Sample GitHub links point at example.com; Discord sample ids are made up and resolve to nothing. */
export const SAMPLE_ISSUES_URL = "https://example.com/tickbento/issues";
export const SAMPLE_GUILD_ID = "100000000000000001";
export const SAMPLE_CHANNEL_ID = "100000000000000002";
const DISCORD_EPOCH_MS = 1_420_070_400_000n;

/** A customer without a known GitHub handle still has some login; derive one from their email. */
function githubLogin(item: PlannedItem): string {
  if (!item.customer) {
    return item.unknownHandle;
  }
  return item.customer.github ?? (item.customer.email.split("@")[0] ?? "user").replace(/\./g, "-");
}

export function renderGitHubIssue(item: PlannedItem, number: number): GitHubIssue {
  const title = item.title ?? item.body.slice(0, 60);
  // Exactly how GitHub renders Tickbento's feedback form; the account email attributes the report.
  const body = `### What happened?\n\n${item.body}\n\n### Account email\n\n${item.customer?.email ?? "_No response_"}`;
  return {
    number,
    title,
    body,
    html_url: `${SAMPLE_ISSUES_URL}/${number}`,
    created_at: item.createdAt.toISOString(),
    user: { login: githubLogin(item) },
    labels: [{ name: "feedback" }],
  };
}

/** A Discord snowflake for the given time; `sequence` keeps ids unique within the same millisecond. */
export function snowflake(date: Date, sequence: number): string {
  return (((BigInt(date.getTime()) - DISCORD_EPOCH_MS) << 22n) | BigInt(sequence & 0xfff)).toString();
}

export function renderDiscordMessage(item: PlannedItem, sequence: number): DiscordMessage {
  return {
    id: snowflake(item.createdAt, sequence),
    type: 0,
    content: item.body,
    timestamp: item.createdAt.toISOString(),
    author: {
      id: String(900_000_000_000_000_000n + BigInt(sequence)),
      username: item.customer?.discord ?? item.unknownHandle,
      bot: true,
    },
    webhook_id: "100000000000000003",
  };
}

export function renderEmailRow(item: PlannedItem, sequence: number): EmailRow {
  const fromEmail = item.customer?.email ?? `${item.unknownHandle}@mail.example`;
  const fromName = item.customer
    ? (item.customer.email
        .split("@")[0]
        ?.split(".")
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(" ") ?? "")
    : "";
  return {
    message_id: `<demo-${item.week}-${String(sequence).padStart(4, "0")}@mail.tickbento.example>`,
    received_at: item.createdAt.toISOString(),
    from_email: fromEmail,
    from_name: fromName,
    subject: item.title ?? "",
    body: item.body,
  };
}
