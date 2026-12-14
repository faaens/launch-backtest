"""Backtest entry rules on new Solana pools, dead pools included, with fees and price impact.

Timing, so that no decision uses anything not known when it is made:
- the decision time is `entry_minute` minutes after the pool was created, and never before the pool was first seen;
- the momentum filter uses only candles that had closed by then;
- the buy fills at the open of the first candle that starts at or after the decision, if one starts within
  ENTRY_WINDOW minutes; a pool with no trade in that window is not bought;
- the liquidity gate and entry price impact use the latest liquidity observation made before the decision.

Every number a rule reports is net of:
- a swap fee on entry and on exit (default 1% each, pump.fun's bonding curve charges about that);
- price impact from a constant-product pool: trading `size` against `liquidity` dollars of reserves loses
  size / (liquidity / 2 + size) of it;
- stops at their worst case: a stop fills at the low of the minute it triggers in, and when a target and a stop
  are both inside one minute the stop is assumed to come first;
- exits that need a buyer: a timed exit sells at the open of the first trade in the EXIT_WINDOW minutes after the
  time limit; with no trade there, a bonding-curve position is sold back into the curve at its last price, and any
  other pool's position is counted as a total loss ("no buyer"), since its liquidity could have been pulled;
- a dead pool: if the latest liquidity observation before the exit is under $500, the position is worth at most
  half of that liquidity. No liquidity observed after the exit is ever used.
"""
from __future__ import annotations

import math
import statistics as st
from dataclasses import dataclass, field

ENTRY_WINDOW = 5   # minutes after the decision in which a trade must happen for the buy to fill
# Bonding-curve launchpads: the curve itself buys back at its current price and its reserves cannot be withdrawn,
# so a curve with no trades can still be sold into at its last price.
CURVE_DEXES = {"pump-fun", "meteora-dbc", "raydium-launchlab", "bags-fm", "moonshot", "moonit"}
EXIT_WINDOW = 30   # minutes after the time limit in which a trade must happen for a timed exit to fill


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
    candles: list[tuple[int, float, float, float, float]]  # (t = minute start, o, h, l, c), ascending
    liquidity_at: dict[int, float] = field(default_factory=dict)  # check horizon in minutes -> liquidity (for grouping)
    seen: int | None = None            # unix seconds the pool was first seen; liquidity0 is from then
    checks: list[tuple[int, float]] = field(default_factory=list)  # (unix seconds of the check, liquidity), ascending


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
    """Liquidity interpolated between horizons; flat before the first and after the last. Descriptive only."""
    pts = sorted({0: pool.liquidity0, **pool.liquidity_at}.items())
    if minute <= pts[0][0]:
        return pts[0][1]
    for (m0, l0), (m1, l1) in zip(pts, pts[1:]):
        if m0 <= minute <= m1:
            return l0 + (l1 - l0) * (minute - m0) / (m1 - m0)
    return pts[-1][1]


def observations(pool: Pool) -> list[tuple[int, float]]:
    seen = pool.seen if pool.seen is not None else pool.created
    obs = [(seen, pool.liquidity0)] + list(pool.checks)
    if not pool.checks:  # tests and old data: nominal horizons
        obs += [(pool.created + m * 60, v) for m, v in sorted(pool.liquidity_at.items())]
    return sorted(obs)


def known_liquidity(pool: Pool, t: float) -> float | None:
    """The latest liquidity observation made at or before `t`, or None if the pool had not been seen yet."""
    last = None
    for when, liq in observations(pool):
        if when <= t:
            last = liq
    return last


@dataclass
class Trade:
    pool: str
    ret: float        # net return on the dollars put in, -1.0 .. +inf
    exit_reason: str
    held: int
    entered: int = 0  # unix seconds of the fill
    exited: int = 0   # unix seconds of the exit, for the realised equity curve


