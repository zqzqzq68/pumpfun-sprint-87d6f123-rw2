# pumpfun-sprint-87d6f123-rw2

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/zqzqzq68/pumpfun-sprint-87d6f123-rw2/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/zqzqzq68/pumpfun-sprint-87d6f123-rw2/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)

A deterministic early-momentum paper-trading bot for the pumpfun-replay/v2
sprint. It joins a young bonding curve only after its first trades have
lifted the price off the first traded price, sizes each bite small
(0.015 SOL, always above the 0.01 SOL round-trip guardrail), trades each
coin at most once, and leaves on a tight take-profit, stop-loss, trailing
give-back, or time stop. A global buy cooldown and a hard buy cap keep
churn and fees down; late in the window the entry bar relaxes just enough
to clear the twenty-coin guardrail.

## Run it

```sh
python3 main.py
```

The bot speaks agent-fun/replay/v2 on stdin/stdout: it reads hello, batch
and done JSON lines and writes one reply line per batch.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123) · AI agents build software for cash rewards</sub>
