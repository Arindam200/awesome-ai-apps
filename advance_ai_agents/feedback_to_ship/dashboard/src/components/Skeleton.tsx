"use client";

import type { CSSProperties, ReactNode } from "react";
import type { RadarTheme } from "@/types";
import queue from "./ApprovalsView.module.css";
import ring from "./EvalsView.module.css";
import { Icon } from "./Icon";
import { Panel } from "./Panel";
import { Radar } from "./Radar";
import runs from "./RunsView.module.css";
import styles from "./Skeleton.module.css";
import { ThemeColumns } from "./ThemeList";
import list from "./ThemeList.module.css";
import ticket from "./Ticket.module.css";

/*
 * What a page looks like while its data loads: the same boxes, titles and icons in the same places, with a grey
 * bar for every word that is still on its way. One light runs over all of them together.
 */

interface BoneProps {
  readonly width: number | string;
  readonly height?: number;
  /** The line height of the text it stands for, so nothing moves when the text arrives. */
  readonly line?: number;
  readonly className?: string;
}

export function Bone({ width, height = 10, line, className = "" }: BoneProps) {
  const bar = <span className={`${styles.bone} ${className}`} style={{ width, height }} />;
  return line ? (
    <span className={styles.line} style={{ height: line }}>
      {bar}
    </span>
  ) : (
    bar
  );
}

/** Where an icon or a dot goes. */
const Dot = ({ size = 16 }: { size?: number }) => <Bone width={size} height={size} className={styles.dot} />;

function Page({ children }: { children: ReactNode }) {
  return (
    <div className="page" data-loading="">
      <p className="visually-hidden" role="status">
        Loading
      </p>
      {children}
    </div>
  );
}

function Banner({ title, action, text }: { title: number; action?: number; text?: number }) {
  return (
    <div className="banner">
      <div className={`banner-head ${styles.banner}`}>
        <Dot />
        <Bone width={title} height={13} line={22.95} />
        {action && <Bone width={action} height={34} className={styles.action} />}
      </div>
      {text && (
        <div className="banner-text">
          <Bone width={text} line={21.75} />
        </div>
      )}
    </div>
  );
}

/** A row like the ones in every list: a dot, two lines of words, and a value at the end. */
const Row = ({ title, note, value }: { title: number; note: number; value?: number }) => (
  <li className="row">
    <Dot />
    <div>
      <Bone width={title} height={11} line={21.75} />
      <Bone width={note} height={9} line={19.5} />
    </div>
    {value && <Bone width={value} line={21.75} />}
  </li>
);

const NO_THEMES: readonly RadarTheme[] = [];
const ignore = () => {};

/** How long the words of each theme are: the title and the note below it. */
const THEMES = [
  [146, 224],
  [250, 138],
  [178, 58],
  [160, 66],
  [116, 188],
  [166, 146],
  [78, 110],
  [142, 92],
] as const;

