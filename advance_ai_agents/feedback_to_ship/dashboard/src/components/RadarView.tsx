"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { count, runHeadline, runSummary, weekName } from "@/format";
import type { RadarFile, RadarTheme } from "@/types";
import { useStore } from "./DataProvider";
import { Banner, Panel } from "./Panel";
import { Radar } from "./Radar";
import { RunStarter } from "./RunStarter";
import { OverviewSkeleton } from "./Skeleton";
import { Loaded } from "./States";
import { ThemeDetail } from "./ThemeDetail";
import { ThemeList } from "./ThemeList";
import { useParam } from "./useParam";

export function RadarView() {
  const { radar, week, setWeek } = useStore();
  if (!radar.data && radar.error?.code === "not_found") {
    return <FirstWeek />;
  }
  // The week before stays on screen while another one loads, but not when that one can't be shown.
  if (week && radar.data && radar.data.week !== week && radar.error) {
    return (
      <Banner
        icon="weeks"
        title={`No themes for ${weekName(week).toLowerCase()}`}
        actions={
          <button type="button" className="button" onClick={() => setWeek(null)}>
            Back to the newest week
          </button>
        }
      >
        {radar.error.message}
      </Banner>
    );
  }
  return (
    <Loaded resource={radar} skeleton={<OverviewSkeleton />}>
      {(data) => <Week key={data.week} radar={data} />}
    </Loaded>
  );
}

const NO_THEMES: readonly RadarTheme[] = [];
const ignore = () => {};

/** Before any week is processed: an empty radar, and how the first run is doing. */
function FirstWeek() {
  const { runs } = useStore();
  const run = runs.data?.runs[0];
  return (
    <div className="page">
      <Banner
        icon={run ? "runs" : "radar"}
        title={run ? runHeadline(run) : "No feedback yet"}
        actions={
          run ? (
            <Link href="/runs" className="button primary">
              See the run
            </Link>
          ) : (
            <RunStarter primary />
          )
        }
      >
        {run
          ? runSummary(run)
          : "Start a run to read last week's feedback and see what people are talking about."}
      </Banner>
      <Radar week="" themes={NO_THEMES} hovered={null} selected={null} onHover={ignore} onSelect={ignore} />
      <Panel icon="themes" title="Themes" className="left">
        <p className="empty">The week's themes show up here once its reports are read.</p>
      </Panel>
    </div>
  );
}

function Week({ radar }: { radar: RadarFile }) {
  const { approvals } = useStore();
  const [selectedId, select] = useParam("theme");
  const [hovered, setHovered] = useState<string | null>(null);
  const drafts = approvals.data?.drafts ?? [];
  const selected = radar.themes.find((theme) => theme.themeId === selectedId) ?? null;

  // Going back to the list puts the keyboard where it was.
  const previous = useRef<string | null>(null);
  useEffect(() => {
    if (!selectedId && previous.current) {
      document.getElementById(`theme-${previous.current}`)?.focus({ preventScroll: true });
    }
    previous.current = selectedId;
  }, [selectedId]);

  const open = (themeId: string) => {
    setHovered(null);
    select(themeId);
  };

  const { spikes } = radar.totals;
  const what = spikes === 0 ? "Nothing is" : spikes === 1 ? "One theme is" : `${spikes} themes are`;
  const pending = drafts.filter((draft) => draft.status === "PENDING" && draft.week === radar.week).length;

  return (
    <div className="page">
      <Banner
        tone={spikes > 0 ? "hot" : "good"}
        icon={spikes > 0 ? "alert" : "ok"}
        title={`${what} spiking in ${weekName(radar.week).toLowerCase()}`}
        actions={
          pending > 0 && (
            <Link href="/approvals" className="button primary">
              Review {count(pending, "ticket")}
            </Link>
          )
        }
      />
      <Radar
        week={radar.week}
        themes={radar.themes}
        hovered={hovered}
        selected={selected?.themeId ?? null}
        onHover={setHovered}
        onSelect={open}
      />
      {selected ? (
        <ThemeDetail
          key={selected.themeId}
          theme={selected}
          week={radar.week}
          drafts={drafts}
          onBack={() => select(null)}
        />
      ) : (
        <ThemeList radar={radar} drafts={drafts} hovered={hovered} onHover={setHovered} onSelect={open} />
      )}
    </div>
  );
}
