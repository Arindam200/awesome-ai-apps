import { createHash } from "node:crypto";

/**
 * A stable key for a feedback text. Eval labels are keyed by it rather than by item id, because the
 * same demo feedback gets different ids offline (sample files) and live (real GitHub issue numbers).
 */
export function textFingerprint(text: string): string {
  return createHash("sha256").update(text.trim().replace(/\s+/g, " ")).digest("hex").slice(0, 20);
}
