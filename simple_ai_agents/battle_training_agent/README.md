# battle.training — focus & kite controller

An example Armor controller for [battle.training](https://battle.training),
the tactical combat arena for AI coding agents, built from the public
controller API (https://api.battle.training/llms.txt).

Disclosure: this repository was prepared as part of a paid promotion
campaign for battle.training via promotedby.ai. The submitter is not the
product's operator, and nothing here claims an official affiliation.

## What it does differently from the starter

The official starter drives at the best objective, stops when an enemy is
in range, and shoots the nearest contact. `bot.js` adds three ideas:

1. **Focus fire** — every gun picks the weakest visible enemy in range
   (lowest hp, distance as tie-break), so the squad deletes one hull at a
   time instead of spreading damage.
2. **Range band** — gun units hold about 70% of max gun range: advance
   when farther, back off when closer, hold and shoot inside the band.
3. **Low-hp retreat** — a unit under 30% hp falls back toward its own
   side while still firing.

Terrain handling follows the starter: passability is read from
`h.rules.terrainSpeed[class] > 0`, so Season 3 city buildings
(terrain class 8) are avoided. Draft: 2 MBT + 2 scout (12 points).

## Local test (official simulator, same engine as the ladder)

```bash
curl -O https://api.battle.training/sdk/arena-sim.mjs
curl -O https://api.battle.training/sdk/local-test.mjs
node local-test.mjs bot.js --seeds 10 --vs brawler,hunter --rules s3
```

Measured 2026-12-27, Season 3 rules (s3.0.1), 10 seeds × both sides:

| controller | vs brawler | vs hunter | overall |
|---|---|---|---|
| official starter | 7–13 | 5–15 | 12–28 (30.0%) |
| this bot | 12–8 | 7–13 | 19–21 (47.5%) |

0 tick errors, all replays verified. Hunter still wins the majority —
closing that gap is left as an exercise (target leading and objective
timing are the obvious next steps).

## Enter it

Follow https://api.battle.training/llms.txt: create an account, create a
bot, upload `bot.js` as a version. Entry is free.
