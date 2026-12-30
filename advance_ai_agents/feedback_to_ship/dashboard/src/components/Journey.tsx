"use client";

import Link from "next/link";
import type { CSSProperties } from "react";
import { journeyOf } from "@/journey";
import { isPending, useStore } from "./DataProvider";
import { Icon } from "./Icon";
import type { IconName } from "./icon-sprite";
import styles from "./Journey.module.css";
import { Ship } from "./Logo";
import { Bone } from "./Skeleton";

/** Where each stop leads. The icon is the one on the panel you find there; `width` is about how long its name is. */
const STOPS: readonly { href: string; title: string; icon: IconName; width: number | string }[] = [
  { href: "/runs", title: "Where the reports came from", icon: "sources", width: 73 },
  { href: "/", title: "What people are talking about", icon: "themes", width: 74 },
  { href: "/approvals", title: "Decide which tickets to file", icon: "ticket", width: 63 },
  { href: "/approvals", title: "What was decided", icon: "github", width: "clamp(57px, 16cqi, 76px)" },
];

/**
 * The trip from feedback to GitHub, with the ship at the stop where the week is now and a line from each stop to
 * the next, blue as far as the week has come. It explains the app at a glance,
 * shows progress and links to the page behind each stop.
 */
export function Journey() {
  const { runs, radar, approvals, week } = useStore();
  const run = (week && runs.data?.runs.find((item) => item.week === week)) || runs.data?.runs[0];
  const loading = isPending(runs) || isPending(radar) || isPending(approvals);
  // A failed approvals request is not the same as a week without tickets.
  const { stops, at } = journeyOf(run, radar.data, approvals.data?.drafts ?? (approvals.error ? null : []));
  const here = loading ? null : Math.floor(at);
  return (
    <nav
      className={`panel ${styles.journey}`}
      data-stuck={run?.status === "failed" ? "" : undefined}
      aria-label="From feedback to GitHub"
    >
      <ol className={styles.stops}>
        {STOPS.map(({ href, title, icon, width }, index) => {
          const { name, note, more, tone } = stops[index] ?? { name: "", note: "" };
          return (
            <li key={title} data-ahead={here !== null && index > here ? "" : undefined}>
              <Link href={href} title={title} aria-current={index === here ? "step" : undefined}>
                <span className={styles.mark}>
                  {index === here ? <Ship size={26} className={styles.ship} /> : <Icon name={icon} />}
                </span>
                <span className={styles.name}>
                  {loading ? <Bone width={width} height={11} line={21} /> : name}
                </span>
                {index < STOPS.length - 1 && (
                  <span
                    className={styles.line}
                    style={
                      { "--sailed": loading ? 0 : Math.min(Math.max(at - index, 0), 1) } as CSSProperties
                    }
                  />
                )}
                <span className={styles.note} data-tone={loading ? undefined : tone}>
                  {loading ? <Bone width={62} height={9} line={19} /> : note}
                  {!loading && more && <span className={styles.more}> {more}</span>}
                </span>
              </Link>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
