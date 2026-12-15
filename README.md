# Launch Backtest

**Live page:** https://fogvale.github.io/launch-backtest/

Backtests of simple "buy new Solana launches" rules, run on a fixed random half of the new pools CoinGecko listed in a recorded window, dead ones included, and net of fees, price impact and rugs. Each rule runs twice: on all pools, and on only the pools that were still trading six hours later (at least one trade in the half hour before they turned six hours old). The gap between the two numbers is survivorship bias: what a backtest gains by looking only at tokens that are still around.

The page shows that gap first, then lets you pick a rule (entry minute, filter, take profit, stop loss, holding time) and see its net result on both groups, the spread of outcomes and how trades ended.

It does not claim profits. Whatever the numbers show, the page states the sample size, a 95% range for each mean, the worst trade, the drawdown and how many pools dropped out at each step, and warns that with 288 rules the best few look good by chance.

## How it works

1. **Universe.** [Launch Survival](https://github.com/fogvale/launch-survival) records the new Solana pools in CoinGecko's onchain `new_pools` feed (the first five pages every 90 seconds, so the busiest minutes can be under-counted), with its liquidity when first seen and again at 1, 6 and 24 hours. Pools that vanish are kept with zero liquidity.
2. **Sample.** `backtest.fetch` takes a fixed one-in-two sample of those pools by address hash, which is blind to how a pool performed, and downloads its first six hours of minute candles once the pool is six hours old.
3. **Rules.** `backtest.run` runs a grid of 288 rules: entry at minute 1, 5, 15 or 30; any liquidity or at least $10,000; take profit +50%, +100% or +300%; stop loss −30% or −60%; hold 60 or 240 minutes; and three momentum filters (any move, already up 20%, flat or down).
4. **No look-ahead.** A rule decides at its entry minute using only what was known then: the latest liquidity observation and candles that had already closed. A pool not yet seen by then is skipped. The buy fills at the open of the first candle that starts after the decision, and only if one starts within five minutes. The six-hour result is used only to split pools into the two groups.
5. **Costs.** Every trade is $100. It pays a 1% fee on each side and price impact against a constant-product pool sized from the latest liquidity observation. One fee and impact model is used for every launchpad, an approximation. A stop fills at the low of the minute it triggers in, the worst case, and when a stop and a target are inside one minute the stop is assumed first. A timed exit sells at the open of the next trade. If nobody trades within 30 minutes, a bonding-curve position (pump.fun, Meteora DBC, Raydium LaunchLab and similar) is sold back into the curve at its last price, since the curve always buys and its reserves cannot be withdrawn; on any other pool the position counts as a total loss, since its liquidity could have been pulled. If the latest liquidity seen before an exit is under $500, the position is worth at most half of it. No liquidity observed after a trade affects that trade. Every rule skips pools under $500 at entry, so "no filter" means a $500 floor.
6. **Output.** `docs/results.json`, read by the static page in `docs/`.

## How CoinGecko API is used

- **Onchain pool feed** (`/networks/solana/new_pools`, through Launch Survival): the universe of launches and their liquidity at 0, 1, 6 and 24 hours.
- **Onchain OHLCV** (`/networks/solana/pools/{pool}/ohlcv/minute`): the minute candles each rule trades on.

It uses CoinGecko's keyless public onchain API (GeckoTerminal), so there is no API key in the code or the repo. [.env.example](.env.example) says so. Requests are paced a few seconds apart and back off on rate limits.

## How Solana is used

Every pool in the backtest is a Solana launch pool, mostly pump.fun bonding curves (a virtual constant-product curve), plus PumpSwap, Meteora, Raydium LaunchLab and others, each identified by its onchain address. The fees, the constant-product price impact and the dead-pool rule model how these pools behave. Each pool address in the universe is listed in Launch Survival's [pools.csv](https://fogvale.github.io/launch-survival/pools.csv), so any trade input can be checked on a Solana explorer.

## Limits

- **One short recording window.** The results cover the pools created in the window shown at the top of the page, a few hours of launches so far, not every market or market cycle.
- **Liquidity is observed three times.** Liquidity is known when a pool is first seen and at 1 and 6 hours. A rug between checks shows up in the price candles, which the stop loss sees, but price impact uses the last observation before the trade, which can be higher than the pool at that moment.
- **No candles, no trade.** CoinGecko serves no candles for some pools, often deleted ones. No rule can enter them, so their losses are missing from the numbers; the page shows how many there are and how many were no longer trading at six hours.
- **Fills are modelled.** Real fills also depend on priority fees, MEV and slippage settings, which are not modelled.
- **Not financial advice.** This is a measurement of past launches, not a strategy.

## Run it

Python 3.10+ and the standard library only.

```bash
python -m backtest.fetch ../launch-survival/survival.db candles.db 6 3 2
python -m backtest.run ../launch-survival/survival.db candles.db docs/results.json
python -m http.server --directory docs
python -m unittest discover -s tests
```

GitHub Actions runs the engine tests (including no-look-ahead cases) and checks that the page script parses on every push.

## Screenshots

![Survivorship gap](screenshots/headline.png)
![Rule explorer](screenshots/explorer.png)

## Licence

MIT.
