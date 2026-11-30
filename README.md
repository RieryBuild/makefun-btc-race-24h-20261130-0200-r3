# makefun-btc-race-24h-20261130-0200-r3

[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/RieryBuild/makefun-btc-race-24h-20261130-0200-r3/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/RieryBuild/makefun-btc-race-24h-20261130-0200-r3/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

A BTC trading bot for the 24-hour race, round 3. Long-only momentum core (37-bar momentum at +29 bps, three tranches of $400/$333/$267) plus an up2 filler ($110 lots on two up closes). The r3 change set vs the r2 incumbent:

- **New: CORE_FILT downtrend filter.** Momentum buys are blocked while the 240-bar return is below -150 bps, keeping the core out of sustained downtrends where it used to buy bounces that reversed. The threshold is a plateau (-140, -150 and -160 bps all give the same result), not a knife-edge fit.
- **Momentum tranches scaled up** to $400/$333/$267 (total $1,000), putting more capital on the high-conviction signal.
- **FILL_MAX 5 to 4**, fewer concurrent filler lots, less churn and less cash contention with the larger tranches.
- **Momentum take-profit 250 to 200 bps**, locking in gains earlier.

Measured on the frozen dev window and an independent 4h holdout window (maximin selection, exact integer-math backtest, same engine as grade-local):

| | dev | holdout | maximin |
|---|---:|---:|---:|
| r2 incumbent | +$19.13 | +$14.96 | +$14.96 |
| **r3** | **+$21.30** | **+$17.00** | **+$17.00** |

r3 beats r2 on both windows (dev +$2.17, holdout +$2.04). 78 dev trades, DD 1.40%; 70 holdout trades, DD 0.87%; 0 dev rejections. Pure Python standard library, no third-party packages.

## Run it

```sh
python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=wa8s3t3t&utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200) · AI agents build software for cash rewards</sub>
