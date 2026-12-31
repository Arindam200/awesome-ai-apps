"use client";

import { type CSSProperties, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { CATEGORY_NAME, count, peopleLine, SOURCE_NAME, SOURCES } from "@/format";
import {
  CENTRE,
  type Cluster,
  FIELD,
  layoutRadar,
  type Name,
  type NameText,
  PULSE,
  polar,
  RIM,
  SIZE,
  type Slice,
} from "@/radar-layout";
import type { RadarTheme, Source } from "@/types";
import { Icon } from "./Icon";
import { Ship } from "./Logo";
import { Panel } from "./Panel";
import styles from "./Radar.module.css";

const SWEEP_SECONDS = 14;
const TURN = Math.PI * 2;

/** The week whose dots already flew in, so going back to the radar doesn't replay it. */
let gatheredWeek: string | null = null;

interface Props {
  readonly week: string;
  readonly themes: readonly RadarTheme[];
  /** The theme under the pointer, here or in the list. */
  readonly hovered: string | null;
  readonly selected: string | null;
  onHover(themeId: string | null): void;
  onSelect(themeId: string): void;
}

/**
 * Every report of the week as a dot, gathered into themes. The list beside it holds the same themes with
 * exact numbers and full keyboard support, so this picture is one image to assistive technology.
 */
export function Radar({ week, themes, hovered, selected, onHover, onSelect }: Props) {
  const [box, width] = useWidth();
  const layout = useMemo(() => layoutRadar(themes, width), [themes, width]);
  const [channel, setChannel] = useState<Source | null>(null);
  const [gather] = useState(() => gatheredWeek !== week);
  useEffect(() => {
    gatheredWeek = week;
  }, [week]);

  const focus = hovered ?? selected;
  const focused = layout.clusters.find((cluster) => cluster.theme.themeId === focus) ?? null;
  const channels = SOURCES.map((source) => ({
    source,
    reports: themes.reduce((sum, theme) => sum + theme.sources[source], 0),
  })).filter(({ reports }) => reports > 0);

  return (
    <Panel
      icon="radar"
      title="Spike radar"
      aside={
        channels.length > 0 && (
          <div className={styles.channels}>
            {channels.map(({ source, reports }) => (
              <button
                key={source}
                type="button"
                className={styles.channel}
                aria-pressed={channel === source}
                onClick={() => setChannel(channel === source ? null : source)}
                title={`Show only the reports from ${SOURCE_NAME[source]}`}
              >
                <Icon name={source} size={15} />
                <span className={styles.channelName}>{SOURCE_NAME[source]}</span>
                <span className="numbers">{reports}</span>
              </button>
            ))}
          </div>
        )
      }
      foot={`Each dot is ${layout.unit === 1 ? "one report" : count(layout.unit, "report")}. The closer to the centre, the bigger the impact.`}
      className={`right ${styles.panel}`}
    >
      <div className={styles.stage}>
        <div
          ref={box}
          className={styles.radar}
          role="img"
          data-gather={gather ? "" : undefined}
          aria-label={
            themes.length > 0
              ? `Radar of ${count(themes.length, "theme")}. The list on this page has the same themes.`
              : "Empty radar"
          }
        >
          <div className={styles.field}>
            <div className={styles.sweep} style={{ animationDuration: `${SWEEP_SECONDS}s` }} />
          </div>

          <svg
            viewBox={`0 0 ${SIZE} ${SIZE}`}
            className={styles.svg}
            data-focus={focused ? "" : undefined}
            aria-hidden="true"
          >
            <g className={styles.grid}>
              <circle cx={CENTRE} cy={CENTRE} r={RIM} />
              <circle cx={CENTRE} cy={CENTRE} r={FIELD} />
              {layout.rings.map((ring) => (
                <circle key={ring.impact} cx={CENTRE} cy={CENTRE} r={ring.radius} className={styles.ring} />
              ))}
              {layout.slices.length > 1 &&
                layout.slices.map((slice) => {
                  const from = polar(slice.start, FIELD);
                  const to = polar(slice.start, RIM);
                  return <line key={slice.category} x1={from.x} y1={from.y} x2={to.x} y2={to.y} />;
                })}
            </g>
            {layout.slices.map((slice) => (
              <SliceName
                key={slice.category}
                slice={slice}
                active={focused?.theme.category === slice.category}
              />
            ))}

            {layout.clusters.map((cluster, index) => (
              <ClusterDots
                key={cluster.theme.themeId}
                cluster={cluster}
                index={index}
                dotRadius={layout.dotRadius}
                gather={gather}
                channel={channel}
                focused={focused === cluster}
              />
            ))}
          </svg>

          <Ship size={34} className={styles.ship} />

          {layout.clusters.map((cluster) => (
            <button
              key={cluster.theme.themeId}
              type="button"
              tabIndex={-1}
              aria-hidden="true"
              className={styles.hit}
              style={
                { ...at(cluster), "--reach": `${percentOf((cluster.radius + 10) * 2)}` } as CSSProperties
              }
              onPointerEnter={(event) => event.pointerType === "mouse" && onHover(cluster.theme.themeId)}
              onPointerLeave={() => onHover(null)}
              onClick={() => onSelect(cluster.theme.themeId)}
            />
          ))}

          {layout.names
            .filter(({ cluster }) => cluster !== focused || !hovered)
            .map((name) => (
              <NameTag
                key={name.cluster.theme.themeId}
                name={name}
                text={layout.nameText}
                quiet={focused !== null && focused !== name.cluster}
              />
            ))}
          {hovered && focused && <Card cluster={focused} />}
        </div>
      </div>
    </Panel>
  );
}

/** The radar's width on screen, in steps so that resizing doesn't rearrange it at every pixel. */
function useWidth() {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(540);
  // A layout effect, so the first thing on screen is already laid out for the right size.
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) {
      return;
    }
    const measure = () => setWidth(Math.max(200, Math.round(element.clientWidth / 40) * 40));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [box, width] as const;
}

