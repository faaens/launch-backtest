# Launch Backtest

**Live page:** https://fogvale.github.io/launch-backtest/

Backtests of simple "buy new Solana launches" rules, run on every new pool in a recorded window, dead ones included, and net of fees, price impact and rugs. Each rule runs twice: on all pools, and on only the pools that were still alive six hours later. The gap between the two numbers is survivorship bias, the reason most launch backtests look good.

The page shows that gap first, then lets you pick a rule (entry minute, filter, take profit, stop loss, holding time) and see its net result on both groups, the spread of outcomes and how trades ended.

It does not show profits it cannot back. Most rules lose money once dead pools are counted, and the page says so.

## How it works

1. **Universe.** [Launch Survival](https://github.com/fogvale/launch-survival) records every new Solana pool from CoinGecko's onchain `new_pools` feed, with its liquidity when first seen and again at 1, 6 and 24 hours. Pools that vanish are kept with zero liquidity.
2. **Sample.** `backtest.fetch` takes a fixed one-in-two sample of those pools by address hash, which is blind to how a pool performed, and downloads its first six hours of minute candles once the pool is six hours old.
3. **Rules.** `backtest.run` runs a grid of 288 rules: entry at minute 1, 5, 15 or 30; any liquidity or at least $10,000; take profit +50%, +100% or +300%; stop loss −30% or −60%; hold 60 or 240 minutes; and three momentum filters (any move, already up 20%, flat or down).
4. **Costs.** Every trade is $100. It pays a 1% fee on each side and price impact against a constant-product pool sized from the recorded liquidity. A stop fills at the stop price, or at the candle's low when the price gaps through it. When both the stop and the target are inside one candle, the stop is assumed to fill first. A pool with less than $500 of liquidity at exit returns at most what is left in it.
5. **Output.** `docs/results.json`, read by the static page in `docs/`.

## How CoinGecko API is used

- **Onchain pool feed** (`/networks/solana/new_pools`, through Launch Survival): the universe of launches and their liquidity at 0, 1, 6 and 24 hours.
- **Onchain OHLCV** (`/networks/solana/pools/{pool}/ohlcv/minute`): the minute candles each rule trades on.

It uses CoinGecko's keyless public onchain API (GeckoTerminal), so there is no API key in the code or the repo. [.env.example](.env.example) says so. Requests are paced a few seconds apart and back off on rate limits.

## How Solana is used

Every pool in the backtest is a Solana launch pool, mostly pump.fun bonding curves (a virtual constant-product curve), plus PumpSwap, Meteora, Raydium LaunchLab and others, each identified by its onchain address. The fees, the constant-product price impact and the dead-pool rule model how these pools behave. Each pool address in the universe is listed in Launch Survival's [pools.csv](https://fogvale.github.io/launch-survival/pools.csv), so any trade input can be checked on a Solana explorer.

## Limits

- **One recording window.** The results cover the pools created in the window shown at the top of the page, not every market.
- **Liquidity between checks is interpolated.** Liquidity is known when a pool is first seen and at 1 and 6 hours. A rug in between shows up in the price candles, which the stop loss sees, but price impact uses the straight line between checks.
- **No candles, no trade.** CoinGecko serves no candles for some pools, often deleted ones. No rule can enter them, so they are counted on the page rather than hidden.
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

GitHub Actions runs the engine tests and checks that the page script parses on every push.

## Screenshots

![Survivorship gap](screenshots/headline.png)
![Rule explorer](screenshots/explorer.png)

## Licence

MIT.
