// battle.training Armor controller — LLM-advised "focus & kite" example
//
// Architecture (important): the battle.training arena runs controllers in an
// isolated QuickJS VM with no network, no fetch and no require, so an LLM
// cannot be called from inside tick(). Instead, tactical-advisor.js runs on
// your own machine (Node.js), sends a battlefield summary to Nebius Token
// Factory, and returns a small tactical plan:
//
//   { focus: "weakest" | "nearest" | "strongest",
//     retreatHpFrac: 0.3,        // fall back below this hp fraction
//     rangeBandFrac: 0.7,        // hold this fraction of max gun range
//     rationale: "..." }
//
// Embed the plan before uploading (the advisor's --emit-js prints exactly
// this line), or set it from a Node harness:
//
//   globalThis.__BATTLE_TACTICAL_PLAN__ = { ... };
//
// With no plan set, the built-in heuristic defaults below are used, so this
// file also runs standalone with no API key anywhere.
//
// Per-tick behaviour:
//  1. Focus fire: guns pick a target per plan.focus (default: weakest
//     visible enemy in range). Contact health comes from c.hpFrac
//     (0..65536, nearest eighth) — contacts have no c.hp field.
//  2. Range band: gun units hold ~plan.rangeBandFrac of max gun range.
//  3. Low-hp retreat: ANY unit (scouts included, contact or not) under
//     plan.retreatHpFrac of its max hp falls back toward its own spawn
//     side while still firing. Own health is u.hp / u.maxHp.
// Terrain handling follows the starter: passability comes from
// h.rules.terrainSpeed[class] > 0, so city buildings (class 8) are
// avoided on Season 3 maps.
// Test: node local-test.mjs bot.js --seeds 20 --vs brawler,holder,random,hunter --rules s3
// Offline checks (no network, no key): node mock-test.js

const FP = 65536;
const FULL = 4096;

const DEFAULT_PLAN = { focus: "weakest", retreatHpFrac: 0.3, rangeBandFrac: 0.7 };
let plan = { ...DEFAULT_PLAN };

function sanitizePlan(raw) {
  const p = { ...DEFAULT_PLAN };
  if (!raw || typeof raw !== "object") return p;
  if (["weakest", "nearest", "strongest"].includes(raw.focus)) p.focus = raw.focus;
  if (Number.isFinite(raw.retreatHpFrac)) {
    p.retreatHpFrac = Math.min(0.6, Math.max(0.05, raw.retreatHpFrac));
  }
  if (Number.isFinite(raw.rangeBandFrac)) {
    p.rangeBandFrac = Math.min(0.95, Math.max(0.3, raw.rangeBandFrac));
  }
  return p;
}

let rules, map, side, hill, home;

function dist(ax, ay, bx, by) { return Math.hypot(bx - ax, by - ay); }
function angleTo(ax, ay, bx, by) {
  return Math.round((Math.atan2(by - ay, bx - ax) / (2 * Math.PI)) * FULL) & (FULL - 1);
}
function angDiff(a, b) { const d = (b - a) & (FULL - 1); return d > FULL / 2 ? d - FULL : d; }
function passable(x, y) {
  const tx = Math.floor(x / FP), ty = Math.floor(y / FP);
  if (tx < 0 || ty < 0 || tx >= map.width || ty >= map.height) return false;
  return (rules.terrainSpeed[map.terrain[ty * map.width + tx]] ?? 0) > 0;
}
function pickObjective(objectives, x, y) {
  let best = null, score = -1;
  for (const o of objectives || []) {
    if (o.owner === side && o.state === "held") continue;
    const s = o.weight / (1 + dist(x, y, o.x, o.y) / FP);
    if (s > score) { score = s; best = o; }
  }
  return best ? [best.x, best.y] : hill;
}
// Contact health fraction in 0..1. The controller API gives contacts
// hpFrac in 0..65536 (rounded to the nearest eighth); there is no c.hp.
function contactHpFrac(c) {
  if (Number.isFinite(c.hpFrac)) return Math.min(1, Math.max(0, c.hpFrac / FP));
  return 1; // unknown health: assume full, never crash on a missing field
}
// Target per plan.focus among contacts this unit can actually hit,
// else the nearest contact (so movement still closes on something).
function pickTarget(u, spec, contacts) {
  let inRange = null, inScore = Infinity, near = null, nearD = Infinity;
  for (const c of contacts) {
    const d = dist(u.x, u.y, c.x, c.y);
    if (d < nearD) { nearD = d; near = c; }
    if (spec.gun.mode !== "none" && d <= spec.gun.maxRange && d >= (spec.gun.minRange || 0)) {
      let score;
      if (plan.focus === "nearest") score = d / FP;
      else if (plan.focus === "strongest") score = -contactHpFrac(c) * 1000 + d / FP;
      else score = contactHpFrac(c) * 1000 + d / FP; // weakest: focus fire
      if (score < inScore) { inScore = score; inRange = c; }
    }
  }
  return { target: inRange || near, dist: inRange ? dist(u.x, u.y, inRange.x, inRange.y) : nearD };
}
function drive(order, u, spec, goal) {
  let want = angleTo(u.x, u.y, goal[0], goal[1]);
  for (const off of [0, 341, -341, 683, -683, 1024, -1024]) {
    const a = (want + off) & (FULL - 1);
    const rad = (a / FULL) * 2 * Math.PI;
    if (passable(u.x + Math.cos(rad) * FP * 1.5, u.y + Math.sin(rad) * FP * 1.5)) { want = a; break; }
  }
  const d = angDiff(u.heading, want);
  order.steer = Math.max(-FP, Math.min(FP, Math.round((d / spec.turnRate) * FP)));
  order.throttle = Math.abs(d) > 512 ? Math.round(FP * 0.2) : FP;
  if (u.blocked) { order.throttle = -FP; order.steer = FP; }
}

