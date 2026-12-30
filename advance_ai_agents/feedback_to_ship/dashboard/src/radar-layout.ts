import { peopleLine } from "./format";
import type { Category, RadarTheme, Source } from "./types";

/**
 * Places every report of the week on the radar, in a SIZE × SIZE box.
 *
 * - One dot is one report (or `unit` reports in a very busy week).
 * - The dots of one theme sit together in a cluster.
 * - The closer a cluster is to the centre, the higher the theme's impact.
 * - Each category has its own slice.
 */
export const SIZE = 640;
export const CENTRE = SIZE / 2;
/** The ring that holds the category names, and the edge of the area below it. */
export const RIM = 306;
export const FIELD = 272;
/** Distance from the centre at the highest impact on screen, and where an impact of 0 would sit. */
const NEAREST = 88;
const FARTHEST = 250;
/** A quiet week is still measured against this, so one small theme never lands in the centre. */
const MIN_IMPACT_SCALE = 10;
const MAX_DOTS = 420;
const GAP = 12;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

const CATEGORY_ORDER: readonly Category[] = [
  "bug",
  "billing",
  "feature",
  "ux",
  "question",
  "praise",
  "other",
];

export interface Dot {
  readonly x: number;
  readonly y: number;
  readonly source: Source | null;
}

export interface Cluster {
  readonly theme: RadarTheme;
  readonly x: number;
  readonly y: number;
  /** Clockwise from the top, in radians. */
  readonly angle: number;
  readonly radius: number;
  readonly dots: readonly Dot[];
}

export interface Slice {
  readonly category: Category;
  readonly start: number;
  readonly end: number;
}

export type Side = "right" | "left" | "below" | "above";

/** A theme name on the radar. `x` and `y` are the middle of the edge that faces the dots. */
export interface Name {
  readonly cluster: Cluster;
  readonly side: Side;
  readonly x: number;
  readonly y: number;
}

/** Names keep the same size on every screen, so these are pixels. `character` is an average width. */
export interface NameText {
  readonly fontSize: number;
  readonly lineHeight: number;
  readonly character: number;
  readonly maxWidth: number;
}

export interface RadarLayout {
  readonly clusters: readonly Cluster[];
  /** The clusters whose name is always shown. */
  readonly names: readonly Name[];
  readonly nameText: NameText;
  readonly slices: readonly Slice[];
  /** Radii of the impact rings, with the impact each one stands for. */
  readonly rings: readonly { readonly impact: number; readonly radius: number }[];
  readonly dotRadius: number;
  /** Reports per dot. */
  readonly unit: number;
}

export const polar = (angle: number, radius: number) => ({
  x: CENTRE + Math.sin(angle) * radius,
  y: CENTRE - Math.cos(angle) * radius,
});

/** 1, 2, 5, 10, 20, 50…: the smallest "nice" step that is at least `value`. */
export function niceStep(value: number): number {
  const power = 10 ** Math.floor(Math.log10(Math.max(value, 1)));
  return ([1, 2, 5, 10].find((step) => step * power >= value) ?? 10) * power;
}

/** `count` dots packed like sunflower seeds around 0, 0. */
function pack(count: number, spacing: number): { x: number; y: number }[] {
  const dots = Array.from({ length: count }, (_, index) => {
    const radius = (spacing / 1.75) * Math.sqrt(index + 0.5);
    return { x: Math.cos(index * GOLDEN_ANGLE) * radius, y: Math.sin(index * GOLDEN_ANGLE) * radius };
  });
  const middle = {
    x: dots.reduce((sum, dot) => sum + dot.x, 0) / count,
    y: dots.reduce((sum, dot) => sum + dot.y, 0) / count,
  };
  return dots.map((dot) => ({ x: dot.x - middle.x, y: dot.y - middle.y }));
}

/** Which channel each dot came from, mixed evenly so no channel ends up on one side of the cluster. */
function channelsOf(theme: RadarTheme, dots: number): (Source | null)[] {
  const channels = (Object.entries(theme.sources) as [Source, number][]).flatMap(([source, reports]) =>
    Array.from({ length: reports }, (_, index) => ({ source, at: (index + 0.5) / reports })),
  );
  channels.sort((a, b) => a.at - b.at);
  return Array.from(
    { length: dots },
    (_, index) => channels[Math.floor((index * channels.length) / dots)]?.source ?? null,
  );
}

/** Spikes and P0 bugs keep their name on the radar; more than this many would crowd it. */
const MAX_NAMES = 3;
/** How far the rings around a spike travel, in units. Names stay outside of them. */
export const PULSE = 20;
const SIDES: readonly Side[] = ["right", "left", "below", "above"];

