// Icons come from one inline sprite (components/icon-sprite.ts, built by scripts/build-icons.mjs).

export type IconName =
  | "logo" | "sun" | "moon" | "clock" | "zap" | "play" | "history" | "chart" | "coin" | "tasks"
  | "info" | "code"
  | "ok" | "warn" | "down" | "quiet";

const TINTED: IconName[] = ["ok", "warn", "down"];

export function Icon({ name, className = "" }: { name: IconName; className?: string }) {
  const tinted = TINTED.includes(name) ? " st" : "";
  return (
    <svg className={`ic${tinted} ${className}`.trimEnd()} aria-hidden="true">
      <use href={`#i-${name}`} />
    </svg>
  );
}
