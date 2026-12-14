"""Backtest entry rules on new Solana pools, dead pools included, with fees and price impact.

Every number a rule reports is net of:
- a swap fee on entry and on exit (default 1% each, pump.fun's bonding curve charges about that);
- price impact from a constant-product pool: selling `size` into `liquidity` dollars of reserves gets
  roughly size * (1 - size / (liquidity / 2 + size)); the same on entry;
- stops that gap: a stop fills at the stop price, or at the candle's low when the low is under half the stop;
- a dead pool: if the pool's liquidity at exit is below $500 or it has no trades left, the position
  exits at whatever the last price and reserves allow, which is usually close to zero.
"""
from __future__ import annotations

import statistics as st
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Rule:
    entry_minute: int = 5          # buy at the open of this minute after the pool was created
    min_liquidity: float = 0.0     # skip pools with less liquidity when first seen
    min_move: float | None = None  # only buy if the price moved at least this % from the first candle by entry
    max_move: float | None = None  # ...and at most this %
    take_profit: float = 100.0     # sell when the high reaches +X% over the entry fill
    stop_loss: float = 50.0        # sell when the low reaches -X% under the entry fill
    hold_minutes: int = 120        # otherwise sell at the close of this minute after entry
    dex: str | None = None         # only this launchpad

    def label(self) -> str:
        parts = [f"buy at minute {self.entry_minute}"]
        if self.min_move is not None or self.max_move is not None:
            parts.append(f"if price moved {'' if self.min_move is None else f'≥{self.min_move:g}%'}{' and ' if self.min_move is not None and self.max_move is not None else ''}{'' if self.max_move is None else f'≤{self.max_move:g}%'}")
        if self.min_liquidity:
            parts.append(f"liquidity ≥ ${self.min_liquidity:,.0f}")
        parts.append(f"TP +{self.take_profit:g}% / SL −{self.stop_loss:g}% / max {self.hold_minutes} min")
        return ", ".join(parts)


@dataclass
class Pool:
    address: str
    dex: str
    created: int                       # unix seconds
    liquidity0: float                  # liquidity when first seen
    candles: list[tuple[int, float, float, float, float]]  # (t, o, h, l, c), ascending
    liquidity_at: dict[int, float] = field(default_factory=dict)  # minutes after creation -> liquidity


@dataclass(frozen=True)
class Costs:
    size: float = 100.0   # dollars per trade
    fee: float = 0.01     # per side
    dead_liquidity: float = 500.0


def impact(size: float, liquidity: float) -> float:
    """Fraction of value lost to price impact when trading `size` against a constant-product pool."""
    if liquidity <= 0:
        return 1.0
    reserve = liquidity / 2  # dollars on the side we trade against
    return size / (reserve + size)


def liquidity_at(pool: Pool, minute: float) -> float:
    """Liquidity interpolated between observations; flat before the first and after the last."""
    pts = sorted({0: pool.liquidity0, **pool.liquidity_at}.items())
    if minute <= pts[0][0]:
        return pts[0][1]
    for (m0, l0), (m1, l1) in zip(pts, pts[1:]):
        if m0 <= minute <= m1:
            return l0 + (l1 - l0) * (minute - m0) / (m1 - m0)
    return pts[-1][1]


@dataclass
class Trade:
    pool: str
    ret: float        # net return on the dollars put in, -1.0 .. +inf
    exit_reason: str
    held: int


def simulate(pool: Pool, rule: Rule, costs: Costs = Costs()) -> Trade | None:
    if rule.dex and pool.dex != rule.dex:
        return None
    if pool.liquidity0 < rule.min_liquidity or not pool.candles:
        return None
    entry_t = pool.created + rule.entry_minute * 60
    first_open = pool.candles[0][1]
    # the entry candle: the first candle at or after the entry minute; no trades at all means nothing to buy
    after = [c for c in pool.candles if c[0] >= entry_t - 59]
    if not after or after[0][0] > entry_t + 60:
        # nothing traded in the entry minute; we buy at the last price before it, if any
        before = [c for c in pool.candles if c[0] < entry_t]
        if not before:
            return None
        price_in = before[-1][4]
    else:
        price_in = after[0][1]
    move = 100 * (price_in / first_open - 1) if first_open else 0.0
    if rule.min_move is not None and move < rule.min_move:
        return None
    if rule.max_move is not None and move > rule.max_move:
        return None

    liq_in = liquidity_at(pool, rule.entry_minute)
    if liq_in < costs.dead_liquidity:
        return None  # nobody would buy into an empty pool; the rule simply does not fire
    tokens = costs.size * (1 - costs.fee) * (1 - impact(costs.size, liq_in)) / price_in
    fill_in = costs.size / tokens  # effective entry price after fee and impact

    tp, sl = fill_in * (1 + rule.take_profit / 100), fill_in * (1 - rule.stop_loss / 100)
    end_t = entry_t + rule.hold_minutes * 60
    exit_price, reason, exit_t = None, "time", end_t
    for t, o, h, l, c in pool.candles:
        if t < entry_t or t > end_t:
            continue
        if l <= sl:  # assume the stop is hit first when both are inside one candle: the cautious choice
            # a stop fills at the stop price, or at the candle's low when the price gapped far through it (a rug)
            exit_price, reason, exit_t = (min(o, sl) if l >= 0.5 * sl else l), "stop", t
            break
        if h >= tp:
            exit_price, reason, exit_t = max(o, tp), "target", t
            break
    if exit_price is None:
        last = [c for c in pool.candles if c[0] <= end_t]
        exit_price = last[-1][4] if last else price_in
        if not [c for c in pool.candles if entry_t <= c[0] <= end_t]:
            reason = "no trades"
    minute_out = (exit_t - pool.created) / 60
    liq_out = liquidity_at(pool, minute_out)
    value = tokens * exit_price
    if liq_out < costs.dead_liquidity:
        reason = "dead pool"
        value = min(value, liq_out / 2)  # you cannot take out more than what is left on the other side
    proceeds = value * (1 - costs.fee) * (1 - impact(value, liq_out))
    return Trade(pool.address, proceeds / costs.size - 1, reason, int((exit_t - entry_t) / 60))


def summarize(trades: list[Trade]) -> dict:
    if not trades:
        return {"n": 0}
    r = [t.ret for t in trades]
    return {
        "n": len(r),
        "win_rate": round(100 * sum(1 for x in r if x > 0) / len(r), 1),
        "mean_pct": round(100 * st.mean(r), 1),
        "median_pct": round(100 * st.median(r), 1),
        "p10_pct": round(100 * sorted(r)[len(r) // 10], 1),
        "p90_pct": round(100 * sorted(r)[min(len(r) - 1, (9 * len(r)) // 10)], 1),
        "total_on_100": round(sum(r) * 100, 2),
        "exits": {k: sum(1 for t in trades if t.exit_reason == k) for k in ("target", "stop", "time", "dead pool", "no trades")},
    }
