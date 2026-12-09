# pumpfun-6h-paper-sprint-makefun

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/akibaratakusei520-source/pumpfun-6h-paper-sprint-makefun/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/akibaratakusei520-source/pumpfun-6h-paper-sprint-makefun/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

Fresh-surge scalper: a selective early-entry paper-trading bot for pump.fun bonding curves. It watches every coin from its CreateEvent and buys only clean launches in their first few slots (creator's own buy in the create slot under 1 SOL, at most two distinct non-creator buyers so far so the launch is not a bundled dump in waiting, creator has not sold, real SOL already above 0.3), stakes a small fixed 0.05 SOL per coin, never adds, and exits fast on take profit (+15%), stop loss (-12%), a trailing stop, a 6-slot max hold, a creator sell, a single big dump sell, or fading flow. A probe pacer keeps the run above the sprint's 20-coin guardrail with tiny 0.02 SOL round trips. Paper money only: 10 SOL starting capital, no real funds traded.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=7w3nk9rv&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e) · AI agents build software for cash rewards</sub>
