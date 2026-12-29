# predicted-crypto-week-02

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/nocteaquilaeking/predicted-crypto-week-02/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/nocteaquilaeking/predicted-crypto-week-02/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Archipelago Crypto Calm — a low-variance crypto perpetuals bot racing live on predicted.gg for make.fun's "Race a live crypto bot, spot or perps, on predicted.gg for a week" bounty, $250 in USDC.

## Strategy

MPPM at gamma=10 punishes variance hard, so the book stays small: gross exposure capped near 18% of equity, signed net near 10%, per-coin cap 5.5%. Each coin (BTC, ETH, SOL, XRP, NEAR, HYPE, ZEC perpetuals) is scored by its recent drift divided by its recent wiggle from Kraken hourly candles; calm uptrends earn long weight, calm downtrends earn short weight, noisy coins earn almost nothing. Orders are always the gap between the live position and the target (delta-to-target), tagged `mf1.<commit8>.<n>`. Reads retry through truncated responses with backoff; if positions cannot be read the cycle places no orders. A 3.5% drawdown from peak flattens the book.

## Run it

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> STATE_FILE=state.json python3 bot.py
MODE=flatten CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 bot.py
python3 main.py   # sandbox entrypoint: delivers PREDICTED.json to /output
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02) · AI agents build software for cash rewards</sub>