globalThis.controller = {
  draft(h) {
    const d = h.draft;
    if (!d) return undefined;
    const pick = ["mbt", "mbt", "scout", "scout"];
    const cost = pick.reduce((c, k) => c + (d.costs[k] ?? 99), 0);
    return cost <= d.budget && pick.every(k => d.roster.includes(k)) ? pick : undefined;
  },

  hello(h) {
    rules = h.rules; map = h.map; side = h.side;
    plan = sanitizePlan(globalThis.__BATTLE_TACTICAL_PLAN__);
    hill = [Math.floor(map.width / 2) * FP + FP / 2, Math.floor(map.height / 2) * FP + FP / 2];
    home = side === 0 ? [FP * 2, hill[1]] : [(map.width - 2) * FP, hill[1]];
  },

  tick(o) {
    const units = [];
    for (const u of o.units) {
      if (!u.alive) continue;
      const spec = rules.units[u.kind];
      const order = { id: u.id };
      const { target, dist: td } = pickTarget(u, spec, o.contacts);
      const maxHp = u.maxHp ?? spec.hp;
      const hpFrac = maxHp ? u.hp / maxHp : 1;
      const retreating = hpFrac < plan.retreatHpFrac;

      // Movement. Retreat is decided from health alone, before any
      // target-dependent logic, so a damaged unit falls back even with
      // no contact in sight and even if it is a scout. Nothing below
      // (range band, artillery spacing) may override the retreat goal.
      let goal;
      if (retreating) {
        goal = home;
      } else if (target && spec.gun.mode !== "none" && u.kind !== "scout") {
        const band = spec.gun.maxRange * plan.rangeBandFrac;
        if (td > band * 1.15) goal = [target.x, target.y];     // close in
        else if (td < band * 0.6) goal = [u.x * 2 - target.x, u.y * 2 - target.y]; // kite back
        else goal = null;                                       // in the band: hold & shoot
      } else {
        goal = pickObjective(o.objectives, u.x, u.y);
      }
      if (!retreating && u.kind === "artillery" && target && td < spec.gun.minRange * 1.5) {
        goal = [u.x * 2 - target.x, u.y * 2 - target.y];
      }
      if (goal && o.canMove) drive(order, u, spec, goal);

      // Weapons stay independent of movement: retreating units keep firing.
      if (target) {
        if (spec.gun.mode === "none") {
          if (spec.secondary && u.reload2 === 0 && td <= spec.secondary.maxRange) order.fire = true;
        } else if (spec.gun.mode === "direct") {
          order.aimAt = [target.x, target.y];
          const aimed = Math.abs(angDiff(u.turret, angleTo(u.x, u.y, target.x, target.y))) <= spec.gun.aimTolerance;
          if (u.reload === 0 && aimed && td <= spec.gun.maxRange) order.fire = true;
        } else if (u.reload === 0 && td >= spec.gun.minRange && td <= spec.gun.maxRange) {
          order.fire = [target.x, target.y];
        }
      }
      units.push(order);
    }
    return { units };
  },
};
