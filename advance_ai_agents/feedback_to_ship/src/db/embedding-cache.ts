import type { Database } from "./connection";
import { decodeVector, encodeVector } from "./vectors";

/** Embeddings keyed by a content fingerprint and model, so unchanged text is never embedded twice. */
export class EmbeddingCache {
  constructor(
    private readonly db: Database,
    private readonly model: string,
  ) {}

  getMany(keys: readonly string[]): Map<string, number[]> {
    const found = new Map<string, number[]>();
    const select = this.db.prepare("SELECT vector FROM embeddings WHERE key = ? AND model = ?");
    for (const key of keys) {
      const row = select.get(key, this.model) as { vector: Uint8Array } | undefined;
      if (row) {
        found.set(key, decodeVector(row.vector));
      }
    }
    return found;
  }

  put(key: string, vector: readonly number[]): void {
    this.db
      .prepare("INSERT OR REPLACE INTO embeddings (key, model, vector) VALUES (?, ?, ?)")
      .run(key, this.model, encodeVector(vector));
  }
}
