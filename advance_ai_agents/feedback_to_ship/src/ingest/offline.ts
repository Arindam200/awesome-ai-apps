import { readFile } from "node:fs/promises";
import { z } from "zod";
import { isInWeek, type WeekId } from "../domain/week";
import { type DiscordLocation, DiscordMessageSchema, isUserFeedback, mapDiscordMessage } from "./discord";
import { GitHubIssueSchema, mapGitHubIssue } from "./github";
import type { FeedbackConnector } from "./types";

/**
 * Offline connectors that read saved API responses instead of calling GitHub and Discord. They go
 * through the same mappers as the live connectors, so the offline demo exercises the real parsing.
 */

async function readJson(path: string): Promise<unknown> {
  return JSON.parse(await readFile(path, "utf8"));
}

/** The repo name sample issues are attributed to, so their ids never clash with a live repo's. */
export const SAMPLE_REPO = "sample/tickbento";

export function createOfflineGitHubConnector(path: string): FeedbackConnector {
  return {
    source: "github",
    name: `GitHub sample ${path}`,
    async fetchWeek(week: WeekId) {
      const issues = z.array(GitHubIssueSchema).parse(await readJson(path));
      return issues
        .filter((issue) => issue.pull_request === undefined && isInWeek(new Date(issue.created_at), week))
        .map((issue) => mapGitHubIssue(issue, SAMPLE_REPO));
    },
  };
}

const DiscordSampleSchema = z.object({
  guildId: z.string().nullable(),
  channelId: z.string(),
  messages: z.array(DiscordMessageSchema),
});

export function createOfflineDiscordConnector(path: string): FeedbackConnector {
  return {
    source: "discord",
    name: `Discord sample ${path}`,
    async fetchWeek(week: WeekId) {
      const sample = DiscordSampleSchema.parse(await readJson(path));
      const location: DiscordLocation = { guildId: sample.guildId, channelId: sample.channelId };
      return sample.messages
        .filter((message) => isInWeek(new Date(message.timestamp), week) && isUserFeedback(message))
        .map((message) => mapDiscordMessage(message, location));
    },
  };
}
