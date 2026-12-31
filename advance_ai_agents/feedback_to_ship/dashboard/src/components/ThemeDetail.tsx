"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { count, SOURCE_NAME, SOURCES, TIER_NAME, TIERS, weekName } from "@/format";
import type { Draft, RadarTheme } from "@/types";
import { Arrow, Icon } from "./Icon";
import { Facts } from "./Panel";
import { Quotes } from "./Quotes";
import styles from "./ThemeDetail.module.css";
import { Kind } from "./ThemeList";
import { TrendChart } from "./Trend";

interface Props {
  readonly theme: RadarTheme;
  readonly week: string;
  readonly drafts: readonly Draft[];
  onBack(): void;
}

/** One theme with everything known about it. Takes the place of the list; the radar stays where it is. */
export function ThemeDetail({ theme, week, drafts, onBack }: Props) {
  const heading = useRef<HTMLHeadingElement>(null);
  // Opening a theme replaces the list, so move the reader (and the keyboard) to its title.
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, []);
  const people = count(theme.reporters, "person", "people");
  return (
    <section className="panel left">
      <header className="panel-head">
        <button type="button" className={styles.back} onClick={onBack}>
          <Arrow to="back" /> All themes
        </button>
        <p className={`panel-aside ${styles.kind}`}>
          <Kind theme={theme} />
        </p>
      </header>

      <div className={styles.detail}>
        <section>
          <h2 className={styles.title} ref={heading} tabIndex={-1}>
            {theme.title}
          </h2>
          <p className={styles.summary}>
            {people} reported this in {weekName(week).toLowerCase()}
            {theme.baselineAvg > 0
              ? `, ${theme.spikeRatio}x the usual ${theme.baselineAvg} a week.`
              : theme.firstSeenWeek === week
                ? ". Nobody had mentioned it before."
                : "."}
          </p>
          <TrendChart theme={theme} />
        </section>

        <NextStep theme={theme} drafts={drafts} />

        {theme.quotes.length > 0 && (
          <section>
            <h3>In their words</h3>
            <Quotes quotes={theme.quotes} />
          </section>
        )}

        <section>
          <h3>Behind the numbers</h3>
          <div className="card">
            <Facts
              facts={[
                [
                  "Impact",
                  <>
                    <span className={styles.aside}>enterprise counts 10, pro 3, others 1</span>
                    {theme.weightedImpact}
                  </>,
                ],
                ["Reports", listOf(SOURCES.map((source) => [theme.sources[source], SOURCE_NAME[source]]))],
                ["Plans", listOf(TIERS.map((tier) => [theme.tiers[tier], TIER_NAME[tier].toLowerCase()]))],
                ["First seen", weekName(theme.firstSeenWeek)],
              ]}
            />
          </div>
        </section>
      </div>
    </section>
  );
}

/** "9 GitHub, 3 Discord, 6 Email", leaving out the zeros. */
const listOf = (parts: [number, string][]) =>
  parts
    .filter(([amount]) => amount > 0)
    .map(([amount, name]) => `${amount} ${name}`)
    .join(", ") || "None";

/** The ticket, issue or doc this theme leads to. */
function NextStep({ theme, drafts }: Pick<Props, "theme" | "drafts">) {
  if (theme.draftId) {
    const draft = drafts.find((item) => item.draftId === theme.draftId);
    // Until the tickets have loaded, the draft's status isn't known: say only that there is one.
    return (
      <div className={`card ${styles.next}`}>
        <Icon name="ticket" />
        <p>
          {!draft
            ? "A ticket was drafted for this."
            : draft.status === "PENDING"
              ? "A ticket is drafted and waiting for you."
              : draft.status === "REJECTED"
                ? "The ticket for this was rejected."
                : "The ticket for this was approved."}
        </p>
        <Link href={`/approvals?draft=${encodeURIComponent(theme.draftId)}`} className="button">
          {draft?.status === "PENDING" ? "Review ticket" : "See ticket"}
        </Link>
      </div>
    );
  }
  const { status, ref } = theme.grounding;
  if (!ref) {
    return null;
  }
  return (
    <div className={`card ${styles.next}`}>
      <Icon name={ref.kind === "issue" ? "github" : "doc"} />
      <p>
        {status === "ALREADY_TRACKED" ? "Already tracked in " : "Already answered in "}
        <a href={ref.url} target="_blank" rel="noreferrer">
          {ref.title}
        </a>
      </p>
    </div>
  );
}