/** Where a name can go: beside, above or below its dots, optionally slid along by part of its own size. */
function namePosition(cluster: Cluster, side: Side, slide: number, text: NameText, pixelsPerUnit: number) {
  const { theme, radius } = cluster;
  const title = theme.title.length * text.character;
  const widest = Math.max(title, peopleLine(theme).length * text.character);
  const width = Math.min(text.maxWidth, widest) / pixelsPerUnit;
  const height = (text.lineHeight * (title > text.maxWidth ? 3 : 2)) / pixelsPerUnit;
  const reach = radius + (theme.isSpike ? PULSE + 8 : 12);
  const x =
    side === "right" ? cluster.x + reach : side === "left" ? cluster.x - reach : cluster.x + slide * width;
  const y =
    side === "below" ? cluster.y + reach : side === "above" ? cluster.y - reach : cluster.y + slide * height;
  const left = side === "right" ? x : side === "left" ? x - width : x - width / 2;
  const top = side === "below" ? y : side === "above" ? y - height : y - height / 2;
  return { side, x, y, box: { left, top, right: left + width, bottom: top + height } };
}

/** Puts each name where it covers no dots, no logo and no other name, and stays on the radar. */
function placeNames(clusters: readonly Cluster[], text: NameText, pixelsPerUnit: number) {
  const named = clusters.filter(({ theme }) => theme.isSpike || theme.urgency === "p0").slice(0, MAX_NAMES);
  const names: (Name & { box: ReturnType<typeof namePosition>["box"] })[] = [];
  let cost = 0;
  for (const cluster of named) {
    const options = SIDES.flatMap((side) => [0, 0.4, -0.4].map((slide) => ({ side, slide }))).map(
      ({ side, slide }) => {
        const position = namePosition(cluster, side, slide, text, pixelsPerUnit);
        const { box } = position;
        const isNear = (x: number, y: number, radius: number) =>
          Math.hypot(
            x - Math.min(box.right, Math.max(box.left, x)),
            y - Math.min(box.bottom, Math.max(box.top, y)),
          ) < radius;
        const overNames = names.some(
          (other) =>
            box.left < other.box.right &&
            box.right > other.box.left &&
            box.top < other.box.bottom &&
            box.bottom > other.box.top,
        );
        const overDots = clusters.some(
          (other) =>
            other !== cluster && isNear(other.x, other.y, other.radius + (other.theme.isSpike ? PULSE : 8)),
        );
        const corners = [box.left, box.right].flatMap((x) => [box.top, box.bottom].map((y) => ({ x, y })));
        const offTheRadar = corners.some(({ x, y }) => Math.min(x, y) < 0 || Math.max(x, y) > SIZE);
        const overTheRim = corners.filter(({ x, y }) => Math.hypot(x - CENTRE, y - CENTRE) > FIELD).length;
        const blocked = overNames || overDots || offTheRadar || isNear(CENTRE, CENTRE, 24);
        return { ...position, blocked, cost: (blocked ? 10 : 0) + overTheRim + (slide === 0 ? 0 : 0.2) };
      },
    );
    const best = options.reduce((a, b) => (b.cost < a.cost ? b : a));
    cost += best.cost;
    // Without a free spot a name stays off: pointing at the dots shows it, and the list has it too.
    if (!best.blocked) {
      names.push({ cluster, side: best.side, x: best.x, y: best.y, box: best.box });
    }
  }
  return { names, cost };
}

interface Node {
  readonly theme: RadarTheme;
  readonly offsets: readonly { x: number; y: number }[];
  readonly radius: number;
  distance: number;
  angle: number;
}

/** How far the whole radar may turn to make room for names: far enough to help, still recognisable. */
const TURNS = [0, 10, -10, 20, -20, 30, -30, 40, -40, 50, -50, 60, -60].map(
  (degrees) => (degrees * Math.PI) / 180,
);

