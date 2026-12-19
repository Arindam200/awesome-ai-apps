import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { z } from "zod";
import { type FeedbackItem, FeedbackItemSchema } from "../domain/feedback";
import { compareWeeks, WEEK_ID_PATTERN, type WeekId } from "../domain/week";

/**
 * Prepared history: earlier weeks of already-normalized feedback, one `<week>.json` file per week.
 * It gives the spike check something to compare the live week against on day one.
 */

export async function listHistoryWeeks(dir: string): Promise<WeekId[]> {
  let entries: string[];
  try {
    entries = await readdir(dir);
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      return [];
    }
    throw error;
  }
  return entries
    .filter((name) => name.endsWith(".json"))
    .map((name) => name.slice(0, -".json".length))
    .filter((name) => WEEK_ID_PATTERN.test(name))
    .sort(compareWeeks);
}

export async function loadHistoryWeek(dir: string, week: WeekId): Promise<FeedbackItem[]> {
  const raw: unknown = JSON.parse(await readFile(join(dir, `${week}.json`), "utf8"));
  const items = z.array(FeedbackItemSchema).parse(raw);
  const wrongWeek = items.find((item) => item.week !== week);
  if (wrongWeek) {
    throw new Error(`History file ${week}.json contains item ${wrongWeek.id} from ${wrongWeek.week}`);
  }
  return items;
}
