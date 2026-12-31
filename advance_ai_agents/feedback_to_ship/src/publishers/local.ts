import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import type { TicketDraftRecord } from "../db/ticket-repo";
import { draftMarker, type Publisher } from "./types";

const endMarker = (draftId: string) => `<!-- feedback-to-ship:end:${draftId} -->`;

/** One write at a time per file, so each publish reads what the previous one wrote. */
const queues = new Map<string, Promise<unknown>>();

function oneAtATime<T>(path: string, work: () => Promise<T>): Promise<T> {
  const result = (queues.get(path) ?? Promise.resolve()).then(work, work);
  queues.set(
    path,
    result.catch(() => undefined),
  );
  return result;
}

/**
 * Offline publisher: adds approved tickets to a Markdown file instead of calling GitHub. Each ticket ends
 * with an end marker, and the file is replaced in one step (write a copy, then rename it over), so a
 * ticket is either fully in the file or not at all.
 */
export function createLocalPublisher(path: string): Publisher {
  return {
    name: `local file ${path}`,
    publish: (draft) => oneAtATime(path, () => writeTicket(path, draft)),
  };
}

async function writeTicket(path: string, draft: TicketDraftRecord): Promise<{ url: null }> {
  const marker = draftMarker(draft.draftId);
  const existing = await readFile(path, "utf8").catch((error: NodeJS.ErrnoException) => {
    if (error.code === "ENOENT") {
      return "";
    }
    throw error;
  });
  if (existing.includes(endMarker(draft.draftId))) {
    return { url: null };
  }
  // Tickets written before end markers existed are complete when another ticket follows them. Only
  // the last record can have been cut off; it is written again in full.
  const start = existing.indexOf(marker);
  const isLast = start !== -1 && !existing.includes("<!-- feedback-to-ship:draft:", start + marker.length);
  if (start !== -1 && !isLast) {
    return { url: null };
  }
  const kept = start === -1 ? existing : existing.slice(0, start).replace(/\n$/, "");
  const labels = draft.labels.map((label) => `\`${label}\``).join(" ");
  const record = `\n${marker}\n# ${draft.title}\n\nLabels: ${labels}\n\n${draft.bodyMarkdown}\n${endMarker(draft.draftId)}\n`;
  await mkdir(dirname(path), { recursive: true });
  const temporary = `${path}.tmp`;
  await writeFile(temporary, kept + record);
  await rename(temporary, path);
  return { url: null };
}
