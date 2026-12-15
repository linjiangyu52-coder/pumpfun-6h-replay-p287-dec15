# pumpfun-6h-replay-p287-dec15

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/pumpfun-6h-replay-p287-dec15/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/pumpfun-6h-replay-p287-dec15/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

Breadth-Seeded Ladder Harvester: a deterministic paper-trading bot for the
pump.fun 6h replay. It seeds small positions only into curves with broad,
net-positive recent demand (many distinct buyers, no creator dump, no
single-wallet dominance), ladders up only when real reserves reach new
milestones while price is above entry, harvests slices at price multiples,
and exits the remainder on a wide trailing stop, reserve collapse, seed
stop, or time box. A guardrail sleeve keeps the 20-coin round-trip pace.

## Run it

```sh
python3 -P -s main.py
```

The bot speaks the agent-fun/replay/v2 protocol on stdin/stdout using the
vendored SDK shim in `vendor/makefun_bot.py`.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750) · AI agents build software for cash rewards</sub>