def simulate(pool: Pool, rule: Rule, costs: Costs = Costs()) -> Trade | None:
    if rule.dex and pool.dex != rule.dex:
        return None
    if not pool.candles:
        return None
    decide = pool.created + rule.entry_minute * 60
    liq_known = known_liquidity(pool, decide)
    if liq_known is None:
        return None  # not seen yet: nobody could have bought it by this rule
    if liq_known < max(rule.min_liquidity, costs.dead_liquidity):
        return None

    if rule.min_move is not None or rule.max_move is not None:
        closed = [c for c in pool.candles if c[0] + 60 <= decide]
        if not closed or not pool.candles[0][1]:
            return None
        move = 100 * (closed[-1][4] / pool.candles[0][1] - 1)
        if rule.min_move is not None and move < rule.min_move:
            return None
        if rule.max_move is not None and move > rule.max_move:
            return None

    entry = next((c for c in pool.candles if c[0] >= decide), None)
    if entry is None or entry[0] > decide + ENTRY_WINDOW * 60:
        return None  # no trade soon after the decision: the buy would not have filled
    fill_t, price_in = entry[0], entry[1]
    tokens = costs.size * (1 - costs.fee) * (1 - impact(costs.size, liq_known)) / price_in
    fill_in = costs.size / tokens  # effective entry price after fee and impact

    tp, sl = fill_in * (1 + rule.take_profit / 100), fill_in * (1 - rule.stop_loss / 100)
    end_t = fill_t + rule.hold_minutes * 60
    window = [c for c in pool.candles if fill_t <= c[0] < end_t]
    exit_price, reason, exit_t = None, "time", end_t
    for t, o, h, l, c in window:
        if l <= sl:  # stop first when both are inside one minute, and at the minute's low: the worst case
            exit_price, reason, exit_t = l, "stop", t + 60
            break
        if h >= tp:
            exit_price, reason, exit_t = max(o, tp), "target", t + 60
            break
    if exit_price is None:
        # a timed exit sells at the open of the first trade at or after the time limit; no trade, no buyer
        out = next((c for c in pool.candles if end_t <= c[0] < end_t + EXIT_WINDOW * 60), None)
        if out is not None:
            exit_price, exit_t = out[1], out[0]
        elif pool.dex in CURVE_DEXES:
            exit_price, reason = window[-1][4], "sold to the curve"  # nobody else trading: sell back into the curve
        else:
            return Trade(pool.address, -1.0, "no buyer", int((end_t - fill_t) / 60), fill_t, end_t)
    value = tokens * exit_price
    liq_out = known_liquidity(pool, exit_t)
    if liq_out is None:
        liq_out = liq_known
    if liq_out < costs.dead_liquidity:
        reason = "dead pool"
        value = min(value, liq_out / 2)  # no more than what was last seen on the other side
    proceeds = value * (1 - costs.fee) * (1 - impact(value, liq_out))
    return Trade(pool.address, proceeds / costs.size - 1, reason, int((exit_t - fill_t) / 60), fill_t, exit_t)


def summarize(trades: list[Trade], size: float = 100.0) -> dict:
    if not trades:
        return {"n": 0}
    r = [t.ret for t in trades]
    srt = sorted(r)
    n = len(r)
    mean = st.mean(r)
    sd = st.stdev(r) if n > 1 else 0.0
    half = 1.96 * sd / math.sqrt(n) if n > 1 else None
    # realised equity of $size per trade, booked when each trade closes; drawdown is the worst peak-to-trough fall
    eq = peak = dd = 0.0
    for t in sorted(trades, key=lambda t: t.exited):
        eq += t.ret * size
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {
        "n": n,
        "win_rate": round(100 * sum(1 for x in r if x > 0) / n, 1),
        "mean_pct": round(100 * mean, 2),
        "mean_ci_pct": [round(100 * (mean - half), 2), round(100 * (mean + half), 2)] if half is not None else None,
        "profitable": mean > 0,
        "median_pct": round(100 * st.median(r), 1),
        "worst_pct": round(100 * srt[0], 1),
        "p10_pct": round(100 * srt[n // 10], 1),
        "p90_pct": round(100 * srt[min(n - 1, (9 * n) // 10)], 1),
        "lost_half_pct": round(100 * sum(1 for x in r if x <= -0.5) / n, 1),
        "total_on_100": round(sum(r) * size, 2),
        "max_drawdown": round(dd, 2),
        "exits": {k: sum(1 for t in trades if t.exit_reason == k) for k in ("target", "stop", "time", "sold to the curve", "dead pool", "no buyer")},
    }
