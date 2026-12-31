"use client";

import { type MouseEvent, useState } from "react";
import { CATEGORY_NAME, count, DECIDED } from "@/format";
import type { Draft, RadarFile, RadarTheme } from "@/types";
import { Arrow } from "./Icon";
import { Panel } from "./Panel";
import styles from "./ThemeList.module.css";
import { Spark } from "./Trend";

interface Props {
  readonly radar: RadarFile;
  readonly drafts: readonly Draft[];
  readonly hovered: string | null;
  onHover(themeId: string | null): void;
  onSelect(themeId: string): void;
}

/** Feedback only one person sent and nobody has to act on; tucked away so it doesn't bury the rest. */
const isOneOff = (theme: RadarTheme) =>
  theme.reporters <= 1 && theme.urgency !== "p0" && !theme.isSpike && theme.draftId === null;

/** This week's themes with exact numbers, highest impact first. */
export function ThemeList({ radar, drafts, hovered, onHover, onSelect }: Props) {
  const [showAll, setShowAll] = useState(false);
  const main = radar.themes.filter((theme) => !isOneOff(theme));
  const oneOffs = radar.themes.filter(isOneOff);

  const row = (theme: RadarTheme) => {
    const open = (event: MouseEvent) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey) {
        return; // Let the browser open the link in a new tab.
      }
      event.preventDefault();
      onSelect(theme.themeId);
    };
    return (
      <tr
        key={theme.themeId}
        data-hovered={hovered === theme.themeId ? "" : undefined}
        onClick={open}
        onPointerEnter={(event) => event.pointerType === "mouse" && onHover(theme.themeId)}
        onPointerLeave={() => onHover(null)}
      >
        <td>
          <span className={styles.theme}>
            <i className={styles.dot} data-urgency={theme.isSpike ? "p0" : theme.urgency} />
            <span>
              <a
                id={`theme-${theme.themeId}`}
                href={`?theme=${encodeURIComponent(theme.themeId)}`}
                className={styles.title}
                title={theme.title}
              >
                {theme.title}
              </a>
              <span className="row-note">
                <Kind theme={theme} />
                <State theme={theme} week={radar.week} drafts={drafts} />
              </span>
            </span>
          </span>
        </td>
        <td>
          <Spark theme={theme} />
        </td>
        <td className={styles.people}>{theme.reporters}</td>
        <td className={styles.impact}>{theme.weightedImpact}</td>
        <td className={styles.open}>
          <Arrow to="forward" />
        </td>
      </tr>
    );
  };

  return (
    <Panel
      icon="themes"
      title="Themes"
      aside="Biggest impact first"
      foot="Impact counts people by plan: enterprise 10, pro 3, everyone else 1."
      className="left"
    >
      <table className={styles.table}>
        <ThemeColumns />
        <tbody>{main.map(row)}</tbody>
        {oneOffs.length > 0 && (
          <tbody>
            <tr className={styles.more}>
              {/* Not five: phones hide the impact column, and a cell reaching past the last one adds an empty one. */}
              <td colSpan={4}>
                <button type="button" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
                  {count(oneOffs.length, "one-off report")}
                  <Arrow to="down" />
                </button>
              </td>
            </tr>
            {showAll && oneOffs.map(row)}
          </tbody>
        )}
      </table>
    </Panel>
  );
}

/** The names of the columns. */
export function ThemeColumns() {
  return (
    <thead>
      <tr>
        <th scope="col">Theme</th>
        <th scope="col" title="People per week, last four weeks">
          Trend
        </th>
        <th scope="col">People</th>
        <th scope="col" className={styles.impact}>
          Impact
        </th>
        <td />
      </tr>
    </thead>
  );
}

/** "P0 bug", "P2 feature request", and how far above normal a spike is. */
export function Kind({ theme }: { theme: RadarTheme }) {
  const category = CATEGORY_NAME[theme.category];
  return (
    <>
      <span className={theme.urgency === "p0" ? "hot" : undefined}>
        {theme.urgency.toUpperCase()} {category === "UX" ? category : category.toLowerCase()}
      </span>
      {theme.isSpike && <span className="hot">Spiking {theme.spikeRatio}x</span>}
    </>
  );
}

/** Where a theme stands: its ticket, whether something covers it already, or that it is new. */
function State({ theme, week, drafts }: { theme: RadarTheme; week: string; drafts: readonly Draft[] }) {
  const draft = drafts.find((item) => item.draftId === theme.draftId);
  if (draft?.status === "PENDING") {
    return <span className={styles.waiting}>Ticket waiting</span>;
  }
  if (draft) {
    return <span>Ticket {DECIDED[draft.status].label.toLowerCase()}</span>;
  }
  if (theme.grounding.status !== "NEW") {
    return (
      <span>{theme.grounding.status === "ALREADY_TRACKED" ? "Already tracked" : "Answered in docs"}</span>
    );
  }
  return theme.firstSeenWeek === week ? <span>New this week</span> : null;
}