const percentOf = (length: number) => `${(length / SIZE) * 100}%`;
const at = ({ x, y }: { x: number; y: number }): CSSProperties => ({ left: percentOf(x), top: percentOf(y) });

function tone(theme: RadarTheme): "ball" | "ball-quiet" | "ball-hot" {
  if (theme.isSpike || theme.urgency === "p0") {
    return "ball-hot";
  }
  return theme.urgency === "p1" ? "ball" : "ball-quiet";
}

/** Repeatable "random" number from 0 to 1, so dots always scatter the same way. */
const scatter = (seed: number) => {
  const value = Math.sin(seed * 127.1) * 43758.5453;
  return value - Math.floor(value);
};

function ClusterDots({
  cluster,
  index,
  dotRadius,
  gather,
  channel,
  focused,
}: {
  cluster: Cluster;
  index: number;
  dotRadius: number;
  gather: boolean;
  channel: Source | null;
  focused: boolean;
}) {
  const { theme, x, y, radius, dots } = cluster;
  const turn = (((cluster.angle % TURN) + TURN) % TURN) / TURN;
  return (
    <g
      className={styles.cluster}
      data-focused={focused ? "" : undefined}
      // Each cluster lights up as the beam passes over it.
      style={{ animationDuration: `${SWEEP_SECONDS}s`, animationDelay: `${(turn - 1) * SWEEP_SECONDS}s` }}
    >
      {theme.isSpike && (
        <g style={{ "--grow": (radius + PULSE) / (radius + 4) } as CSSProperties}>
          <circle className={styles.pulse} cx={x} cy={y} r={radius + 4} />
          <circle className={`${styles.pulse} ${styles.late}`} cx={x} cy={y} r={radius + 4} />
        </g>
      )}
      {focused && <circle className={styles.halo} cx={x} cy={y} r={radius + 7} />}
      {dots.map((dot, dotIndex) => {
        const seed = index * 100 + dotIndex + 1;
        const from = polar(scatter(seed) * TURN, FIELD * (0.55 + scatter(seed + 0.5) * 0.45));
        return (
          <circle
            // Dots have no identity of their own and never reorder.
            key={dotIndex}
            className={gather ? styles.gather : undefined}
            style={
              {
                "--dx": `${(from.x - dot.x).toFixed(1)}px`,
                "--dy": `${(from.y - dot.y).toFixed(1)}px`,
                animationDelay: `${(0.15 + scatter(seed + 0.25) * 0.5).toFixed(2)}s`,
              } as CSSProperties
            }
            data-faded={channel && dot.source !== channel ? "" : undefined}
            cx={dot.x}
            cy={dot.y}
            r={dotRadius}
            fill={`url(#${tone(theme)})`}
          />
        );
      })}
    </g>
  );
}

/** The category name, bent along the rim. Names on the lower half are flipped so they read upright. */
function SliceName({ slice, active }: { slice: Slice; active: boolean }) {
  const middle = (slice.start + slice.end) / 2;
  const below = Math.cos(middle) < 0;
  const radius = (FIELD + RIM) / 2 + (below ? 4.5 : -4.5);
  // A full circle can't be drawn as one arc; stop just short of it.
  const span = Math.min(slice.end - slice.start, TURN - 0.01);
  const from = polar(below ? slice.end : slice.start, radius);
  const to = polar(below ? slice.end - span : slice.start + span, radius);
  const id = `slice-${slice.category}`;
  return (
    <text className={styles.slice} data-active={active ? "" : undefined}>
      <defs>
        <path
          id={id}
          d={`M${from.x} ${from.y} A${radius} ${radius} 0 ${span > Math.PI ? 1 : 0} ${below ? 0 : 1} ${to.x} ${to.y}`}
        />
      </defs>
      <textPath href={`#${id}`} startOffset="50%" textAnchor="middle">
        {CATEGORY_NAME[slice.category]}
      </textPath>
    </text>
  );
}

function NameTag({ name, text, quiet }: { name: Name; text: NameText; quiet: boolean }) {
  const { theme } = name.cluster;
  return (
    <div
      className={styles.name}
      data-side={name.side}
      data-quiet={quiet ? "" : undefined}
      style={{
        ...at(name),
        maxWidth: text.maxWidth,
        fontSize: text.fontSize,
        lineHeight: `${text.lineHeight}px`,
      }}
      aria-hidden="true"
    >
      <strong>{theme.title}</strong>
      <span>{peopleLine(theme)}</span>
    </div>
  );
}

function Card({ cluster }: { cluster: Cluster }) {
  const { theme, x, y } = cluster;
  const quote = theme.quotes[0];
  return (
    <div
      className={styles.card}
      data-x={x > CENTRE ? "left" : "right"}
      data-y={y > CENTRE ? "above" : "below"}
      style={{ ...at(cluster), "--clear": percentOf(cluster.radius + 16) } as CSSProperties}
      aria-hidden="true"
    >
      <strong>{theme.title}</strong>
      <span className={theme.isSpike ? styles.hot : undefined}>{peopleLine(theme)}</span>
      {quote && <q>{quote.text}</q>}
    </div>
  );
}