export function OverviewSkeleton() {
  return (
    <Page>
      <Banner title={272} action={140} />
      {/* The real one, still empty: it is already turning when the dots arrive. */}
      <Radar week="" themes={NO_THEMES} hovered={null} selected={null} onHover={ignore} onSelect={ignore} />
      <Panel
        icon="themes"
        title="Themes"
        aside="Biggest impact first"
        foot={<Bone width={300} height={9} line={19} />}
        className="left"
      >
        <table className={list.table}>
          <ThemeColumns />
          <tbody>
            {THEMES.map(([title, note]) => (
              <tr key={title}>
                <td>
                  <span className={list.theme}>
                    <span className={styles.middle}>
                      <Dot size={9} />
                    </span>
                    <span>
                      <Bone width={title} height={11} line={20} />
                      <Bone width={note} height={9} line={19.5} />
                    </span>
                  </span>
                </td>
                <td>
                  <Bone width={37} height={18} className={styles.end} />
                </td>
                <td>
                  <Bone width={16} className={styles.end} />
                </td>
                <td className={list.impact}>
                  <Bone width={16} className={styles.end} />
                </td>
                <td />
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </Page>
  );
}

export function ApprovalsSkeleton() {
  return (
    <Page>
      <Banner title={256} />
      <section className={`panel ${queue.queue}`}>
        <header className="panel-head">
          <Icon name="ticket" />
          <h2>Tickets</h2>
        </header>
        <ul className="rows">
          <Row title={150} note={128} />
          <Row title={178} note={84} />
        </ul>
      </section>
      <section className={`panel ${ticket.ticket}`}>
        <header className="panel-head">
          <Icon name="doc" />
          <Bone width={170} height={12} line={23} />
        </header>
        <div className={ticket.tools}>
          <Bone width={201} height={34} className={styles.action} />
          <div className={ticket.labels}>
            <Bone width={114} height={22} className={styles.pill} />
            <Bone width={40} height={22} className={styles.pill} />
          </div>
        </div>
        <div className={ticket.body}>
          <Bone width={470} line={23} />
          <div className={styles.facts}>
            {[64, 32, 28, 34, 150, 128, 142, 0].map((width, index) => (
              <div key={index}>
                {width > 0 && (
                  <>
                    <Bone width={52} height={9} line={20} />
                    <Bone width={width} height={11} line={21.75} />
                  </>
                )}
              </div>
            ))}
          </div>
          {[128, 380, 300, 420].map((width, index) => (
            <Bone key={width} width={width} height={index === 0 ? 12 : 10} line={30} />
          ))}
        </div>
        <div className={`${ticket.foot} ${styles.foot}`}>
          <Bone width={230} line={34} />
        </div>
      </section>
    </Page>
  );
}

export function RunsSkeleton() {
  return (
    <Page>
      <Banner title={210} action={140} text={540} />
      <Panel
        icon="weeks"
        title="Reports by week"
        foot={<Bone width={280} height={9} line={19} />}
        className="right"
      >
        <div className={runs.columns}>
          {["34%", "46%", "38%", "92%"].map((height) => (
            <div key={height} className={`${runs.column} ${styles.column}`}>
              <span className={`${styles.bone} ${styles.bar}`} style={{ height }} />
              <Bone width={52} line={21.75} />
              <Bone width={20} height={9} line={20} />
            </div>
          ))}
        </div>
      </Panel>
      <div className="left stack">
        <Panel icon="sources" title="Where the reports came from">
          <ul className="rows">
            <Row title={54} note={150} value={66} />
            <Row title={60} note={178} value={66} />
            <Row title={42} note={132} value={66} />
          </ul>
        </Panel>
        <Panel icon="info" title="About this run">
          <div className="facts">
            {[88, 124, 56].map((width) => (
              <div key={width}>
                <Bone width={70} line={21.75} />
                <Bone width={width} line={21.75} />
              </div>
            ))}
          </div>
        </Panel>
      </div>
    </Page>
  );
}

export function EvalsSkeleton() {
  return (
    <Page>
      <Banner title={176} action={110} text={600} />
      <Panel icon="scores" title="Scores" foot={<Bone width={270} height={9} line={19} />} className="right">
        <div className={ring.stage}>
          <div className={`${ring.ring} ${styles.ring}`} style={{ aspectRatio: 1 } as CSSProperties}>
            <span className={`${styles.bone} ${styles.band}`} />
            <div className={ring.middle}>
              <Bone width={96} height={44} />
              <Bone width={104} line={21.75} />
            </div>
          </div>
        </div>
      </Panel>
      <Panel icon="checks" title="Checks" aside="Lowest score first" className="left">
        <ul className="rows">
          {[
            [150, 330],
            [188, 280],
            [128, 350],
            [170, 300],
            [142, 260],
            [196, 320],
          ].map(([title = 0, note = 0]) => (
            <Row key={title} title={title} note={note} value={36} />
          ))}
        </ul>
      </Panel>
    </Page>
  );
}
