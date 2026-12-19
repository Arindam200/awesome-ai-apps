import { z } from "zod";
import { type WeekId, weekRange } from "../domain/week";
import { requestJson } from "../lib/http";
import type { FeedbackConnector, RawFeedback } from "./types";

/**
 * Reads one Discord channel through the REST API (no gateway connection, no bot process). The bot
 * only needs View Channel and Read Message History on that channel.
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

      // Messages come newest first; page backwards until we pass the start of the week.
      const items: RawFeedback[] = [];
      let before: string | null = null;
      for (let page = 0; page < MAX_PAGES; page++) {
        const params = new URLSearchParams({ limit: String(PAGE_SIZE) });
        if (before) {
          params.set("before", before);
        }
        const url = `${API_ROOT}/channels/${options.channelId}/messages?${params}`;
        const messages = z.array(DiscordMessageSchema).parse((await get<unknown>(url)).data);
        for (const message of messages) {
          const created = new Date(message.timestamp);
          if (created >= start && created < end && isUserFeedback(message)) {
            items.push(mapDiscordMessage(message, location));
          }
        }
        const oldest = messages.at(-1);
        if (!oldest || messages.length < PAGE_SIZE || new Date(oldest.timestamp) < start) {
          break;
        }
        before = oldest.id;
      }
      return items.reverse();
    },
  };
}
