import type { CSSProperties } from "react";
import { count, weekName, weekShort } from "@/format";
import type { RadarTheme } from "@/types";
import styles from "./Trend.module.css";

/** Weeks shown in the list; the detail view shows more. */
const SPARK_WEEKS = 4;
const CHART_WEEKS = 12;
/** A bar is only full height from this many people on, so two people never look like a wave. */
const SPARK_FULL = 6;

/** People per week as tiny bars: the shape of a theme's last weeks. The exact number is next to it. */
export function Spark({ theme }: { theme: RadarTheme }) {
  const weeks = theme.history.slice(-SPARK_WEEKS);
  const max = Math.max(SPARK_FULL, ...weeks.map((week) => week.reporters));
  return (
    <span
      className={styles.spark}
      role="img"
      aria-label={`People per week: ${weeks.map((week) => week.reporters).join(", ")}`}
      data-hot={theme.isSpike ? "" : undefined}
    >
      {weeks.map(({ week, reporters }) => (
        <i
          key={week}
          style={{ "--size": reporters / max } as CSSProperties}
          data-empty={reporters === 0 ? "" : undefined}
        />
      ))}
    </span>
  );
}

/** People per week with the numbers on the bars, and a dashed line at what is usual for this theme. */
export function TrendChart({ theme }: { theme: RadarTheme }) {
  const weeks = theme.history.slice(-CHART_WEEKS);
  const max = Math.max(1, ...weeks.map((week) => week.reporters));
  const usual = theme.baselineAvg;
  return (
    <figure
      className={styles.chart}
      role="img"
      aria-label={`People who reported this, by week: ${weeks.map((week) => `${weekName(week.week)} ${week.reporters}`).join(", ")}.`}
      data-hot={theme.isSpike ? "" : undefined}
    >
      <div className={styles.plot}>
        {usual > 0 && (
          <div className={styles.usual} style={{ "--size": usual / max } as CSSProperties}>
            <span>usual {usual}</span>
          </div>
        )}
        {weeks.map(({ week, reporters }) => (
          <div
            key={week}
            className={styles.column}
            title={`${weekName(week)}: ${count(reporters, "person", "people")}`}
          >
            <span className="numbers">{reporters}</span>
            <i style={{ "--size": reporters / max } as CSSProperties} />
          </div>
        ))}
      </div>
      <div className={styles.axis}>
        {weeks.map(({ week }) => (
          <span key={week}>{weekShort(week)}</span>
        ))}
      </div>
    </figure>
  );
}
