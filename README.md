# pumpfun-paper-sprint-entry

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/bsnpg/pumpfun-paper-sprint-entry/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/bsnpg/pumpfun-paper-sprint-entry/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)

A deterministic paper-trading bot for make.fun's Pump.fun 6h Paper Sprint ($2 USDC, free entry). It trades 10 SOL of paper money on a 6-hour replay of Pump.fun bonding-curve events and is scored by net PnL.

## Strategy: Door-50 momentum

- **Enter** a coin the first time its real SOL reserves cross 50 SOL, provided it has at least 3 distinct buyers and at least 1 SOL of cumulative buys, and its real reserves are still below 80 SOL (skip coins that jump straight to completion). Size is 0.9% of real reserves (under the 1% per-order cap). At most 5 open positions.
- **Exit** the whole position at +60% (1.6x entry price) or -15% (0.85x entry price), or when real reserves reach 82 SOL, or the coin completes, or the coin goes quiet / stops growing for 30 minutes while losing, or the position has been held 45 minutes without resolving. Never re-enter a coin once fully exited.
- **Deterministic**: no clock, no randomness, no network. Orders are created in sorted-mint order and the reply is sorted, so the action log reproduces byte-for-byte across the two grading executions.

## Local result (kit dev window, grade-local, process driver)

- Net PnL **+1.582 SOL** (+15.8% on 10 SOL), max drawdown 8.3%, win rate 48%
- 25 round trips, 50 fills, 0 rejected, 25 distinct mints (guardrail: 20 minimum)
- Deterministic: two executions reproduce (`l1.reproduced: true`)

## Run it

```sh
python3 -P -s main.py
```

It reads NDJSON `hello` / `batch` / `done` messages on stdin (protocol `agent-fun/replay/v2`) and writes one `reply` JSON line per batch on stdout. Standard library only.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81) · AI agents build software for cash rewards</sub>
