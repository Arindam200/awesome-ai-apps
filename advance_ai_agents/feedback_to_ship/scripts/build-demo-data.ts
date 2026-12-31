/**
 * Builds the demo dataset for "Tickbento", a fictional task app (its public demo repo is Shivam-Katare/tickbento):
 *   data/customers.csv              CRM export (who is on which plan)
 *   data/history/<week>.json        3 earlier weeks of normalized feedback (the spike baseline)
 *   data/support-email.csv          support inbox export, all 4 weeks
 *   data/live-week/github-issues.json, discord-messages.json, open-issues.json
 *                                   the live week, as the GitHub and Discord APIs return it
 *   data/eval-labels.json           ground truth for `npm run eval`
 *
 * Deterministic: the same seed always produces the same files.
 * Run: npm run demo:data [-- --live-week 2026-W51]
 */
import { mkdir, readdir, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { parseArgs } from "node:util";
import { stringify } from "csv-stringify/sync";
import type { FeedbackItem } from "../src/domain/feedback";
import { WeekIdSchema } from "../src/domain/week";
import { CustomerDirectory } from "../src/ingest/customers";
import { mapDiscordMessage } from "../src/ingest/discord";
import { mapEmailRow } from "../src/ingest/email-csv";
import { mapGitHubIssue } from "../src/ingest/github";
import { normalize } from "../src/ingest/normalize";
import { SAMPLE_REPO } from "../src/ingest/offline";
import type { RawFeedback } from "../src/ingest/types";
import { DEMO_CUSTOMERS } from "./demo/customers";
import { buildLabels, type LabeledItem } from "./demo/labels";
import { demoWeeks, type PlannedItem, planDataset } from "./demo/plan";
import { SeededRandom } from "./demo/random";
import {
  renderDiscordMessage,
  renderEmailRow,
  renderGitHubIssue,
  SAMPLE_CHANNEL_ID,
  SAMPLE_GUILD_ID,
  SAMPLE_ISSUES_URL,
} from "./demo/render";
import { TRACKED_ISSUES } from "./demo/themes";

const SEED = 20_261_219;
const DATA_DIR = join(import.meta.dirname, "..", "data");

const { values } = parseArgs({ options: { "live-week": { type: "string", default: "2026-W51" } } });
const liveWeek = WeekIdSchema.parse(values["live-week"]);

const customersCsv = stringify(
  DEMO_CUSTOMERS.map((c) => ({
    account_id: c.accountId,
    company: c.company,
    plan: c.plan,
    email: c.email,
    github: c.github ?? "",
    discord: c.discord ?? "",
  })),
  { header: true },
);
const directory = CustomerDirectory.fromCsv(customersCsv);
const planned = planDataset(liveWeek, new SeededRandom(SEED));

// The team's tracked issues come first in the demo repo, so feedback issues are numbered after them.
const openIssues = TRACKED_ISSUES.map((issue, i) => ({
  number: i + 1,
  title: issue.title,
  body: issue.body,
  html_url: `${SAMPLE_ISSUES_URL}/${i + 1}`,
  created_at: new Date(Date.UTC(2026, 9, 1 + i)).toISOString(),
  user: { login: "tickbento-team" },
  labels: issue.labels.map((name) => ({ name })),
}));

const githubIssues: ReturnType<typeof renderGitHubIssue>[] = [];
const discordMessages: ReturnType<typeof renderDiscordMessage>[] = [];
const emailRows: ReturnType<typeof renderEmailRow>[] = [];
const labeled: LabeledItem[] = [];
const historyByWeek = new Map<string, FeedbackItem[]>();

/** Renders one item in its source's format and returns what the matching connector would read. */
function render(plan: PlannedItem, sequence: number): RawFeedback {
  const isLive = plan.week === liveWeek;
  switch (plan.source) {
    case "github": {
      const issue = renderGitHubIssue(plan, openIssues.length + 1 + sequence);
      if (isLive) {
        githubIssues.push(issue);
      }
      return mapGitHubIssue(issue, SAMPLE_REPO);
    }
    case "discord": {
      const message = renderDiscordMessage(plan, sequence);
      if (isLive) {
        discordMessages.push(message);
      }
      return mapDiscordMessage(message, { guildId: SAMPLE_GUILD_ID, channelId: SAMPLE_CHANNEL_ID });
    }
    case "email": {
      // The inbox export holds every week, like a real help-desk export would.
      const row = renderEmailRow(plan, sequence);
      emailRows.push(row);
      return mapEmailRow(row);
    }
  }
}

planned.forEach((plan, sequence) => {
  const result = normalize(render(plan, sequence), plan.week, directory);
  if (!result.ok) {
    throw new Error(`Demo item ${sequence} failed validation: ${result.reason}`);
  }
  labeled.push({ plan, item: result.item });
  if (plan.week !== liveWeek) {
    const items = historyByWeek.get(plan.week) ?? [];
    items.push(result.item);
    historyByWeek.set(plan.week, items);
  }
});

const json = (value: unknown) => `${JSON.stringify(value, null, 2)}\n`;
const historyDir = join(DATA_DIR, "history");
const liveDir = join(DATA_DIR, "live-week");
await mkdir(historyDir, { recursive: true });
await mkdir(liveDir, { recursive: true });
// Remove history from earlier runs (e.g. a different --live-week) so stale weeks can't leak in.
for (const name of await readdir(historyDir)) {
  if (name.endsWith(".json")) {
    await rm(join(historyDir, name));
  }
}

await writeFile(join(DATA_DIR, "customers.csv"), customersCsv);
for (const [week, items] of historyByWeek) {
  await writeFile(join(historyDir, `${week}.json`), json(items));
}
await writeFile(join(DATA_DIR, "support-email.csv"), stringify(emailRows, { header: true }));
await writeFile(join(liveDir, "github-issues.json"), json(githubIssues));
await writeFile(join(liveDir, "open-issues.json"), json(openIssues));
await writeFile(
  join(liveDir, "discord-messages.json"),
  json({ guildId: SAMPLE_GUILD_ID, channelId: SAMPLE_CHANNEL_ID, messages: discordMessages }),
);
await writeFile(join(DATA_DIR, "eval-labels.json"), json(buildLabels(liveWeek, labeled)));

const perWeek = demoWeeks(liveWeek).map(
  (week) => `${week}: ${labeled.filter((l) => l.plan.week === week).length}`,
);
console.log(`Demo data written to ${DATA_DIR}`);
console.log(`  items per week   ${perWeek.join(", ")}`);
console.log(`  live week        github ${githubIssues.length}, discord ${discordMessages.length}`);
console.log(`  emails (4 weeks) ${emailRows.length}`);
console.log(`  customers        ${DEMO_CUSTOMERS.length}`);
