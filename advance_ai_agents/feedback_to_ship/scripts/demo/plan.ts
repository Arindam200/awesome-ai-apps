import type { Source } from "../../src/domain/feedback";
import { shiftWeek, type WeekId, weekRange } from "../../src/domain/week";
import { DEMO_CUSTOMERS, type DemoCustomer } from "./customers";
import type { SeededRandom } from "./random";
import { DEMO_THEMES, type DemoTheme, NOISE_ITEMS, type NoiseItem } from "./themes";

/** One feedback item to generate, before it is rendered into a source's own format. */
export interface PlannedItem {
  readonly weekIndex: 0 | 1 | 2 | 3;
  readonly week: WeekId;
  readonly source: Source;
  /** Null for people who aren't in the customer directory. */
  readonly customer: DemoCustomer | null;
  /** The reporter's handle when they aren't a known customer. */
  readonly unknownHandle: string;
  readonly title: string | null;
  readonly body: string;
  readonly createdAt: Date;
  readonly theme: DemoTheme | null;
  readonly noise: NoiseItem | null;
}

const WEEK_MS = 7 * 86_400_000;
const UNKNOWN_REPORTER_SHARE = 0.15;

export function demoWeeks(liveWeek: WeekId): [WeekId, WeekId, WeekId, WeekId] {
  return [shiftWeek(liveWeek, -3), shiftWeek(liveWeek, -2), shiftWeek(liveWeek, -1), liveWeek];
}

/** Every (body, detail) combination of a theme in a seeded order, so no text repeats. */
function textPool(theme: DemoTheme, random: SeededRandom): string[] {
  const combos: string[] = [];
  for (const body of theme.bodies) {
    for (const detail of theme.details) {
      combos.push(detail ? `${body} ${detail}` : body);
    }
  }
  return random.shuffle(combos);
}

function timestampIn(week: WeekId, random: SeededRandom): Date {
  const { start } = weekRange(week);
  // Stay an hour clear of the week boundary so timezone handling can't move an item across weeks.
  return new Date(start.getTime() + 3_600_000 + Math.floor(random.next() * (WEEK_MS - 7_200_000)));
}

/** A source the reporter can actually post on (Discord needs a Discord handle). */
function reachableSource(preferred: Source, customer: DemoCustomer | null): Source {
  if (preferred === "discord" && customer && !customer.discord) {
    return "email";
  }
  return preferred;
}

export function planDataset(liveWeek: WeekId, random: SeededRandom): PlannedItem[] {
  const weeks = demoWeeks(liveWeek);
  const planned: PlannedItem[] = [];
  let unknownCounter = 0;
  const nextUnknown = () => `guest${String(++unknownCounter).padStart(3, "0")}`;

  for (const theme of DEMO_THEMES) {
    const texts = textPool(theme, random);
    const takeText = () => {
      const text = texts.pop();
      if (!text) {
        throw new Error(`Theme ${theme.key} ran out of unique texts; add more bodies or details`);
      }
      return text;
    };
    const eligible = DEMO_CUSTOMERS.filter((c) => !theme.plans || theme.plans.includes(c.plan));

    theme.weeklyReporters.forEach((reporters, index) => {
      const weekIndex = index as PlannedItem["weekIndex"];
      const week = weeks[weekIndex];
      const pool = random.shuffle(eligible);
      for (let i = 0; i < reporters; i++) {
        const isUnknown = !theme.plans && random.next() < UNKNOWN_REPORTER_SHARE;
        const customer = isUnknown ? null : (pool[i % pool.length] ?? null);
        planned.push({
          weekIndex,
          week,
          source: reachableSource(random.weighted(theme.sourceMix), customer),
          customer,
          unknownHandle: nextUnknown(),
          title: random.pick(theme.titles),
          body: takeText(),
          createdAt: timestampIn(week, random),
          theme,
          noise: null,
        });
      }
    });

    if (theme.crossPostInLiveWeek) {
      planned.push(crossPost(planned, theme, takeText(), weeks[3], random));
    }
  }

  for (const item of NOISE_ITEMS) {
    const week = weeks[item.weekIndex];
    planned.push({
      weekIndex: item.weekIndex,
      week,
      source: item.source,
      customer: random.next() < 0.5 ? random.pick(DEMO_CUSTOMERS.filter((c) => c.discord)) : null,
      unknownHandle: nextUnknown(),
      title: item.title,
      body: item.body,
      createdAt: timestampIn(week, random),
      theme: null,
      noise: item,
    });
  }

  return planned.sort((a, b) => a.createdAt.getTime() - b.createdAt.getTime());
}

/**
 * The same customer posting the same complaint on a second channel. The pipeline must count them
 * once, because both items resolve to the same customer account.
 */
function crossPost(
  planned: PlannedItem[],
  theme: DemoTheme,
  body: string,
  liveWeek: WeekId,
  random: SeededRandom,
): PlannedItem {
  const index = planned.findLastIndex((p) => p.theme === theme && p.week === liveWeek);
  const original = planned[index];
  if (!original) {
    throw new Error(`Theme ${theme.key} has no live-week item to cross-post`);
  }
  // The cross-poster must be reachable on both Discord and email, and must not already be another
  // reporter of this theme this week (that would silently lower the expected reporter count).
  const others = new Set(
    planned.filter((p, i) => i !== index && p.theme === theme && p.week === liveWeek).map((p) => p.customer),
  );
  const customer = original.customer?.discord
    ? original.customer
    : random.pick(DEMO_CUSTOMERS.filter((c) => c.discord && !others.has(c)));
  planned[index] = { ...original, customer, source: "email" };
  return {
    ...original,
    customer,
    source: "discord",
    title: null,
    body,
    createdAt: timestampIn(liveWeek, random),
  };
}
