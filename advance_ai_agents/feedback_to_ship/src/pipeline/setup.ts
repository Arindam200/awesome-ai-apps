import { readFile } from "node:fs/promises";
import { join } from "node:path";
import {
  type OmegaDurableTaskJournalStore,
  SqliteOmegaDurableTaskJournalStore,
} from "@future-agi/omega-core";
import { z } from "zod";
import { createNebiusEmbedder, type TextEmbedder } from "../ai/embeddings";
import { createModelClient, type ModelClient } from "../ai/models";
import { type GitHubEnv, loadDiscordEnv, loadGitHubEnv, loadModelEnv } from "../config/env";
import { type Database, openDatabase } from "../db/connection";
import { EmbeddingCache } from "../db/embedding-cache";
import type { RunMode } from "../db/run-repo";
import { weekOf } from "../domain/week";
import { createGitHubKnowledge, createOfflineKnowledge, type KnowledgeSource } from "../grounding/knowledge";
import { createDiscordConnector } from "../ingest/discord";
import { createEmailCsvConnector } from "../ingest/email-csv";
import { createGitHubConnector, DEFAULT_FEEDBACK_LABEL } from "../ingest/github";
import { createOfflineDiscordConnector, createOfflineGitHubConnector } from "../ingest/offline";
import type { FeedbackConnector } from "../ingest/types";
import { createGitHubPublisher } from "../publishers/github";
import { createLocalPublisher } from "../publishers/local";
import type { Publisher } from "../publishers/types";
import { createRepositories, type Repositories } from "./context";

export interface AppPaths {
  readonly root: string;
  readonly dataDir: string;
  readonly database: string;
  readonly omegaDatabase: string;
  readonly outDir: string;
  readonly historyDir: string;
  readonly customers: string;
  readonly emailCsv: string;
  readonly sampleGitHub: string;
  readonly sampleDiscord: string;
  readonly sampleOpenIssues: string;
  readonly sampleDocsDir: string;
}

export function defaultPaths(root = join(import.meta.dirname, "..", "..")): AppPaths {
  const dataDir = join(root, "data");
  return {
    root,
    dataDir,
    database: process.env.FEEDBACK_DB_PATH ?? join(dataDir, "engine.db"),
    omegaDatabase: join(dataDir, "omega.db"),
    outDir: join(root, "out"),
    historyDir: join(dataDir, "history"),
    customers: process.env.CUSTOMERS_CSV_PATH ?? join(dataDir, "customers.csv"),
    emailCsv: process.env.EMAIL_CSV_PATH ?? join(dataDir, "support-email.csv"),
    sampleGitHub: join(dataDir, "live-week", "github-issues.json"),
    sampleDiscord: join(dataDir, "live-week", "discord-messages.json"),
    sampleOpenIssues: join(dataDir, "live-week", "open-issues.json"),
    sampleDocsDir: join(dataDir, "demo-repo", "docs"),
  };
}

/** Long-lived services shared by every run in this process. */
export interface Services {
  readonly paths: AppPaths;
  readonly db: Database;
  readonly repos: Repositories;
  readonly models: ModelClient;
  readonly embedder: TextEmbedder;
  /** Omega's tool journal, so a resumed run never repeats a tool call that already succeeded. */
  readonly journal: OmegaDurableTaskJournalStore;
  close(): void;
}

export async function openServices(paths = defaultPaths()): Promise<Services> {
  const env = loadModelEnv();
  const db = openDatabase(paths.database);
  const journal = await SqliteOmegaDurableTaskJournalStore.open(paths.omegaDatabase);
  return {
    paths,
    db,
    repos: createRepositories(db),
    models: createModelClient(env.FEEDBACK_MODEL),
    embedder: createNebiusEmbedder({
      apiKey: env.NEBIUS_API_KEY,
      model: env.EMBEDDING_MODEL,
      cache: new EmbeddingCache(db, env.EMBEDDING_MODEL),
    }),
    journal,
    close() {
      journal.close();
      db.close();
    },
  };
}

/** Where feedback comes from, what grounding checks against, and where approved tickets go. */
export interface ModeSetup {
  readonly connectors: FeedbackConnector[];
  readonly knowledge: KnowledgeSource;
  readonly publisher: Publisher;
}

const SAMPLE_DOCS_URL = "https://example.com/tickbento/docs";

function offlineKnowledge(paths: AppPaths): KnowledgeSource {
  return createOfflineKnowledge({
    issuesFile: paths.sampleOpenIssues,
    docsDir: paths.sampleDocsDir,
    docsBaseUrl: SAMPLE_DOCS_URL,
    feedbackLabel: DEFAULT_FEEDBACK_LABEL,
  });
}

function liveSetup(paths: AppPaths, github: GitHubEnv): ModeSetup {
  const connectors: FeedbackConnector[] = [
    createGitHubConnector({
      token: github.GITHUB_TOKEN,
      repo: github.GITHUB_REPO,
      label: github.GITHUB_FEEDBACK_LABEL,
    }),
    createEmailCsvConnector(paths.emailCsv),
  ];
  // Discord is optional in live mode: without its settings the run reads GitHub and email only.
  if (process.env.DISCORD_BOT_TOKEN || process.env.DISCORD_CHANNEL_ID) {
    const discord = loadDiscordEnv();
    connectors.push(
      createDiscordConnector({ token: discord.DISCORD_BOT_TOKEN, channelId: discord.DISCORD_CHANNEL_ID }),
    );
  }
  return {
    connectors,
    knowledge: createGitHubKnowledge({
      token: github.GITHUB_TOKEN,
      repo: github.GITHUB_REPO,
      docsPath: process.env.GITHUB_DOCS_PATH ?? "docs",
      feedbackLabel: github.GITHUB_FEEDBACK_LABEL,
    }),
    publisher: createGitHubPublisher({ token: github.GITHUB_TOKEN, repo: github.GITHUB_REPO }),
  };
}

export function modeSetup(mode: RunMode, paths: AppPaths): ModeSetup {
  if (mode === "live") {
    return liveSetup(paths, loadGitHubEnv());
  }
  const publisher = createLocalPublisher(join(paths.outDir, "published-tickets.md"));
  const connectors =
    mode === "offline"
      ? [
          createOfflineGitHubConnector(paths.sampleGitHub),
          createOfflineDiscordConnector(paths.sampleDiscord),
          createEmailCsvConnector(paths.emailCsv),
        ]
      : [];
  return { connectors, knowledge: offlineKnowledge(paths), publisher };
}

/** The week the offline sample covers: the week of its newest GitHub issue. */
export async function sampleWeek(paths: AppPaths): Promise<string> {
  const issues = z
    .array(z.object({ created_at: z.string() }))
    .min(1)
    .parse(JSON.parse(await readFile(paths.sampleGitHub, "utf8")));
  const newest = issues
    .map((issue) => issue.created_at)
    .sort()
    .at(-1) as string;
  return weekOf(new Date(newest));
}
