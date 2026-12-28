// tactical-advisor.js — host-side LLM tactical advisor for bot.js
//
// Why host-side? battle.training controllers run in an isolated QuickJS VM
// with no network, so the LLM call cannot happen inside tick(). This script
// runs on your machine instead: it summarises a battlefield state, asks a
// Nebius Token Factory model (OpenAI-compatible chat completions) for a
// tactical plan, validates/clamps the reply, and prints the plan as JSON —
// or, with --emit-js, as the one line you prepend to bot.js before upload:
//
//   NEBIUS_API_KEY=... node tactical-advisor.js state.json --emit-js > plan.js
//   cat plan.js bot.js > upload.js
//
// No key, a network error, a timeout, or an unparsable reply all fall back
// to the same heuristic defaults bot.js ships with, so the example runs
// end to end with no account and no key. Nothing here needs npm packages:
// Node.js 18+ (global fetch) is enough.
//
// Environment variables:
//   NEBIUS_API_KEY   Nebius Token Factory API key (optional; see fallback)
//   NEBIUS_MODEL     model id (default Qwen/Qwen3-30B-A3B-Instruct-2507)
//   NEBIUS_BASE_URL  API base (default https://api.tokenfactory.nebius.com/v1)

"use strict";

const FP = 65536;
const DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1";
const DEFAULT_MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507";
const HEURISTIC_PLAN = {
  focus: "weakest",
  retreatHpFrac: 0.3,
  rangeBandFrac: 0.7,
  rationale: "Heuristic default: focus the weakest contact, hold 70% of gun range, retreat under 30% hp.",
};

// Compact, model-friendly summary of an observation. Accepts engine units
// (positions Q16.16, contact hpFrac 0..65536) as tick() receives them.
function summarizeState(state = {}) {
  const units = (state.units || []).filter((u) => u.alive !== false);
  const contacts = state.contacts || [];
  const objectives = state.objectives || [];
  const hpFracOf = (u) => {
    const max = u.maxHp ?? u.hp;
    return max ? Math.round((u.hp / max) * 100) / 100 : 1;
  };
  return {
    tick: state.tick ?? null,
    score: state.score ?? null,
    ownUnits: units.map((u) => ({ kind: u.kind, hpFrac: hpFracOf(u) })),
    ownAvgHpFrac: units.length
      ? Math.round((units.reduce((s, u) => s + hpFracOf(u), 0) / units.length) * 100) / 100
      : null,
    contacts: contacts.map((c) => ({
      kind: c.kind,
      // Contacts expose hpFrac in 0..65536 and have no hp field.
      hpFrac: Number.isFinite(c.hpFrac) ? Math.round((c.hpFrac / FP) * 100) / 100 : null,
    })),
    objectives: objectives.map((o) => ({ weight: o.weight, owner: o.owner, state: o.state })),
  };
}

// Validate and clamp anything the model (or a hand-written plan) returns.
// Unknown or out-of-range values fall back to the heuristic defaults.
function sanitizePlan(raw) {
  const plan = { ...HEURISTIC_PLAN };
  if (!raw || typeof raw !== "object") return plan;
  if (["weakest", "nearest", "strongest"].includes(raw.focus)) plan.focus = raw.focus;
  if (Number.isFinite(raw.retreatHpFrac)) {
    plan.retreatHpFrac = Math.min(0.6, Math.max(0.05, raw.retreatHpFrac));
  }
  if (Number.isFinite(raw.rangeBandFrac)) {
    plan.rangeBandFrac = Math.min(0.95, Math.max(0.3, raw.rangeBandFrac));
  }
  if (typeof raw.rationale === "string" && raw.rationale.trim()) {
    plan.rationale = raw.rationale.trim().slice(0, 300);
  }
  return plan;
}

function buildPrompt(summary) {
  return [
    "You are the tactical advisor for a battle.training Armor squad (tanks and scouts).",
    "Given the battlefield summary, choose a tactical plan for the next phase of the match.",
    "Reply with ONLY a JSON object, no markdown fences, with exactly these fields:",
    '{"focus":"weakest"|"nearest"|"strongest","retreatHpFrac":<0.05-0.6>,',
    '"rangeBandFrac":<0.3-0.95>,"rationale":"<one short sentence>"}',
    "focus=weakest concentrates fire to finish damaged enemies; nearest is safer when",
    "outnumbered up close; strongest is for breaking a fresh heavy. retreatHpFrac is the",
    "own-hp fraction below which a unit falls back. rangeBandFrac is the fraction of max",
    "gun range to hold while shooting.",
    "",
    "Battlefield summary:",
    JSON.stringify(summary),
  ].join("\n");
}

