"use client";

import { useState } from "react";
import { fmtWeekdayDate, plural } from "@/lib/format";
import { ACTIVITY_DAYS, type Day } from "@/lib/stats";

/** Phones show only the newest 45 bars (see `.bar:nth-child` in globals.css). */
const PHONE_DAYS = 45;

/** The number of days a strip covers at the current screen width. */
export function DayCount() {
  return (
    <>
      <span className="wide-only">{ACTIVITY_DAYS}</span>
      <span className="narrow-only">{PHONE_DAYS}</span>
    </>
  );
}

function describe(day: Day): string {
  const parts = [
    day.acted && `${day.acted} acted`,
    day.quiet && `${day.quiet} stayed quiet`,
    day.failed && `${day.failed} failed`,
  ].filter(Boolean);
  return parts.length ? parts.join(", ") : "No runs";
}

/** One bar per day, coloured by the day's worst result. Hover a bar for the counts. */
export function ActivityBars({ days, small = false }: { days: Day[]; small?: boolean }) {
  const [tip, setTip] = useState<{ day: Day; x: number; y: number } | null>(null);

  const active = days.filter((d) => d.level !== "none");
  const runs = active.reduce((n, d) => n + d.acted + d.quiet + d.failed, 0);
  const label = `${plural(runs, "run")} on ${plural(active.length, "day")} in the last ${days.length} days`;

  return (
    <>
      <div className={`bars${small ? " bars-sm" : ""}`} role="img" aria-label={label} onMouseLeave={() => setTip(null)}>
        {days.map((day) => (
          <span
            key={day.ts}
            className={`bar lvl-${day.level}`}
            onMouseEnter={(e) => {
              const r = e.currentTarget.getBoundingClientRect();
              const x = Math.min(Math.max(r.left + r.width / 2, 90), window.innerWidth - 90);
              setTip({ day, x, y: r.top });
            }}
          />
        ))}
      </div>
      {tip && (
        <div className="tip" role="tooltip" style={{ left: tip.x, top: tip.y }}>
          <div className="tip-title">{fmtWeekdayDate(tip.day.ts)}</div>
          {describe(tip.day)}
        </div>
      )}
    </>
  );
}
