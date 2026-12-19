import { appendFile, mkdir, readFile } from "node:fs/promises";
import { dirname } from "node:path";
import { draftMarker, type Publisher } from "./types";

/** Offline publisher: appends approved tickets to a Markdown file instead of calling GitHub. */
export function createLocalPublisher(path: string): Publisher {
  return {
    name: `local file ${path}`,
    async publish(draft) {
      const marker = draftMarker(draft.draftId);
      const existing = await readFile(path, "utf8").catch((error: NodeJS.ErrnoException) => {
        if (error.code === "ENOENT") {
          return "";
        }
        throw error;
      });
      if (!existing.includes(marker)) {
        await mkdir(dirname(path), { recursive: true });
        const labels = draft.labels.map((label) => `\`${label}\``).join(" ");
        await appendFile(
          path,
          `\n${marker}\n# ${draft.title}\n\nLabels: ${labels}\n\n${draft.bodyMarkdown}\n`,
        );
      }
      return { url: null };
    },
  };
}
