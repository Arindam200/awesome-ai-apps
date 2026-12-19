import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { InMemoryOmegaDurableTaskJournalStore } from "@future-agi/omega-core";
import type { z } from "zod";
import type { TextEmbedder } from "../../src/ai/embeddings";
import type { AgentName, ModelClient, ModelReply } from "../../src/ai/models";
import { openDatabase } from "../../src/db/connection";
import { createRepositories } from "../../src/pipeline/context";
import { defaultPaths, type Services } from "../../src/pipeline/setup";

/**
 * Deterministic stand-ins for the model and the embedder, keyed on topic words. They let the real
 * Omega workflow run end to end in tests with no network and no cost.
 */
const TOPICS = [
  { re: /safari/i, category: "bug", urgency: "p1", summary: "Safari login times out" },
  {
    re: /attach|files .*(gone|disappeared)/i,
    category: "bug",
    urgency: "p0",
    summary: "Attachments deleted after bulk move",
  },
  { re: /csv/i, category: "bug", urgency: "p2", summary: "CSV export misses rows" },
  { re: /dark (mode|theme)/i, category: "feature", urgency: "p2", summary: "Dark mode" },
  { re: /webhook/i, category: "question", urgency: "p2", summary: "Webhook setup" },
  { re: /dashboard/i, category: "bug", urgency: "p2", summary: "Dashboard is slow" },
  { re: /shortcut|'N'|\bN\b/, category: "bug", urgency: "p2", summary: "New-task shortcut broken" },
  { re: /invoice|currency/i, category: "billing", urgency: "p2", summary: "Invoice currency wrong" },
] as const;

const NOISE_DIMENSIONS = 32;

function topicIndex(text: string): number {
  return TOPICS.findIndex((topic) => topic.re.test(text));
}

function between(text: string, tag: string): string {
  const match = new RegExp(`<${tag}>\\n([\\s\\S]*)\\n</${tag}>`).exec(text);
  return match?.[1] ?? text;
}

function hash(text: string): number {
  let value = 0;
  for (const char of text) {
    value = (value * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  }
  return value;
}

export class FakeModel implements ModelClient {
  readonly calls: Record<AgentName, number> = { triage: 0, "theme-namer": 0, "grounding-judge": 0 };

  async runJson<T>(agentName: AgentName, input: string, schema: z.ZodType<T>): Promise<ModelReply<T>> {
    this.calls[agentName]++;
    return {
      value: schema.parse(this.answer(agentName, input)),
      usage: { inputTokens: 100, outputTokens: 20 },
    };
  }

  private answer(agentName: AgentName, input: string): unknown {
    if (agentName === "triage") {
      const text = between(input, "feedback");
      const topic = TOPICS[topicIndex(text)];
      const firstSentence = text.split(/(?<=[.!?])\s+|\n+/)[0] ?? text;
      return {
        category: topic?.category ?? "other",
        urgency: topic?.urgency ?? "p2",
        summary: topic?.summary ?? `Other: ${firstSentence.slice(0, 60)}`,
        exactQuote: firstSentence,
      };
    }
    if (agentName === "theme-namer") {
      return {
        title: between(input, "summaries").split("\n")[0]?.replace(/^- /, "").slice(0, 60) ?? "Theme",
      };
    }
    const reports = between(input, "reports").toLowerCase();
    const existing = between(input, "existing").toLowerCase();
    const matches = ["csv", "webhook"].some((word) => reports.includes(word) && existing.includes(word));
    return { matches, reason: matches ? "same topic" : "different topic" };
  }
}

/** One dimension per topic, plus hashed dimensions that keep unrelated one-off items apart. */
export class FakeEmbedder implements TextEmbedder {
  async embed(texts: readonly string[]): Promise<number[][]> {
    return texts.map((text) => {
      const vector = new Array<number>(TOPICS.length + NOISE_DIMENSIONS).fill(0);
      const topic = topicIndex(text);
      vector[topic >= 0 ? topic : TOPICS.length + (hash(text) % NOISE_DIMENSIONS)] = 1;
      return vector;
    });
  }
}

/** Services over the real demo data files, with an in-memory database and fakes for the AI. */
export function testServices(): Services & { model: FakeModel } {
  const outDir = mkdtempSync(join(tmpdir(), "fts-test-"));
  const paths = { ...defaultPaths(), database: ":memory:", outDir };
  const db = openDatabase(":memory:");
  const model = new FakeModel();
  return {
    paths,
    db,
    repos: createRepositories(db),
    models: model,
    model,
    embedder: new FakeEmbedder(),
    journal: new InMemoryOmegaDurableTaskJournalStore(),
    close() {
      db.close();
    },
  };
}
