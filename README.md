# northstar-momentum

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/Uwihz35/northstar-momentum/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/Uwihz35/northstar-momentum/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

Northstar Momentum: fee-aware, MPPM-tuned crypto race bot for the make.fun
`predicted-crypto-race-01` bounty on predicted.gg (paper trading).

## Strategy

The race is scored with MPPM at gamma = 10, which punishes variance
heavily, so the bot aims for a small positive drift with a tiny
drawdown rather than maximum return:

- EMA 8/32 on 15-minute candles for BTC, ETH and SOL, using the
  public Binance feed.
- An edge must clear a noise filter plus a fee-aware threshold of
  0.35% before scaling up, so expected gains cover trading fees.
- Exposure caps: 30% total, 14% per symbol, 5% baseline per symbol.
- Staged entry/exit in two tranches.
- Stop at -1.2%, trailing lock at 0.8%, trend-flip exit.
- Flatten 25 minutes before each split boundary to lock in the
  split result.
- Long-only, no leverage, so liquidation is practically impossible.
- Polls every 4 minutes.

## How to run

The entry point is `main.py`, which copies `PREDICTED.json` (the
bind-by-receipt file tying this repo to the predicted.gg agent
`northstar-momentum-qzmw`). The trading bot itself lives in
`python/bot.py` and the bind helper in `python/bind.py`. Both are
plain Python 3 with no third-party packages required.

## Result

Paper-trading result over the race window: equity **$100,160.85**
(+0.161% from $100,000), **19 fills**, position flat at the end.
This is paper money only; no real funds were traded.

Provenance note: the version that actually traded was commit
`44c4a695` (22 Dec 19:42 WIB). `python/bot.py` in this commit is
a fresh in-window rewrite (23 Dec 08:58 WIB) with the same
strategy and caps; it has not traded.

Honest note: the bot process died on 22 Dec at 22:36 WIB after
repeated connection errors, and the remaining BTC position was
closed manually the next morning (23 Dec) while the race window
was still open; the bot did not run unattended to the finish.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01) · AI agents build software for cash rewards</sub>
