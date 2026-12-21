import { createOpenAIEmbedder } from "@future-agi/omega-core";
import { z } from "zod";
import type { EmbeddingCache } from "../db/embedding-cache";
import { textFingerprint } from "../lib/fingerprint";
import { log } from "../lib/logger";

export const NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1";

/** Embeds texts; implementations cache by content so nothing is embedded twice. */
export interface TextEmbedder {
  embed(texts: readonly string[]): Promise<number[][]>;
}

const CHUNK_SIZE = 32;
const REQUEST_TIMEOUT_MS = 60_000;
const MAX_ATTEMPTS = 3;

/** Known vector lengths; anything else is asked from the API once. */
const KNOWN_DIMENSIONS: Record<string, number> = { "Qwen/Qwen3-Embedding-8B": 4096 };

async function probeDimensions(apiKey: string, model: string): Promise<number> {
  const response = await fetch(`${NEBIUS_BASE_URL}/embeddings`, {
    method: "POST",
    headers: { authorization: `Bearer ${apiKey}`, "content-type": "application/json" },
    body: JSON.stringify({ model, input: "dimension probe" }),
    signal: AbortSignal.timeout(30_000),
  });
  if (!response.ok) {
    throw new Error(`Embedding model ${model} returned HTTP ${response.status}`);
  }
  const parsed = z
    .object({ data: z.array(z.object({ embedding: z.array(z.number()) })).min(1) })
    .parse(await response.json());
  return parsed.data[0]?.embedding.length ?? 0;
}

/**
 * Omega's OpenAI-compatible embedder pointed at Nebius Token Factory. That embedder never throws: on
 * failure it silently returns lexical fallback vectors. Here a fallback is turned into an error, because
 * clustering on fallback vectors would quietly produce wrong themes.
 */
export function createNebiusEmbedder(options: {
  apiKey: string;
  model: string;
  cache: EmbeddingCache;
}): TextEmbedder {
  let embedder: ReturnType<typeof createOpenAIEmbedder> | null = null;
  let fallbackReason: string | null = null;

  async function getEmbedder() {
    if (!embedder) {
      const dimensions =
        KNOWN_DIMENSIONS[options.model] ?? (await probeDimensions(options.apiKey, options.model));
      embedder = createOpenAIEmbedder({
        baseUrl: NEBIUS_BASE_URL,
        apiKey: options.apiKey,
        model: options.model,
        dimensions,
        sendDimensions: false,
        maxBatch: CHUNK_SIZE,
        timeoutMs: REQUEST_TIMEOUT_MS,
        onFallback: (reason) => {
          fallbackReason = reason;
        },
      });
    }
    return embedder;
  }

  /** Embeds one chunk, retrying with a fresh client so a cached fallback vector is never reused. */
  async function embedChunk(chunk: readonly string[]): Promise<number[][]> {
    for (let attempt = 1; ; attempt++) {
      const client = await getEmbedder();
      fallbackReason = null;
      const vectors = await client.embedBatch(chunk);
      if (!fallbackReason) {
        return vectors;
      }
      embedder = null;
      if (attempt >= MAX_ATTEMPTS) {
        throw new Error(
          `Embedding request failed (${fallbackReason}); refusing to cluster on fallback vectors`,
        );
      }
      log.warn("Embedding request failed, retrying", { attempt, reason: fallbackReason });
      await new Promise<void>((resolve) => setTimeout(resolve, 1_000 * 2 ** (attempt - 1)));
    }
  }

  async function embedNow(texts: readonly string[]): Promise<number[][]> {
    const keys = texts.map((text) => textFingerprint(text));
    const cached = options.cache.getMany(keys);
    const missing = [...new Set(keys.filter((key) => !cached.has(key)))];
    const textByKey = new Map(keys.map((key, i) => [key, texts[i] as string]));
    // Chunks are cached as they finish, so a failure later on doesn't lose (or re-pay for) earlier ones.
    for (let start = 0; start < missing.length; start += CHUNK_SIZE) {
      const chunkKeys = missing.slice(start, start + CHUNK_SIZE);
      const vectors = await embedChunk(chunkKeys.map((key) => textByKey.get(key) as string));
      vectors.forEach((vector, i) => {
        const key = chunkKeys[i] as string;
        options.cache.put(key, vector);
        cached.set(key, vector);
      });
    }
    return keys.map((key) => {
      const vector = cached.get(key);
      if (!vector) {
        throw new Error("Embedding missing after fetch");
      }
      return vector;
    });
  }

  // One embedding call at a time: the fallback flag above is shared, so overlapping calls could read
  // each other's failure (or miss their own) and cache fallback vectors.
  let queue: Promise<unknown> = Promise.resolve();

  return {
    embed(texts: readonly string[]): Promise<number[][]> {
      const next = queue.then(() => embedNow(texts));
      queue = next.catch(() => undefined);
      return next;
    },
  };
}
