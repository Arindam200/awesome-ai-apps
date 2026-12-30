import type { ReactNode } from "react";
import { Icon } from "./Icon";
import type { IconName } from "./icon-sprite";

interface BannerProps {
  /** Something is wrong, someone has to act, or all is well. Without it, it is just information. */
  readonly tone?: "hot" | "waiting" | "good";
  readonly icon: IconName;
  readonly title: string;
  /** Buttons, on the right. */
  readonly actions?: ReactNode;
  /** A sentence more than the title. */
  readonly children?: ReactNode;
}

/** The top of every page: what is going on, and the button to act on it. */
export function Banner({ tone, icon, title, actions, children }: BannerProps) {
  return (
    <header className="banner" data-tone={tone}>
      <div className="banner-head">
        <Icon name={icon} />
        <h2>{title}</h2>
        {actions}
      </div>
      {children && <div className="banner-text">{children}</div>}
    </header>
  );
}

interface PanelProps {
  readonly icon: IconName;
  readonly title: string;
  /** Goes on the right of the title. */
  readonly aside?: ReactNode;
  /** A note under everything else. */
  readonly foot?: ReactNode;
  readonly className?: string;
  readonly children: ReactNode;
}

/** A box with a title: every part of a page is in one. */
export function Panel({ icon, title, aside, foot, className = "", children }: PanelProps) {
  return (
    <section className={`panel ${className}`}>
      <header className="panel-head">
        <Icon name={icon} />
        <h2>{title}</h2>
        {aside && <div className="panel-aside">{aside}</div>}
      </header>
      {children}
      {foot && <p className="panel-foot">{foot}</p>}
    </section>
  );
}

/** Facts as rows: the name on the left, the value on the right. Leaves out the ones without a value. */
export function Facts({ facts }: { facts: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="facts">
      {facts
        .filter(([, value]) => value !== null)
        .map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
    </dl>
  );
}
