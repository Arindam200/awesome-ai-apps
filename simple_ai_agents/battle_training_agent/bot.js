// battle.training Armor controller — "focus & kite" example
// Improvements over the official starter:
//  1. Focus fire: every gun picks the weakest visible enemy in range
//     (lowest hp, distance as tie-break) instead of each unit's nearest.
//  2. Range band: gun units hold ~70% of max gun range — advance when
//     farther, back off when closer — instead of stopping dead.
//  3. Low-hp retreat: a unit under 30% hp falls back toward its own
//     spawn side while still firing, trading ground for survival.
//  4. Scouts keep moving (they spot for the squad) and only stop to
//     shoot when nothing is close.
// Terrain handling follows the starter: passability comes from
// h.rules.terrainSpeed[class] > 0, so city buildings (class 8) are
// avoided on Season 3 maps.
// Test: node local-test.mjs bot.js --seeds 20 --vs brawler,holder,random,hunter --rules s3

const FP = 65536;
const FULL = 4096;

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
// weakest contact this unit can actually hit, else nearest contact
function pickTarget(u, spec, contacts) {
  let inRange = null, inScore = Infinity, near = null, nearD = Infinity;
  for (const c of contacts) {
    const d = dist(u.x, u.y, c.x, c.y);
    if (d < nearD) { nearD = d; near = c; }
    if (spec.gun.mode !== "none" && d <= spec.gun.maxRange && d >= (spec.gun.minRange || 0)) {
      const score = (c.hp ?? 100) * 1000 + d / FP; // focus fire on the weakest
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
      const hpFrac = spec.hp ? u.hp / spec.hp : 1;

      // movement
      let goal = pickObjective(o.objectives, u.x, u.y);
      if (target && spec.gun.mode !== "none" && u.kind !== "scout") {
        const band = spec.gun.maxRange * 0.7;
        if (hpFrac < 0.3) goal = home;                              // retreat, keep firing
        else if (td > band * 1.15) goal = [target.x, target.y];     // close in
        else if (td < band * 0.6) goal = [u.x * 2 - target.x, u.y * 2 - target.y]; // kite back
        else goal = null;                                           // in the band: hold & shoot
      }
      if (u.kind === "artillery" && target && td < spec.gun.minRange * 1.5) {
        goal = [u.x * 2 - target.x, u.y * 2 - target.y];
      }
      if (goal && o.canMove) drive(order, u, spec, goal);

      // weapons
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
