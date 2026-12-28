// mock-test.js — offline checks for bot.js + tactical-advisor.js.
// No network, no API key: the LLM path is exercised with a mocked fetch.
// Run: node mock-test.js   (exit code 0 = all checks passed)

"use strict";

const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const advisor = require("./tactical-advisor.js");

const FP = 65536;

function loadController(plan) {
  const sandbox = {};
  if (plan) sandbox.__BATTLE_TACTICAL_PLAN__ = plan;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "bot.js"), "utf8"), sandbox);
  const terrain = new Array(128 * 128).fill(0);
  sandbox.controller.hello({
    side: 0, // home is on the west edge, so retreating means heading -x
    rules: {
      terrainSpeed: [1, 0.5, 0, 0.6, 0, 1, 0, 1, 0],
      units: {
        mbt: { hp: 160, turnRate: 64, gun: { mode: "direct", maxRange: 30 * FP, minRange: 0, aimTolerance: 102 } },
        scout: { hp: 60, turnRate: 96, gun: { mode: "direct", maxRange: 18 * FP, minRange: 0, aimTolerance: 102 } },
        artillery: {
          hp: 70, turnRate: 48,
          gun: { mode: "indirect", maxRange: 60 * FP, minRange: 10 * FP, aimTolerance: 102 },
          secondary: { maxRange: 8 * FP },
        },
      },
    },
    map: { width: 128, height: 128, terrain },
  });
  return sandbox.controller;
}

function unit(kind, hp, maxHp, extra = {}) {
  return {
    id: 1, kind, x: 64 * FP, y: 64 * FP, heading: 0, turret: 0,
    hp, maxHp, reload: 0, reload2: 0, alive: true, blocked: false, ...extra,
  };
}
function obs(units, contacts = []) {
  return { units, contacts, objectives: [], canMove: true };
}
// Heading east (0) with home to the west: a retreat order must steer hard
// toward the turn-around instead of driving straight on.
function assertRetreating(order, label) {
  assert.ok(order.throttle > 0, `${label}: expected forward throttle toward home, got ${order.throttle}`);
  assert.ok(Math.abs(order.steer) >= FP / 2, `${label}: expected hard steer toward home, got steer=${order.steer}`);
}