// Extract the first JSON object from a model reply (tolerates code fences
// and surrounding prose). Returns null when nothing parses.
function parsePlanReply(text) {
  if (typeof text !== "string") return null;
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start < 0 || end <= start) return null;
  try {
    return JSON.parse(text.slice(start, end + 1));
  } catch {
    return null;
  }
}

// Ask Nebius Token Factory for a plan. Never throws: every failure mode
// (no key, HTTP error, timeout, bad JSON) returns the heuristic plan with
// source "heuristic" and a reason, so callers always get a usable plan.
async function requestTacticalPlan({
  state = {},
  apiKey = process.env.NEBIUS_API_KEY,
  model = process.env.NEBIUS_MODEL || DEFAULT_MODEL,
  baseUrl = process.env.NEBIUS_BASE_URL || DEFAULT_BASE_URL,
  fetchImpl = globalThis.fetch,
  timeoutMs = 30000,
} = {}) {
  const summary = summarizeState(state);
  if (!apiKey) {
    return { plan: { ...HEURISTIC_PLAN }, source: "heuristic", reason: "NEBIUS_API_KEY not set", summary };
  }
  if (typeof fetchImpl !== "function") {
    return { plan: { ...HEURISTIC_PLAN }, source: "heuristic", reason: "fetch unavailable (need Node 18+)", summary };
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetchImpl(`${baseUrl.replace(/\/$/, "")}/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${apiKey}`,
      },
      body: JSON.stringify({
        model,
        temperature: 0.2,
        max_tokens: 300,
        messages: [
          { role: "system", content: "You output only valid JSON tactical plans." },
          { role: "user", content: buildPrompt(summary) },
        ],
      }),
      signal: controller.signal,
    });
    if (!res.ok) throw new Error(`Nebius API HTTP ${res.status}`);
    const data = await res.json();
    const text = data?.choices?.[0]?.message?.content;
    const parsed = parsePlanReply(text);
    if (!parsed) throw new Error("model reply contained no JSON plan");
    return { plan: sanitizePlan(parsed), source: "nebius", model, summary };
  } catch (err) {
    return {
      plan: { ...HEURISTIC_PLAN },
      source: "heuristic",
      reason: `LLM unavailable (${err.message}); heuristic fallback`,
      summary,
    };
  } finally {
    clearTimeout(timer);
  }
}

const SAMPLE_STATE = {
  tick: 1200,
  score: [420, 380],
  units: [
    { kind: "mbt", hp: 96, maxHp: 160, alive: true },
    { kind: "mbt", hp: 140, maxHp: 160, alive: true },
    { kind: "scout", hp: 18, maxHp: 60, alive: true },
    { kind: "scout", hp: 60, maxHp: 60, alive: true },
  ],
  contacts: [
    { kind: "mbt", hpFrac: 16384 }, // 25% hp
    { kind: "scout", hpFrac: 49152 }, // 75% hp
  ],
  objectives: [
    { weight: 2, owner: 0, state: "held" },
    { weight: 4, owner: null, state: "contested" },
  ],
};

async function main(argv) {
  const fs = require("node:fs");
  const emitJs = argv.includes("--emit-js");
  const file = argv.find((a) => !a.startsWith("--"));
  const state = file ? JSON.parse(fs.readFileSync(file, "utf8")) : SAMPLE_STATE;
  const result = await requestTacticalPlan({ state });
  if (emitJs) {
    console.log(`globalThis.__BATTLE_TACTICAL_PLAN__ = ${JSON.stringify(result.plan)};`);
    console.error(`// plan source: ${result.source}${result.reason ? ` (${result.reason})` : ""}`);
  } else {
    console.log(JSON.stringify(result, null, 2));
  }
}

if (require.main === module) {
  main(process.argv.slice(2)).catch((err) => {
    console.error(err.message);
    process.exitCode = 1;
  });
}

module.exports = {
  DEFAULT_BASE_URL,
  DEFAULT_MODEL,
  HEURISTIC_PLAN,
  SAMPLE_STATE,
  summarizeState,
  sanitizePlan,
  buildPrompt,
  parsePlanReply,
  requestTacticalPlan,
};