/** `width` is how wide the radar is on screen, in pixels. */
export function layoutRadar(themes: readonly RadarTheme[], width: number): RadarLayout {
  const nameText: NameText =
    width < 440
      ? { fontSize: 12, lineHeight: 16, character: 6.6, maxWidth: 150 }
      : { fontSize: 13, lineHeight: 18, character: 7.1, maxWidth: 176 };
  const reports = themes.reduce((sum, theme) => sum + theme.items, 0);
  const unit = niceStep(reports / MAX_DOTS);
  const spacing = Math.min(16.5, Math.max(5, 16.5 * Math.sqrt((60 * unit) / Math.max(reports, 1))));
  const dotRadius = spacing * 0.36;

  const scale = Math.max(MIN_IMPACT_SCALE, ...themes.map((theme) => theme.weightedImpact));
  const distanceOf = (impact: number) =>
    NEAREST + (FARTHEST - NEAREST) * (1 - Math.sqrt(Math.min(impact, scale) / scale));

  const nodes: Node[] = themes.map((theme) => {
    const offsets = pack(Math.max(1, Math.round(theme.items / unit)), spacing);
    const radius = Math.max(...offsets.map((dot) => Math.hypot(dot.x, dot.y))) + dotRadius;
    return { theme, offsets, radius, distance: distanceOf(theme.weightedImpact), angle: 0 };
  });

  const slices = sliceUp(nodes);
  for (const slice of slices) {
    spread(
      nodes.filter((node) => node.theme.category === slice.category),
      slice,
    );
  }

  // The channel of each dot doesn't depend on the turn, so it is worked out once.
  const channelsByNode = nodes.map((node) => channelsOf(node.theme, node.offsets.length));
  const turned = (turn: number): Cluster[] =>
    nodes.map((node, nodeIndex) => {
      const angle = node.angle + turn;
      const { x, y } = polar(angle, node.distance);
      const channels = channelsByNode[nodeIndex] ?? [];
      return {
        theme: node.theme,
        x,
        y,
        angle,
        radius: node.radius,
        dots: node.offsets.map((dot, index) => ({
          x: x + dot.x,
          y: y + dot.y,
          source: channels[index] ?? null,
        })),
      };
    });
  const best = TURNS.map((turn) => {
    const clusters = turned(turn);
    const { names, cost } = placeNames(clusters, nameText, width / SIZE);
    return { turn, clusters, names, cost: cost + Math.abs(turn) * 0.2 };
  }).reduce((a, b) => (b.cost < a.cost ? b : a));

  const step = niceStep(scale / 3);
  const rings = [step * 2, step, step / 4]
    .map((impact) => Math.round(impact))
    .filter((impact, index, all) => impact >= 1 && impact < scale && all.indexOf(impact) === index)
    .map((impact) => ({ impact, radius: distanceOf(impact) }));

  return {
    clusters: best.clusters,
    names: best.names,
    nameText,
    slices: slices.map((slice) => ({ ...slice, start: slice.start + best.turn, end: slice.end + best.turn })),
    rings,
    dotRadius,
    unit,
  };
}

/** Half the angle a cluster needs at its distance from the centre. */
const halfWidth = (node: Node) => Math.asin(Math.min(0.95, (node.radius + GAP / 2) / node.distance));

/** Gives each category a slice as wide as its clusters need. */
function sliceUp(nodes: readonly Node[]): Slice[] {
  const present = CATEGORY_ORDER.filter((category) => nodes.some((node) => node.theme.category === category));
  const weights = present.map((category) => {
    const need = nodes
      .filter((node) => node.theme.category === category)
      .reduce((sum, node) => sum + halfWidth(node) * 2, 0);
    return 0.3 + need ** 0.8;
  });
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  // The first slice starts at the left and runs over the top.
  let start = -Math.PI * 0.62;
  return present.map((category, index) => {
    const end = start + ((weights[index] ?? 0) / total) * Math.PI * 2;
    const slice = { category, start, end };
    start = end;
    return slice;
  });
}

/** Spreads the clusters of one slice so they don't touch. Angles move first: distance carries meaning. */
function spread(nodes: Node[], slice: Slice): void {
  const width = slice.end - slice.start;
  const clamp = (node: Node) => {
    const margin = Math.min(halfWidth(node), width / 2);
    node.angle = Math.min(slice.end - margin, Math.max(slice.start + margin, node.angle));
  };
  // Highest impact in the middle, the next two at the far ends (they are close to the centre, where angles
  // are tight), the rest filling the space in between.
  const order = [...nodes].sort((a, b) => a.distance - b.distance);
  const pairs = Math.max(1, Math.ceil((nodes.length - 1) / 2));
  order.forEach((node, index) => {
    const side = index % 2 === 0 ? 1 : -1;
    const step = index === 0 ? 0 : (pairs - Math.ceil(index / 2) + 1) / pairs;
    node.angle = (slice.start + slice.end) / 2 + (side * step * width) / 2;
    clamp(node);
  });

  const relax = (): boolean => {
    let touching = false;
    for (let i = 0; i < order.length; i++) {
      for (let j = i + 1; j < order.length; j++) {
        const [a, b] = [order[i], order[j]];
        if (!a || !b) {
          continue;
        }
        const from = polar(a.angle, a.distance);
        const to = polar(b.angle, b.distance);
        const overlap = a.radius + b.radius + GAP - Math.hypot(to.x - from.x, to.y - from.y);
        if (overlap > 0.5) {
          touching = true;
          const direction = b.angle >= a.angle ? 1 : -1;
          a.angle -= (direction * overlap) / 2 / a.distance;
          b.angle += (direction * overlap) / 2 / b.distance;
          clamp(a);
          clamp(b);
        }
      }
    }
    return touching;
  };

  // A crowded slice can run out of angle; only then do its smallest themes move outwards or inwards a bit.
  for (let round = 0; round < 8; round++) {
    let touching = true;
    for (let pass = 0; pass < 120 && touching; pass++) {
      touching = relax();
    }
    if (!touching) {
      return;
    }
    order.forEach((node, index) => {
      if (index > 0) {
        const nudge = (index % 2 === 0 ? -1 : 1) * 4;
        node.distance = Math.min(FIELD - node.radius - 4, node.distance + nudge);
      }
    });
  }
}
