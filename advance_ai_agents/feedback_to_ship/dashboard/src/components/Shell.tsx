"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";
import { isLive } from "@/api";
import { useStore } from "./DataProvider";
import { FutureAgiMark, FutureAgiWordmark } from "./FutureAgi";
import { Icon } from "./Icon";
import { Journey } from "./Journey";
import { Ship } from "./Logo";
import styles from "./Shell.module.css";
import { ThemeSwitch } from "./ThemeSwitch";
import { Week } from "./Week";

export const RAIL_KEY = "feedback-to-ship:rail";

/** The icons that also come in blue. */
type MenuIcon = "radar" | "approvals" | "runs" | "evals";

/** The pages. `about` is the line under the heading. */
const PAGES: readonly { href: string; label: string; icon: MenuIcon; about: string }[] = [
  {
    href: "/",
    label: "Overview",
    icon: "radar",
    about: "What users are talking about, and what is spiking.",
  },
  {
    href: "/approvals",
    label: "Approvals",
    icon: "approvals",
    about: "Tickets the AI drafted from user feedback.",
  },
  {
    href: "/runs",
    label: "Runs",
    icon: "runs",
    about: "Every weekly run, from the first report to the last ticket.",
  },
  {
    href: "/evals",
    label: "Evals",
    icon: "evals",
    about: "How well the AI did its job.",
  },
];

/** The frame around every page: the sidebar, the heading and the trip from feedback to GitHub. */
export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { approvals, job } = useStore();
  const page = PAGES.find(({ href }) => href === pathname);
  const pending = approvals.data?.drafts.filter((draft) => draft.status === "PENDING").length ?? 0;

  const links = PAGES.map(({ href, label, icon }) => (
    <li key={href}>
      <Link
        href={href}
        className={styles.link}
        aria-current={href === pathname ? "page" : undefined}
        title={label}
      >
        <Icon name={href === pathname ? `${icon}-on` : icon} size={20} />
        <span className={styles.label}>{label}</span>
        {href === "/approvals" && pending > 0 && (
          <span className={styles.badge}>
            {pending}
            <span className="visually-hidden"> waiting</span>
          </span>
        )}
        {href === "/runs" && job && (
          <span className={styles.busy} role="status">
            <span className="visually-hidden">The pipeline is running</span>
          </span>
        )}
      </Link>
    </li>
  ));

  return (
    <div className={styles.shell}>
      <aside className={styles.side}>
        <div className={styles.brand}>
          <Home />
          <RailToggle />
        </div>
        <nav aria-label="Pages">
          <ul className={styles.nav}>{links}</ul>
        </nav>
        <div className={styles.foot}>
          <div className={styles.tools}>
            <SourceButton />
            <ThemeSwitch />
          </div>
          <PoweredBy />
        </div>
      </aside>

      <div className={styles.main}>
        <header className={styles.top}>
          <Home />
          <SourceButton />
          <ThemeSwitch />
        </header>
        {page && (
          <div className={styles.head}>
            <h1>{page.label}</h1>
            <p>{page.about}</p>
            <Week />
          </div>
        )}
        <Journey />
        <main className={styles.content}>{children}</main>
        <PoweredBy />
      </div>

      <nav className={styles.tabs} aria-label="Pages">
        <ul>{links}</ul>
      </nav>

      <SourceInfo />
    </div>
  );
}

function Home() {
  return (
    <Link href="/" className={styles.home} aria-label="Feedback to Ship, home">
      <Ship size={28} />
      <span className={styles.name}>Feedback to Ship</span>
    </Link>
  );
}

/** Their tools run the agents and grade the tickets; the app itself is not theirs. */
function PoweredBy() {
  return (
    <a href="https://futureagi.com" target="_blank" rel="noreferrer" className={styles.powered}>
      <span className={styles.label}>Powered by</span>
      <span className={styles.vendor}>
        <FutureAgiMark size={17} />
        <FutureAgiWordmark height={13} className={styles.label} />
        <span className="visually-hidden">Future AGI</span>
      </span>
    </a>
  );
}

function RailToggle() {
  const [rail, setRail] = useState(false);
  // The saved state is applied to <html> before the first paint; this only mirrors it.
  useEffect(() => setRail(document.documentElement.dataset.rail === "on"), []);
  const toggle = () => {
    const next = !rail;
    setRail(next);
    document.documentElement.dataset.rail = next ? "on" : "off";
    try {
      localStorage.setItem(RAIL_KEY, next ? "on" : "off");
    } catch {
      // Private mode: it just isn't remembered.
    }
  };
  return (
    <button
      type="button"
      className={styles.iconButton}
      onClick={toggle}
      aria-expanded={!rail}
      aria-label={rail ? "Open sidebar" : "Close sidebar"}
    >
      <Icon name="panel" size={20} />
    </button>
  );
}

function SourceButton() {
  const { runs } = useStore();
  const offline = runs.error?.code === "unreachable";
  const label = !isLive ? "Sample data" : offline ? "API offline" : "Live data";
  return (
    <button
      type="button"
      className={styles.source}
      popoverTarget="source-info"
      title={label}
      data-state={!isLive ? undefined : offline ? "offline" : "live"}
    >
      <Icon name={offline ? "alert" : isLive ? "api" : "samples"} size={20} />
      <span className={styles.label}>{label}</span>
    </button>
  );
}

function SourceInfo() {
  const { runs } = useStore();
  return (
    <div id="source-info" popover="auto" className={styles.sourceInfo}>
      {isLive ? (
        <>
          <h2>{runs.error ? "The API isn't answering" : "Connected to the pipeline"}</h2>
          <p>
            {runs.error?.message ??
              "Everything here comes from the local API. Approving a ticket publishes it."}
          </p>
        </>
      ) : (
        <>
          <h2>You're looking at sample data</h2>
          <p>
            It comes from the project's <span className="mono">samples</span> folder. Your decisions stay in
            this tab and nothing is posted to GitHub.
          </p>
          <p>
            For real data, start the API with <span className="mono">npm run serve</span> and set{" "}
            <span className="mono">NEXT_PUBLIC_API_URL</span> in <span className="mono">.env.local</span>.
          </p>
        </>
      )}
    </div>
  );
}
