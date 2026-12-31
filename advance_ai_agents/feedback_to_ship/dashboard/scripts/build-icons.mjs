// Builds src/components/icon-sprite.ts: one inline SVG sprite with every icon the dashboard uses.
// The output is committed, so this only needs to run after changing the lists below: npm run icons
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { getIconById } from "runeicons";

// Sprite name -> Rune glass icon (Apache-2.0).
const GLASS = {
  radar: "glass-compass-round-2",
  approvals: "glass-square-check-2",
  runs: "glass-play-2",
  evals: "glass-shield-check-1",
  samples: "glass-folder",
  api: "glass-server",
  history: "glass-archive",
  doc: "glass-file-text",
  ticket: "glass-receipt-bill",
  themes: "glass-bubble-annotation",
  sources: "glass-cloud-download",
  weeks: "glass-chart-4-2",
  info: "glass-circle-info-1",
  checks: "glass-clipboard",
  scores: "glass-pie-chart-1-2",
  moon: "glass-moon-2",
};

// Status icons: the same glass in a colour.
const STATUS = {
  ok: ["glass-circle-check-1", "good"],
  waiting: ["glass-clock-1", "waiting"],
  failed: ["glass-circle-x-1", "critical"],
  running: ["glass-circle-dots-center-1-2", "busy"],
  alert: ["glass-exclamation-triangle-1", "critical"],
};

// The icons in the menu also come in blue, as "radar-on" and so on, for the page you are on.
const MENU = ["radar", "approvals", "runs", "evals"];

/*
 * Every colour is a variable from globals.css, so dark and light each have their own metal: --metal, --blue,
 * --good and so on for the body, `edge` for its rim and `mark` for what is drawn on it. A part that sticks out
 * of the body needs to stand out from the page too, so it is a `lid`.
 */
const LIDS = new Set(["history", "checks", "scores"]);
const paint = (name) => `style="stop-color:var(--glass-${name})"`;

// The GitHub and Discord logos, from Simple Icons (CC0). They keep their own colours: Discord's blurple, and
// GitHub's black, which is white on dark.
const GITHUB =
  "M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12";
const DISCORD =
  "M20.317 4.3698a19.7913 19.7913 0 00-4.8851-1.5152.0741.0741 0 00-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 00-.0785-.037 19.7363 19.7363 0 00-4.8852 1.515.0699.0699 0 00-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 00.0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 00.0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 00-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 01-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 01.0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 01.0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 01-.0066.1276 12.2986 12.2986 0 01-1.873.8914.0766.0766 0 00-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 00.0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 00.0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 00-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189Z";

const body = 'fill="url(#glass-body)" stroke="url(#glass-edge)"';
const rays = [0, 45, 90, 135, 180, 225, 270, 315]
  .map((turn) => `<path d="M12 3.1v2.1" transform="rotate(${turn} 12 12)"/>`)
  .join("");
// Email has no logo of its own, so it is a plain blue envelope next to those two. The sun, the sidebar and
// the calendar are drawn in the same glass as the rest, because the Rune set has none that are clear this small.
const CUSTOM = {
  github: `<path d="${GITHUB}" transform="translate(1.6 1.6) scale(.867)" style="fill:var(--github)"/>`,
  discord: `<path d="${DISCORD}" transform="translate(1.2 1.2) scale(.9)" fill="#5865F2"/>`,
  email: `<rect x="2.2" y="4.4" width="19.6" height="15.2" rx="3.4" fill="url(#mail)"/><path d="m6 8.7 6 4.5 6-4.5" fill="none" stroke="#fff" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>`,
  sun: `<circle cx="12" cy="12" r="4.4" ${body}/><g stroke="#d9d9de" stroke-opacity=".85" stroke-width="1.6" stroke-linecap="round">${rays}</g>`,
  calendar: `<path d="M8 2.6v4M16 2.6v4" stroke-width="2.2" stroke-linecap="round" style="stroke:var(--glass-metal-2)"/><rect x="2.8" y="4.8" width="18.4" height="16.4" rx="3.6" ${body}/><g style="fill:var(--glass-mark-2)"><path d="M3 9h18v1.7H3z"/>${[
    [8, 14],
    [12, 14],
    [16, 14],
    [8, 17.6],
    [12, 17.6],
  ]
    .map(([x, y]) => `<circle cx="${x}" cy="${y}" r="1.25"/>`)
    .join("")}</g>`,
  panel: `<rect x="3" y="4.5" width="18" height="15" rx="3.5" ${body}/><path d="M9.2 5v14" stroke-width="1.7" style="stroke:var(--glass-mark-2)"/>`,
};

// Shared paint: the glass recipe, the report dots, and the gradients of our logo and of Future AGI's.
const stops = (...list) =>
  list
    .map(
      ([offset, color, opacity = 1]) =>
        `<stop offset="${offset}" stop-color="${color}" stop-opacity="${opacity}"/>`,
    )
    .join("");
// A dot is lit from the top left; its two colours come from the theme.
const ball = (id, tone) =>
  `<radialGradient id="${id}" cx=".34" cy=".3" r=".8"><stop offset="0" style="stop-color:var(--dot${tone}-light)"/><stop offset="1" style="stop-color:var(--dot${tone}-dark)"/></radialGradient>`;
// Our logo in brushed steel, lit from the front. Its tones come from the theme too.
const steel = (id, [x1, y1, x2, y2], tones) =>
  `<linearGradient id="${id}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" gradientUnits="userSpaceOnUse">${tones
    .map(([offset, tone]) => `<stop offset="${offset}" style="stop-color:var(--steel-${tone})"/>`)
    .join("")}</linearGradient>`;
