import { readFile } from "node:fs/promises";
import { join } from "node:path";
import {
  type OmegaDurableTaskJournalStore,
  SqliteOmegaDurableTaskJournalStore,
} from "@future-agi/omega-core";
import { z } from "zod";
import { createNebiusEmbedder, type TextEmbedder } from "../ai/embeddings";
import { createModelClient, type ModelClient } from "../ai/models";
import { ConfigError, type GitHubEnv, loadDiscordEnv, loadGitHubEnv, loadModelEnv } from "../config/env";
import { type Database, openDatabase } from "../db/connection";
import { EmbeddingCache } from "../db/embedding-cache";
import type { RunMode, RunRecord } from "../db/run-repo";
import { SettingsRepository } from "../db/settings-repo";
import { weekOf } from "../domain/week";
import { createGitHubKnowledge, createOfflineKnowledge, type KnowledgeSource } from "../grounding/knowledge";
import { createDiscordConnector } from "../ingest/discord";
import { createEmailCsvConnector } from "../ingest/email-csv";
import { createGitHubConnector, DEFAULT_FEEDBACK_LABEL } from "../ingest/github";
import { createOfflineDiscordConnector, createOfflineGitHubConnector } from "../ingest/offline";
import type { FeedbackConnector } from "../ingest/types";
import { log } from "../lib/logger";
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
  /** Live mode reads email only from a file you configured, never from the bundled demo export. */
  readonly emailCsvConfigured: boolean;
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
    emailCsvConfigured: Boolean(process.env.EMAIL_CSV_PATH?.trim()),
    sampleGitHub: join(dataDir, "live-week", "github-issues.json"),
    sampleDiscord: join(dataDir, "live-week", "discord-messages.json"),
    sampleOpenIssues: join(dataDir, "live-week", "open-issues.json"),
    sampleDocsDir: join(dataDir, "demo-repo", "docs"),
  };
}

/**
 * Theme centroids are stored as vectors of one embedding model. Mixing models in one database would
 * compare vectors from different spaces (or of different lengths), so a change of model is refused.
 */
export function assertEmbeddingModel(settings: SettingsRepository, model: string, hasThemes = false): void {
  const stored = settings.get("embedding_model");
  if (stored === null) {
    if (hasThemes) {
      // A database from before this check: its model was never recorded, so the current one is assumed.
      log.warn(
        "Recording the embedding model for existing themes; start a new database if they used another model",
        {
          model,
        },
      );
    }
    settings.set("embedding_model", model);
  } else if (stored !== model) {
    throw new ConfigError(
      `This database was built with embedding model "${stored}", but EMBEDDING_MODEL is "${model}". ` +
        "Switch back, or point FEEDBACK_DB_PATH at a new database file to start fresh with the new model.",
    );
  }
}

const DATASET_KEY = "dataset";

/**
 * Which feedback a run reads: "demo" for the bundled example week, or "github:owner/repo" for a live
 * repository. History runs only load the spike baseline, so they belong to whichever dataset they join.
 */
export function datasetFor(mode: RunMode): string | null {
  if (mode === "history") {
    return null;
  }
  return mode === "offline" ? "demo" : `github:${loadGitHubEnv().GITHUB_REPO.toLowerCase()}`;
}

const describeDataset = (dataset: string) =>
  dataset === "demo" ? "the demo data" : `live feedback from ${dataset.slice("github:".length)}`;

/**
 * A database from before the dataset was recorded: take it from its demo and live runs, all of them.
 * One that already mixes datasets can't be made safe, so it is refused.
 */
function inferDataset(runs: readonly RunRecord[]): string | null {
  const found = new Set<string>();
  for (const run of runs) {
    if (run.mode === "offline") {
      found.add("demo");
    }
    const github = run.mode === "live" ? run.sources.find((s) => s.name.startsWith("GitHub ")) : undefined;
    if (github) {
      found.add(`github:${github.name.slice("GitHub ".length).toLowerCase()}`);
    }
  }
  if (found.size > 1) {
    throw new ConfigError(
      `This database already mixes ${[...found].map(describeDataset).join(" and ")} from before datasets were kept apart. ` +
        'Point FEEDBACK_DB_PATH in .env at a new file (for example "data/live.db") and restart.',
    );
  }
  return [...found][0] ?? null;
}

/**
 * One database holds one dataset. Themes, spike baselines and drafts are shared by every run in it, so
 * demo feedback (or another repository's) must never reach a live run or be published to GITHUB_REPO.
 * A run for another dataset is refused with the fix. Read-only: preflight checks use this.
 */
export function checkDataset(db: Database, runs: readonly RunRecord[], dataset: string | null): void {
  if (dataset === null) {
    return;
  }
  const stored = new SettingsRepository(db).get(DATASET_KEY) ?? inferDataset(runs);
  if (stored === null || stored === dataset) {
    return;
  }
  throw new ConfigError(
    `This database holds ${describeDataset(stored)}, so ${describeDataset(dataset)} can't be mixed into it. ` +
      `Point FEEDBACK_DB_PATH in .env at another file (for example "data/${dataset === "demo" ? "demo" : "live"}.db") and restart, or switch back.`,
  );
}

/**
 * Checks the dataset and claims it; called just before a run first stores feedback. The claim is one
 * atomic insert-if-absent, so if two processes race for an empty database, only the first claim
 * sticks and the other run is refused.
 */
export function assertDataset(db: Database, runs: readonly RunRecord[], dataset: string | null): void {
  checkDataset(db, runs, dataset);
  if (dataset !== null && new SettingsRepository(db).setIfAbsent(DATASET_KEY, dataset) !== dataset) {
    checkDataset(db, runs, dataset); // another process claimed it first: throws with the fix
  }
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
  // Omega names the Future AGI project after each agent unless told otherwise; keep every run together.
  process.env.FI_PROJECT_NAME ??= "feedback-to-ship";
  const db = openDatabase(paths.database);
  try {
    const hasThemes = db.prepare("SELECT 1 FROM themes LIMIT 1").get() !== undefined;
    assertEmbeddingModel(new SettingsRepository(db), env.EMBEDDING_MODEL, hasThemes);
  } catch (error) {
    db.close();
    throw error;
  }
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
  ];
  if (paths.emailCsvConfigured) {
    connectors.push(createEmailCsvConnector(paths.emailCsv));
  }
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
