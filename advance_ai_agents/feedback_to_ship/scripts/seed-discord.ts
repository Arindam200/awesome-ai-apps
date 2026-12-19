/**
 * Posts this week's Discord feedback into the demo server's #feedback channel through a webhook, each
 * message under its user's name, the way a community channel looks in a busy week. The pipeline then
 * reads the channel with the bot token, exactly like it would on a real server.
 *
 * Safe to re-run: messages already in the channel (same name and text) are skipped. Messages are sent
 * one every 2.5 seconds to stay under Discord's webhook rate limit.
 *
 * Needs DISCORD_WEBHOOK_URL (to post) plus DISCORD_BOT_TOKEN and DISCORD_CHANNEL_ID (to check).
 * Run: npm run demo:seed-discord             (add `-- --dry-run` to only print the plan)
 */
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { parseArgs } from "node:util";
import { z } from "zod";
import { ConfigError, loadDiscordEnv } from "../src/config/env";
import { DiscordMessageSchema } from "../src/ingest/discord";
import { requestJson } from "../src/lib/http";

const API_ROOT = "https://discord.com/api/v10";
const SEND_DELAY_MS = 2_500;
const WEBHOOK_URL = /^https:\/\/(?:discord|discordapp)\.com\/api\/webhooks\/\d+\/[\w-]+$/;

const SampleSchema = z.object({ messages: z.array(DiscordMessageSchema) });
const WebhookSchema = z.object({ channel_id: z.string() });

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const key = (username: string, content: string) => `${username}\n${content.trim()}`;

function webhookUrl(): string {
  const url = process.env.DISCORD_WEBHOOK_URL?.trim() ?? "";
  if (!WEBHOOK_URL.test(url)) {
    throw new ConfigError(
      "DISCORD_WEBHOOK_URL is missing or not a Discord webhook URL. In #feedback: Edit Channel → Integrations → " +
        "Webhooks → New Webhook → Copy Webhook URL, then add it to .env.",
    );
  }
  return url;
}

async function main(): Promise<void> {
  const { values } = parseArgs({ options: { "dry-run": { type: "boolean", default: false } } });
  const dryRun = values["dry-run"];
  const env = loadDiscordEnv();
  const hook = webhookUrl();
  const botHeaders = { authorization: `Bot ${env.DISCORD_BOT_TOKEN}` };

  // The webhook must post into the channel the bot reads, or the pipeline would never see the messages.
  const webhook = WebhookSchema.parse((await requestJson<unknown>(hook)).data);
  if (webhook.channel_id !== env.DISCORD_CHANNEL_ID) {
    throw new ConfigError("DISCORD_WEBHOOK_URL posts to a different channel than DISCORD_CHANNEL_ID.");
  }

  const existing = new Set(
    z
      .array(DiscordMessageSchema)
      .parse(
        (
          await requestJson<unknown>(`${API_ROOT}/channels/${env.DISCORD_CHANNEL_ID}/messages?limit=100`, {
            headers: botHeaders,
          })
        ).data,
      )
      .map((message) => key(message.author.username, message.content)),
  );

  const sampleFile = join(import.meta.dirname, "..", "data", "live-week", "discord-messages.json");
  const sample = SampleSchema.parse(JSON.parse(await readFile(sampleFile, "utf8")));
  const messages = [...sample.messages].sort((a, b) => a.timestamp.localeCompare(b.timestamp));

  let sent = 0;
  for (const message of messages) {
    const username = message.author.username;
    if (existing.has(key(username, message.content))) {
      console.log(`skip (exists)  ${username}: ${message.content.slice(0, 60)}`);
      continue;
    }
    console.log(`${dryRun ? "[dry run] would post" : "post"}  ${username}: ${message.content.slice(0, 60)}`);
    if (!dryRun) {
      // `wait=true` makes Discord confirm the message was stored before we move on.
      await requestJson(`${hook}?wait=true`, {
        method: "POST",
        body: { content: message.content, username, allowed_mentions: { parse: [] } },
        maxRetries: 0,
      });
      sent++;
      await sleep(SEND_DELAY_MS);
    }
  }
  console.log(`\n${dryRun ? "Dry run done" : `Posted ${sent} messages`} to #feedback.`);
}

main().catch((error: unknown) => {
  console.error(error instanceof ConfigError ? error.message : error);
  process.exitCode = 1;
});
