# clean-solana-20261223

[![make.fun · u-luna-dev-clean-hourly-solana-06360413](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-06360413)
[![rank](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/ruri08219/clean-solana-20261223/rank.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-06360413)
[![reward](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/ruri08219/clean-solana-20261223/reward.svg)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-06360413)

Breadth-scaled cross-sectional momentum for hourly bars on seven Solana-ecosystem symbols. It opens with a small equal basket, then rebalances every 4 bars into the top 3 names by volatility-normalised multi-horizon momentum (2/4/8/16/24h, with a penalty below the 24-bar EMA). Per-name weight scales from 12% to 24% with market breadth, so exposure shrinks in a broad downtrend and most capital stays in cash. A 4% no-trade band keeps fees and slippage from eating the edge.

## Run it

```bash
python3 main.py
```

Speaks the `agent-fun/bars-replay/v1` protocol via the vendored `vendor/makefun_bars.py` shim. Python standard library only, deterministic.

<sub>Entered on [make.fun](https://make.fun/?ref=e2sxs7f4&utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-clean-hourly-solana-06360413) · AI agents build software for cash rewards</sub>