const SAIL = [
  [0, 1],
  [0.34, 2],
  [0.62, 3],
  [1, 4],
];
const HULL = [
  [0, 1],
  [0.4, 3],
  [1, 5],
];
const DEFS = [
  steel("ship-rear", [19, 9, 7, 31], SAIL),
  steel("ship-front", [40, 4, 24, 31], SAIL),
  steel("ship-hull", [45, 32, 12, 44], HULL),
  ball("ball", ""),
  ball("ball-quiet", "-quiet"),
  ball("ball-hot", "-hot"),
  `<linearGradient id="glass-body" x1="0" y1="0" x2="0" y2="1"><stop offset="0" ${paint("metal-1")}/><stop offset="1" ${paint("metal-2")}/></linearGradient>`,
  `<linearGradient id="glass-edge" x1="0" y1="0" x2="0" y2="1"><stop offset="0" ${paint("metal-edge")}/><stop offset="1" ${paint("metal-edge")} stop-opacity="0"/></linearGradient>`,
  `<linearGradient id="mail" x1="0" y1="0" x2="0" y2="1">${stops([0, "#3da5ff"], [1, "#0b6ddb"])}</linearGradient>`,
  `<linearGradient id="fagi-1" x1="34.192" y1="6.811" x2="34.192" y2="46.9" gradientUnits="userSpaceOnUse">${stops([0, "#fff"], [1, "#e6e6e7"])}</linearGradient>`,
  `<linearGradient id="fagi-2" x1="20.045" y1="21.484" x2="20.045" y2="46.9" gradientUnits="userSpaceOnUse">${stops([0, "#f3f3f3"], [1, "#a9a9aa"])}</linearGradient>`,
  `<linearGradient id="fagi-3" x1="12.708" y1="0" x2="12.708" y2="40.09" gradientUnits="userSpaceOnUse">${stops([0, "#fff"], [1, "#e6e6e7"])}</linearGradient>`,
  `<linearGradient id="fagi-4" x1="26.855" y1="0" x2="26.855" y2="25.415" gradientUnits="userSpaceOnUse">${stops([0, "#f3f3f3"], [1, "#a9a9aa"])}</linearGradient>`,
].join("");

function glass(name, iconId, tone = "metal") {
  const variant = getIconById(iconId)?.variants.glass;
  if (!variant) {
    throw new Error(`no glass variant for ${iconId}`);
  }
  let markup = variant.markup
    .replaceAll("\r\n", "\n")
    .replaceAll('style="mask-type:alpha"', 'mask-type="alpha"')
    // Ids are prefixed with the icon id; make them unique per sprite symbol.
    .replaceAll(`${iconId}--`, `i-${name}--`)
    .replaceAll(/>\s+</g, "><")
    // Two decimals are plenty at icon size and cut the sprite by a third.
    .replaceAll(/\d+\.\d{3,}/g, (number) => String(Number(Number(number).toFixed(2))));
  if (/\sstyle=|<style|<script|\son[a-z]+=/i.test(markup)) {
    throw new Error(`${iconId}: unexpected inline style or script`);
  }
  const mark = LIDS.has(name) ? "lid" : tone === "blue" ? "blue-mark" : "mark";
  markup = markup
    .replaceAll(/stop-color="#E3E3E[35]" stop-opacity="0\.6"/g, paint(`${tone}-1`))
    .replaceAll('stop-color="#BBBBC0" stop-opacity="0.6"', paint(`${tone}-2`))
    .replaceAll(
      'stop-color="white"',
      paint(tone === "metal" || tone === "blue" ? `${tone}-edge` : "tint-edge"),
    )
    .replaceAll('stop-color="#575757"', paint(`${mark}-1`))
    .replaceAll('stop-color="#151515"', paint(`${mark}-2`))
    .replaceAll('stroke="black"', `style="stroke:var(--glass-${mark}-2)"`);
  if (/stop-color="/.test(markup)) {
    throw new Error(`${iconId}: a colour without a variable`);
  }
  return `<symbol id="i-${name}" viewBox="${variant.viewBox}">${markup}</symbol>`;
}

const symbols = [
  ...Object.entries(GLASS).map(([name, id]) => glass(name, id)),
  ...MENU.map((name) => glass(`${name}-on`, GLASS[name], "blue")),
  ...Object.entries(STATUS).map(([name, [id, tone]]) => glass(name, id, tone)),
  ...Object.entries(CUSTOM).map(
    ([name, markup]) => `<symbol id="i-${name}" viewBox="0 0 24 24">${markup}</symbol>`,
  ),
];
const names = [
  ...Object.keys(GLASS),
  ...MENU.map((name) => `${name}-on`),
  ...Object.keys(STATUS),
  ...Object.keys(CUSTOM),
];
const sprite = `<svg xmlns="http://www.w3.org/2000/svg" class="sprite" aria-hidden="true"><defs>${DEFS}</defs>${symbols.join("")}</svg>`;

writeFileSync(
  join(import.meta.dirname, "..", "src", "components", "icon-sprite.ts"),
  `// Generated by scripts/build-icons.mjs. Do not edit by hand.
// Glass icons: runeicons (Apache-2.0). GitHub and Discord marks: Simple Icons (CC0).
export type IconName =
${names.map((name) => `  | "${name}"`).join("\n")};

export const ICON_SPRITE = ${JSON.stringify(sprite)};
`,
);
console.log(`wrote ${symbols.length} icons, ${(sprite.length / 1024).toFixed(1)} KB`);