async function main() {
  // 1. Low-hp MBT with NO contacts retreats (the original bug: retreat was
  //    gated on having a target, so this unit drove at the objective).
  {
    const c = loadController();
    const [order] = c.tick(obs([unit("mbt", 20, 160)])).units;
    assertRetreating(order, "mbt no-contact retreat");
    console.log("ok 1: low-hp MBT without contacts retreats");
  }

  // 2. Low-hp scout retreats too (originally scouts were excluded), and
  //    still fires at a contact in range while falling back.
  {
    const c = loadController();
    const contact = { id: 9, kind: "mbt", x: 74 * FP, y: 64 * FP, hpFrac: FP / 2 };
    const [order] = c.tick(obs([unit("scout", 5, 60)], [contact])).units;
    assertRetreating(order, "scout retreat");
    assert.strictEqual(order.fire, true, "scout should keep firing while retreating");
    console.log("ok 2: low-hp scout retreats and keeps firing");
  }

  // 3. Focus fire uses contact hpFrac: the weaker contact (hpFrac 1/8)
  //    is aimed at even though the full-hp contact is nearer. With the
  //    old c.hp read (always undefined -> 100) this picked the nearest.
  {
    const c = loadController();
    const nearFull = { id: 8, kind: "mbt", x: 74 * FP, y: 64 * FP, hpFrac: FP };
    const farWeak = { id: 9, kind: "mbt", x: 84 * FP, y: 64 * FP, hpFrac: FP / 8 };
    const [order] = c.tick(obs([unit("mbt", 160, 160)], [nearFull, farWeak])).units;
    assert.strictEqual(order.aimAt[0], farWeak.x, "should focus the weakest contact");
    assert.strictEqual(order.aimAt[1], farWeak.y);
    console.log("ok 3: focus fire picks weakest contact via hpFrac");
  }

  // 4. Healthy unit with no contacts still advances (no spurious retreat).
  {
    const c = loadController();
    const [order] = c.tick(obs([unit("mbt", 160, 160)])).units;
    assert.strictEqual(order.throttle, FP, "healthy MBT should drive at full throttle");
    console.log("ok 4: healthy unit advances normally");
  }

  // 5. Advisor fallback: no API key -> heuristic plan, no throw.
  {
    const r = await advisor.requestTacticalPlan({ state: advisor.SAMPLE_STATE, apiKey: "" });
    assert.strictEqual(r.source, "heuristic");
    assert.deepStrictEqual(
      { focus: r.plan.focus, retreatHpFrac: r.plan.retreatHpFrac, rangeBandFrac: r.plan.rangeBandFrac },
      { focus: "weakest", retreatHpFrac: 0.3, rangeBandFrac: 0.7 }
    );
    console.log("ok 5: advisor falls back to heuristic plan without a key");
  }

  // 6. Advisor LLM path with mocked fetch: sends the Nebius request shape
  //    (OpenAI-compatible, env-configurable model) and clamps the reply.
  {
    let seen;
    const mockFetch = async (url, init) => {
      seen = { url, init };
      return {
        ok: true,
        json: async () => ({
          choices: [{ message: { content: '```json\n{"focus":"nearest","retreatHpFrac":0.9,"rangeBandFrac":0.85,"rationale":"Outnumbered up close."}\n```' } }],
        }),
      };
    };
    const r = await advisor.requestTacticalPlan({
      state: advisor.SAMPLE_STATE, apiKey: "test-key", fetchImpl: mockFetch,
    });
    assert.strictEqual(seen.url, "https://api.tokenfactory.nebius.com/v1/chat/completions");
    const body = JSON.parse(seen.init.body);
    assert.strictEqual(body.model, "Qwen/Qwen3-30B-A3B-Instruct-2507");
    assert.ok(body.messages[1].content.includes("hpFrac"), "prompt summary should carry contact hpFrac");
    assert.strictEqual(r.source, "nebius");
    assert.strictEqual(r.plan.focus, "nearest");
    assert.strictEqual(r.plan.retreatHpFrac, 0.6, "retreatHpFrac clamped to 0.6");
    assert.strictEqual(r.plan.rangeBandFrac, 0.85);
    console.log("ok 6: advisor parses + clamps a mocked Nebius reply");
  }

  // 7. Advisor survives an LLM HTTP error via the heuristic fallback.
  {
    const r = await advisor.requestTacticalPlan({
      state: advisor.SAMPLE_STATE,
      apiKey: "test-key",
      fetchImpl: async () => ({ ok: false, status: 500 }),
    });
    assert.strictEqual(r.source, "heuristic");
    console.log("ok 7: advisor falls back on LLM HTTP error");
  }

  // 8. An LLM plan actually steers bot.js: focus=nearest aims at the near
  //    full-hp contact, and a raised retreat threshold sends a 40%-hp unit home.
  {
    const c = loadController({ focus: "nearest", retreatHpFrac: 0.5, rangeBandFrac: 0.7 });
    const nearFull = { id: 8, kind: "mbt", x: 74 * FP, y: 64 * FP, hpFrac: FP };
    const farWeak = { id: 9, kind: "mbt", x: 84 * FP, y: 64 * FP, hpFrac: FP / 8 };
    const [order] = c.tick(obs([unit("mbt", 160, 160)], [nearFull, farWeak])).units;
    assert.strictEqual(order.aimAt[0], nearFull.x, "plan focus=nearest should aim near");
    assert.strictEqual(order.aimAt[1], nearFull.y);
    const [hurt] = c.tick(obs([unit("mbt", 64, 160)])).units; // 40% hp < 50% threshold
    assertRetreating(hurt, "plan retreat threshold");
    console.log("ok 8: embedded LLM plan steers targeting + retreat in bot.js");
  }

  console.log("all mock tests passed");
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
