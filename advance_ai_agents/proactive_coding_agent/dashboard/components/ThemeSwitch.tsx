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
        <Icon name="sun" className="ic-sun" />
        <Icon name="moon" className="ic-moon" />
      </span>
    </button>
  );
}
