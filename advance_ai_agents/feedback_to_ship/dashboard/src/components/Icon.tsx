import type { IconName } from "./icon-sprite";

/** An icon from the inline sprite. Decorative: the text next to it carries the meaning. */
export function Icon({ name, size, className = "" }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg
      className={`icon ${className}`}
      style={size ? { width: size, height: size } : undefined}
      aria-hidden="true"
    >
      <use href={`#i-${name}`} />
    </svg>
  );
}

const LINES = {
  back: "M10 3.5 5.5 8l4.5 4.5",
  forward: "M6 3.5 10.5 8 6 12.5",
  down: "M3.5 6 8 10.5 12.5 6",
  external: "M6 4h6v6M11.5 4.5 4.5 11.5",
};

/** Small line arrows that take the colour of the text around them. */
export function Arrow({ to, className }: { to: keyof typeof LINES; className?: string }) {
  return (
    <svg className={className} viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true">
      <path
        d={LINES[to]}
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
