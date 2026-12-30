import { z } from "zod";
import { type WeekId, weekRange } from "../domain/week";
import { requestJson } from "../lib/http";
import type { FeedbackConnector, RawFeedback } from "./types";

/**
 * Reads one Discord channel through the REST API (no gateway connection, no bot process). The bot
 * needs View Channel and Read Message History on that channel, and the Message Content intent turned on
 * in the Developer Portal (Bot → Privileged Gateway Intents; Discord asks bots in 100+ servers to apply
 * for it). Without that intent Discord sends every message with empty text.
 */

const API_ROOT = "https://discord.com/api/v10";
const PAGE_SIZE = 100;
const MAX_PAGES = 50;
/** Regular messages and replies; joins, pins and other system messages are skipped. */
const USER_MESSAGE_TYPES = new Set([0, 19]);

export const DiscordMessageSchema = z.object({
  id: z.string().regex(/^\d+$/),
  type: z.number().int(),
  content: z.string(),
  timestamp: z.iso.datetime({ offset: true }),
  author: z.object({
    id: z.string(),
    username: z.string(),
    global_name: z.string().nullish(),
    bot: z.boolean().optional(),
  }),
  /** Set when a webhook posted the message (forms and support bridges post this way). */
  webhook_id: z.string().optional(),
});
export type DiscordMessage = z.infer<typeof DiscordMessageSchema>;

const ChannelSchema = z.object({ id: z.string(), guild_id: z.string().optional() });

export interface DiscordLocation {
  readonly guildId: string | null;
  readonly channelId: string;
}

/** Real bots (other than webhooks) and system messages aren't user feedback. */
export function isUserFeedback(message: DiscordMessage): boolean {
  if (!USER_MESSAGE_TYPES.has(message.type)) {
    return false;
  }
  if (message.author.bot && !message.webhook_id) {
    return false;
  }
  return message.content.trim().length > 0;
}

export function mapDiscordMessage(message: DiscordMessage, location: DiscordLocation): RawFeedback {
  const url = location.guildId
    ? `https://discord.com/channels/${location.guildId}/${location.channelId}/${message.id}`
    : null;
  return {
    source: "discord",
    sourceId: message.id,
    author: message.author.username,
    createdAt: message.timestamp,
    title: null,
    body: message.content,
    url,
  };
}

const DISCORD_EPOCH_MS = 1_420_070_400_000n;

/** The smallest Discord message id at a moment in time; `before` it means "older than that moment". */
export function snowflakeAt(date: Date): string {
  const ms = BigInt(Math.max(date.getTime(), Number(DISCORD_EPOCH_MS)));
  return ((ms - DISCORD_EPOCH_MS) << 22n).toString();
}

export interface DiscordConnectorOptions {
  readonly token: string;
  readonly channelId: string;
  readonly fetchImpl?: typeof fetch;
}

export function createDiscordConnector(options: DiscordConnectorOptions): FeedbackConnector {
  const headers = { authorization: `Bot ${options.token}`, "user-agent": "feedback-to-ship (bot, v0.1)" };
  const get = <T>(url: string) => requestJson<T>(url, { headers, fetchImpl: options.fetchImpl });

  return {
    source: "discord",
    name: `Discord channel ${options.channelId}`,
    async fetchWeek(week: WeekId): Promise<RawFeedback[]> {
      const { start, end } = weekRange(week);
      const channel = ChannelSchema.parse(
        (await get<unknown>(`${API_ROOT}/channels/${options.channelId}`)).data,
      );
      const location: DiscordLocation = { guildId: channel.guild_id ?? null, channelId: options.channelId };

      // Messages come newest first. Start right at the end of the week (a snowflake for that instant),
      // so newer traffic never uses up the page budget, then page back until we pass its start.
      const items: RawFeedback[] = [];
      let blank = 0;
      let before = snowflakeAt(end);
      let complete = false;
      for (let page = 0; page < MAX_PAGES; page++) {
        const params = new URLSearchParams({ limit: String(PAGE_SIZE), before });
        const url = `${API_ROOT}/channels/${options.channelId}/messages?${params}`;
        const messages = z.array(DiscordMessageSchema).parse((await get<unknown>(url)).data);
        for (const message of messages) {
          const created = new Date(message.timestamp);
          if (created < start || created >= end) {
            continue;
          }
          if (isUserFeedback(message)) {
            items.push(mapDiscordMessage(message, location));
          } else if (
            USER_MESSAGE_TYPES.has(message.type) &&
            !(message.author.bot && !message.webhook_id) &&
            message.content.trim() === ""
          ) {
            blank++;
          }
        }
        const oldest = messages.at(-1);
        if (!oldest || messages.length < PAGE_SIZE || new Date(oldest.timestamp) < start) {
          complete = true;
          break;
        }
        before = oldest.id;
      }
      if (!complete) {
        throw new Error(
          `Discord feedback for ${week} is incomplete: stopped after ${MAX_PAGES} pages of messages`,
        );
      }
      // Messages arrived but none had text: the bot can't read message content, so say so instead of
      // reporting a quiet week. (A few image-only messages among real ones are normal.)
      if (items.length === 0 && blank > 0) {
        throw new Error(
          `Discord returned ${blank} message(s) for ${week} with no text. Turn on the Message Content intent for the bot (Developer Portal → Bot → Privileged Gateway Intents) and run again.`,
        );
      }
      return items.reverse();
    },
  };
}
