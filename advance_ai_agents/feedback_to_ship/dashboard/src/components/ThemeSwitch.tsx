"use client";

import type { MouseEvent } from "react";
import { Icon } from "./Icon";
import styles from "./Shell.module.css";

export const THEME_KEY = "feedback-to-ship:theme";

/** Switches dark and light. The new theme spreads out in a circle from the button. */
export function ThemeSwitch() {
  const toggle = (event: MouseEvent<HTMLButtonElement>) => {
    const root = document.documentElement;
    const apply = () => {
      const next = root.dataset.theme === "light" ? "dark" : "light";
      root.dataset.theme = next;
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch {
        // Private mode: the theme still changes, it just isn't remembered.
      }
    };
    if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) {
      apply();
      return;
    }
    const box = event.currentTarget.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    document
      .startViewTransition(apply)
      .ready.then(() =>
        root.animate(
          { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
          {
            duration: 560,
            easing: "cubic-bezier(.4, 0, .2, 1)",
            pseudoElement: "::view-transition-new(root)",
          },
        ),
      )
      // A second click while it runs skips the first animation, which is fine.
      .catch(() => {});
  };

  return (
    <button
      type="button"
      className={styles.iconButton}
      onClick={toggle}
      aria-label="Switch between dark and light"
    >
      <span className={styles.whenLight}>
        <Icon name="moon" size={18} />
      </span>
      <span className={styles.whenDark}>
        <Icon name="sun" size={18} />
      </span>
    </button>
  );
}
