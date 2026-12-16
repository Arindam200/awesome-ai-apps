"use client";

import { useEffect, useState } from "react";
import { Icon } from "./Icon";

export const THEME_KEY = "proactive-theme";

/** The look is driven by <html data-theme>; this only flips and remembers it. */
export function ThemeSwitch() {
  const [dark, setDark] = useState(true);

  useEffect(() => {
    setDark(document.documentElement.dataset.theme !== "light");
  }, []);

  function toggle() {
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch {
      // Storage can be blocked; the switch still works for this visit.
    }
    setDark(!dark);
  }

  return (
    <button type="button" role="switch" aria-checked={dark} aria-label="Dark mode" title="Dark mode" className="theme-switch" onClick={toggle}>
      <span className="theme-thumb">
        {/* A plain sun: a disc and eight short rays. */}
        <svg className="ic ic-sun st" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <circle cx="12" cy="12" r="4.25" fill="currentColor" />
          <path stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" d="M12 2.75v2M12 19.25v2M2.75 12h2M19.25 12h2M5.46 5.46l1.42 1.42M17.12 17.12l1.42 1.42M5.46 18.54l1.42-1.42M17.12 6.88l1.42-1.42" />
        </svg>
        <Icon name="moon" className="ic-moon" />
      </span>
    </button>
  );
}
